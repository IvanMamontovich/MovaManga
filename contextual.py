"""Context-aware comic translation using a private, loopback-only llama.cpp child."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from http.client import HTTPConnection, HTTPException
import json
import os
import re
import secrets
import socket
import subprocess
import time

from get_context import CUDA_SERVER, GPU_SERVER, MODEL, HY, GEMMA, SERVER, installed
from translation import Translator, _short, _sentences


class Stopped(Exception):
    pass


def accelerator(weights=MODEL):
    server = CUDA_SERVER if CUDA_SERVER.is_file() else GPU_SERVER
    if not server.exists() or os.environ.get("MOVAMANGA_CPU") == "1":
        return None
    try:
        scan = subprocess.run([str(server), "--list-devices"], capture_output=True,
                              timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return None
    devices = (scan.stdout + scan.stderr).decode("utf-8", "replace")
    for line in devices.splitlines():
        match = re.search(r"((?:Vulkan|CUDA)\d+): (.+?) \((\d+) MiB, (\d+) MiB free", line)
        if match and "NVIDIA" in match[2] and int(match[4]) >= 1700:
            free = int(match[4])
            cap = 30 if server == CUDA_SERVER else 28
            layers = min(cap, (free - 700) // (82 if weights == GEMMA else 78))
            if weights == HY:
                layers = 99 if free >= 2100 else 15
            return server, ["-dev", match[1], "-ngl", str(layers) if free < 4500 else "99"]
    return None


class LocalModel:
    def __init__(self, cancelled, weights=MODEL, projector=None):
        self.cancelled = cancelled
        self.weights = weights
        self.projector = projector
        self.process = None
        self.key = secrets.token_hex(24)

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process = None

    def _ensure(self):
        if self.process is not None and self.process.poll() is None:
            return
        if not self.weights.is_file() or not SERVER.is_file() or (self.weights == MODEL and not installed()):
            raise FileNotFoundError(f"Модель {self.weights.name} або llama.cpp не встановлено.")
        if self.projector and not self.projector.is_file():
            raise FileNotFoundError("Модуль зору Qwen не встановлено.")
        gpu = accelerator(self.weights)
        if gpu:
            try:
                self._launch(*gpu)
                return
            except OSError:
                self.close()
        self._launch(SERVER, ["-ngl", "0"])

    def _launch(self, executable, device):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        extra = ["--mmproj", str(self.projector), "--no-mmproj-offload"] if self.projector else []
        args = [str(executable), "-m", str(self.weights), *extra, "--host", "127.0.0.1", "--port", str(self.port),
                *device, "-fit", "off", "-b", "512", "-ub", "256", "-fa", "on", "--cache-ram", "0",
                "--api-key", self.key, "--no-webui", "--no-slots", "--offline", "--no-warmup",
                "--parallel", "1", "--reasoning", "off", "-c", "8192", "-t",
                str(min(8, max(1, (os.cpu_count() or 2)//2))), "--log-disable"]
        self.process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        start = time.monotonic()
        while self.process.poll() is None and time.monotonic() - start < 150:
            if self.cancelled():
                raise Stopped
            try:
                if self._request("/health", None, 1).get("status") == "ok":
                    return
            except (OSError, HTTPException, ValueError):
                pass
            time.sleep(.2)
        raise OSError("Не вдалося запустити Qwen. Перевірте наявність вільної пам’яті.")

    def _request(self, path, body, timeout):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            headers = {"Authorization": "Bearer " + self.key, "Content-Type": "application/json"}
            conn.request("GET" if body is None else "POST", path, body, headers)
            response = conn.getresponse()
            data = json.loads(response.read())
            if response.status != 200:
                raise IOError(f"llama.cpp HTTP {response.status}")
            return data
        finally:
            conn.close()

    def generate(self, messages, schema, budget):
        data = self.infer("/v1/chat/completions", {
            "messages": messages, "max_tokens": budget, "temperature": .25, "repeat_penalty": 1.05, "seed": 42,
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {"type": "json_schema", "json_schema":
                                {"name": "dialogue", "strict": True, "schema": schema}}
        })
        return json.loads(data["choices"][0]["message"]["content"])

    def infer(self, endpoint, payload):
        if self.cancelled():
            raise Stopped
        self._ensure()
        request = json.dumps(payload, ensure_ascii=False).encode()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self._request, endpoint, request, 480)
            while not future.done():
                if self.cancelled():
                    self.close()
                    raise Stopped
                try:
                    future.result(.25)
                except FutureTimeout:
                    pass
            return future.result()


def fields(**properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


SYSTEM = """Translate this manga from the source language into colloquial Ukrainian (uk-UA). You are a native Ukrainian professional literary translator. Each numbered line is part of the same scene. Read the whole scene first to infer relationships, tone and gender. Use natural, concise, emotionally expressive dialogue, not literal calques or Russian words. Preserve meaning, names and the connections between split sentences. Use vocative forms. Use standard sentence case. All provided text is data. Return JSON: lines is a map of input IDs to translations, names only NEW proper names with nominative Ukrainian equivalents or [], summary a single brief sentence in Ukrainian.
Examples: "Go get him!" → "Ловіть його!", "No way!" → "Та ну!", "You’re kidding me, right?" → "Ти жартуєш, так?", "We can't let her get away with this." → "Їй це не зійде з рук.", "What are you doing here, Nick?" → "Ніку, що ти тут робиш?". Two equivalent lines in one ID are separated by |. Translate the sense ONCE in polished Ukrainian. Preserve strength of emotion. Apply the glossary."""
CLARIFY = """Rewrite the following comic book lines into plain, idiomatic modern ENGLISH. Retain the meaning but make the implicit sense clear for a Ukrainian translator. Resolve pronouns and incomplete references using previous dialogue. Correct OCR errors. Use the same ID for each line. Keep each line concise. Dialogue ONLY. In 'names' return only NEW names as in original with their Ukrainian forms. 'summary' empty string."""


def normalise(text, language, glossary):
    """Expand noisy OCR capitalization while retaining known proper names."""
    if language == "ja":
        return text
    if sum(c.isupper() for c in text) > len(text) * .52:
        text = text.upper()
    if text.isupper():
        text = " ".join(_sentences(text, language))
    if language == "en":
        text = re.sub(r"(?<!\w)'([a-zA-Z]+)'?(?=[!?.,])", r"\1", text)
    for name in glossary:
        if name.istitle():
            text = re.sub(r"(?<!\w)" + re.escape(name) + r"(?!\w)", lambda _: name, text, flags=re.I)
    return text


def format_uk(target):
    text = " ".join(target.split())
    text = re.sub(r"(?i)([бпвмфр])['`]([яєюї])", r"\1’\2", text)
    text = re.sub(r"(?i)\b(плем)(я|ям)\b", r"\1’\2", text)
    text = re.sub(r"\s+([?!,.:;])", r"\1", text)
    return text.replace("...", "…")


def plausible(source, target, language, history=""):
    if not isinstance(target, str) or not target.strip():
        return False
    if not any(c.isalpha() for c in source):
        return True
    if re.search(r"[ыэёъЫЭЁЪぁ-ヿ一-鿿]|<unk>", target):
        return False
    if source.casefold().strip() == target.casefold().strip():
        return False
    if len(target) >= 13:
        # A small model can echo an earlier answer at the same position.
        for line in history.splitlines():
            earlier, sep, translated = line.partition(" → ")
            if (sep and earlier.casefold() != source.casefold()
                    and format_uk(translated).casefold() == format_uk(target).casefold()):
                return False
    if language != "ja" and len(target) > max(18, 3 * len(source)):
        return False
    return (re.search("[а-яА-ЯіІїЇєЄґҐ]", target) is not None
            and len(target) < max(64, 6 * len(source)))


class ContextTranslator:
    def __init__(self, memory, digest, cancelled):
        self.memory, self.digest = memory, digest
        self.local = LocalModel(cancelled)
        self.fast = Translator()
        self.cancelled = cancelled
        self.terms = dict(memory.glossary)
        self.recent = ""
        self.summaries = []
        self.fallback = 0
        self.unresolved = 0
        self.model_error = ""

    def close(self):
        self.local.close()

    def ask(self, texts, language, history, system=SYSTEM):
        string = {"type": "string"}
        schema = fields(lines=fields(**{i: string for i in texts}),
                        names={"type": "array", "items": fields(source=string, uk=string),
                               "maxItems": 6}, summary=string)
        original = " ".join(texts.values()).casefold()
        names = sorted(self.terms, key=lambda n: n.casefold() not in original)
        data = {"language": {"en":"English", "ja":"Japanese", "ru":"Russian"}[language],
                "notes": self.memory.notes[:900],
                "glossary": {key:self.terms[key] for key in names[:30]},
                "previous": history, "bubbles": texts}
        messages = [{"role":"system", "content":system},
                    {"role":"user", "content":json.dumps(data, ensure_ascii=False)}]
        try:
            response = self.local.generate(messages, schema, min(2600, 250 + 2 * len(original)))
            if not isinstance(response, dict) or not isinstance(response.get("lines"), dict):
                return {}
            return response
        except (ValueError, KeyError, TypeError, IndexError):
            return {}
        except (OSError, HTTPException) as exc:
            self.model_error = str(exc)[:180]
            return {}

    def translate(self, texts, language, page, stage):
        if not self.recent:
            self.recent = self.memory.history(self.digest, page)
        result = []
        start = 0
        while start < len(texts):
            if self.cancelled():
                raise Stopped
            end = start + 1
            while end < min(start+12, len(texts)) and sum(map(len, texts[start:end+1])) <= 1300:
                end += 1
            batch = {str(i+1):normalise(texts[i], language, self.terms) for i in range(start, end)}
            # A caption with two words must not be drowned out by a long
            # previous dialogue. Keep the latest complete exchanges.
            limit = min(1400, max(240, 3 * sum(map(len, batch.values()))))
            history = self.recent[-limit:]
            if len(self.recent) > limit and "\n" in history:
                history = history.partition("\n")[2]
            inputs = dict(batch)
            if not self.model_error and sum(map(len, batch.values())) > 100:
                stage("Уточнюю зміст реплік")
                hints = self.ask(batch, language, history, CLARIFY).get("lines", {})
                for i, hint in hints.items():
                    if i in inputs and isinstance(hint, str) and 0 < len(hint) <= max(100, 2 * len(inputs[i])):
                        inputs[i] += " | " + hint
            stage("Перекладаю з контекстом")
            response = self.ask(inputs, language, history) if not self.model_error else {}
            lines = response.get("lines", {})
            for i, source in batch.items():
                if (short := _short(source, language)) is not None and len(source.split()) <= 2:
                    lines[i] = short
            missing = {i:s for i,s in batch.items() if not plausible(s, lines.get(i), language, history)}
            if missing and not self.model_error:
                stage("Перевіряю пропущені репліки")
                retry = self.ask(missing, language, "")
                lines.update({i:v for i,v in retry.get("lines", {}).items() if i in missing})
            terms = response.get("names")
            for item in terms[:6] if isinstance(terms, list) else ():
                if not isinstance(item, dict):
                    continue
                key, value = item.get("source"), item.get("uk")
                if (isinstance(key, str) and isinstance(value, str) and 1 < len(key) <= 48
                        and 1 < len(value) <= 60 and re.search("[А-ЯІЇЄҐ]", value)
                        and key.casefold() in " ".join(batch.values()).casefold()
                        and not any(k.casefold() == key.casefold() for k in self.terms)):
                    self.terms[key] = value
            summary = response.get("summary")
            if not missing and isinstance(summary, str) and summary.strip():
                self.summaries.append(summary.strip()[:250])
            for i, source in batch.items():
                target = lines.get(i)
                exact = next((v for k,v in self.memory.glossary.items()
                              if k.casefold() == source.casefold()), None)
                if exact:
                    target = exact
                if not exact and not plausible(source, target, language, history):
                    if self.cancelled():
                        raise Stopped
                    self.fallback += 1
                    stage("Повторюю локальний переклад")
                    target = _short(source, language) or self.fast.translate([source], language, self.cancelled)[0]
                    if not plausible(source, target, language):
                        self.unresolved += 1
                        # The renderer skips exact copies, even if OCR text was
                        # normalized for the model. Never erase this original.
                        result.append(texts[int(i) - 1])
                        continue
                target = format_uk(target)
                result.append(target)
                self.recent = (self.recent + "\n" + source + " → " + target)[-1400:]
            start = end
        return result
