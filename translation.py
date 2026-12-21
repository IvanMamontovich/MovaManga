"""English, Japanese and Russian dialogue to Ukrainian using only local files."""

import os
import re
import unicodedata
from collections.abc import Callable

from get_translation import DIRECTORY, FILES

_LANGUAGES = {"en": "eng_Latn", "ja": "jpn_Jpan", "ru": "rus_Cyrl"}
_TARGET = "ukr_Cyrl"
_BATCH = 12

# NLLB often supplies an imaginary reply or translates a short exclamation
# as an infinitive. Only match the *entire* utterance, never parts of a name.
_DIALOGUE = {
    "en": {
        "hey": "Гей", "hi": "Привіт", "hello": "Привіт", "hello there": "Привіт",
        "hello, world": "Привіт, світе", "how are you": "Як ти", "yes": "Так",
        "no": "Ні", "oh no": "О ні", "oh, no": "О ні", "what": "Що", "huh": "Га",
        "stop": "Стій", "wait": "Зачекай", "run": "Біжи", "help": "Допоможіть",
        "let's go": "Ходімо", "thank you": "Дякую", "thanks": "Дякую",
        "you're welcome": "Будь ласка", "what's your name": "Як тебе звати",
        "good night": "На добраніч", "good morning": "Доброго ранку",
        "mom": "Мамо", "mommy": "Матусю", "dad": "Тату", "daddy": "Татусю",
        "i know": "Я знаю", "i don't know": "Не знаю", "i'm sorry": "Вибач",
        "are you okay": "З тобою все гаразд", "are you all right": "З тобою все гаразд",
        "see you": "Побачимося", "see you tomorrow": "До завтра", "thanks a lot": "Дуже дякую",
    },
    "ja": {
        "こんにちは": "Привіт", "こんばんは": "Добрий вечір", "おはよう": "Доброго ранку",
        "おはようございます": "Доброго ранку", "おやすみ": "На добраніч",
        "おやすみなさい": "На добраніч", "さようなら": "До побачення", "また明日": "До завтра",
        "はい": "Так", "いいえ": "Ні", "えっ": "Га", "何": "Що", "なに": "Що",
        "ありがとう": "Дякую", "ありがとうございます": "Дякую", "ごめん": "Вибач",
        "ごめんなさい": "Вибачте", "待って": "Зачекай", "助けて": "Допоможіть",
        "行こう": "Ходімо", "頑張って": "Тримайся", "やった": "Ура",
        "すごい": "Ого", "大丈夫?": "Усе гаразд?", "今何時ですか": "Котра година",
    },
    "ru": {
        "привет": "Привіт", "здравствуй": "Привіт", "здравствуйте": "Вітаю",
        "привет, мир": "Привіт, світе", "как дела": "Як справи",
        "доброе утро": "Доброго ранку", "добрый день": "Добрий день",
        "добрый вечер": "Добрий вечір", "спокойной ночи": "На добраніч",
        "пока": "Бувай", "до свидания": "До побачення", "до завтра": "До завтра",
        "спасибо": "Дякую", "большое спасибо": "Дуже дякую",
        "пожалуйста": "Будь ласка", "не за что": "Нема за що", "прости": "Пробач",
        "да": "Так", "нет": "Ні", "о нет": "О ні", "о, нет": "О ні",
        "что": "Що", "кто": "Хто", "где": "Де", "когда": "Коли", "почему": "Чому",
        "как тебя зовут": "Як тебе звати", "который час": "Котра година",
        "ты в порядке": "З тобою все гаразд", "я в порядке": "Зі мною все гаразд",
        "вот это да": "Оце так", "не может быть": "Не може бути", "не знаю": "Не знаю",
        "стой": "Стій", "погоди": "Зачекай", "подожди": "Зачекай", "жди": "Чекай",
        "беги": "Біжи", "быстрее": "Швидше", "скорее": "Мерщій", "сюда": "Сюди",
        "уходи": "Іди геть", "пойдем": "Ходімо", "идем": "Ходімо", "пошли": "Ходімо",
        "помоги": "Допоможи", "помоги мне": "Допоможи мені", "помогите": "Допоможіть",
        "спасите": "Рятуйте", "не бойся": "Не бійся", "не двигайся": "Не рухайся",
    },
}


def missing_models() -> list[str]:
    """Fast preflight. The installer performs the full digest check."""
    return [name for name, (size, _) in FILES.items()
            if not (DIRECTORY / name).is_file() or (DIRECTORY / name).stat().st_size != size]


def _sentences(text: str, language: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).replace("’", "'")
    if language == "en":
        text = re.sub(r"(?<=[a-zA-Z])-[ \t]*\r?\n\s*(?=[a-zA-Z])", "", text)
        # Narrow apostrophes frequently turn into spaces in scanned lettering.
        text = re.sub(r"(?i)\b(I|YOU|WE|THEY|HE|SHE|IT|THAT|THERE|WHAT|WHO|LET) (M|RE|LL|VE|S|D)\b",
                      r"\1'\2", text)
        text = re.sub(r"(?i)\b(DON|DIDN|HASN|HAVEN|ISN|CAN|WON|WASN|COULDN|WOULDN|DOESN) T\b",
                      r"\1'T", text)
    elif language == "ru":
        # OCR and PDF extraction may join rows with either spaces or newlines.
        # Reassemble wrapped words, preserving e.g. «кто-то» and «где-нибудь».
        text = re.sub(r"(?i)(?<=[а-яё])(?:[-‐]\s+|\u00ad\s*)(?=([а-яё]+))",
                      lambda m: "-" if m[1].casefold() in {"то", "либо", "нибудь", "таки"}
                      else "", text)
    else:
        text = re.sub(r"(?<![a-zA-Z0-9])\s+|\s+(?![a-zA-Z0-9])", "", text)
    text = " ".join(text.split())
    text = re.sub(r"(?<=\w)\s+([,.!?])", r"\1", text)
    text = re.sub(r"(?<=[!?])\s+(?=[!?])", "", text)
    # Feed the model individual sentences. Otherwise short manga dialogue
    # such as 見て！猫だ！ often loses its second clause.
    if language == "ja":
        boundary = r"(?<=[!?。])(?=[^!?。\s」』])"
    elif language == "ru":
        boundary = r"(?<=[!?])\s*(?=\w)|(?<=\.)\s+(?=\w)"
    else:
        boundary = r"(?i)(?<!\bmr\.)(?<!\bmrs\.)(?<!\bms\.)(?<!\bdr\.)(?<=[.!?])\s+(?=\w)"
    parts = []
    for part in re.split(boundary, text):
        if not part:
            continue
        if language == "en" and part.isupper():
            part = re.sub(r"\bi\b", "I", part.capitalize())
        elif language == "ru" and part.isupper():
            part = part.capitalize()
        # Bound the context of unpunctuated OCR paragraphs without truncation.
        while len(part) > 320:
            end = part.rfind(" ", 160, 320)
            end = end if end != -1 else 320
            parts.append(part[:end])
            part = part[end:].lstrip()
        if part:
            parts.append(part)
    return parts


def _ending(text: str) -> str:
    suffix = text[len(text.rstrip(".?!。…！？")):]
    suffix = suffix.replace("！", "!").replace("？", "?")
    return suffix.replace("。", ".").replace("...", "…")


def _short(text: str, language: str) -> str | None:
    if not any(c.isalpha() for c in text):
        return text
    phrases = _DIALOGUE[language]
    key = text.casefold()
    if language == "en":
        key = key.replace("’", "'")
    if language == "ru":
        key = key.replace("ё", "е")
    if key in phrases:
        return phrases[key]
    match = phrases.get(key.rstrip(".?!。…！？"))
    return match + _ending(text) if match else None


def _best(source: str, choices: list[str]) -> str:
    """Prefer a single Ukrainian reply with no generated speaker or echo."""
    options = [re.sub(r"^[-–—]\s+", "", s.strip()) for s in choices if s.strip()]
    if not options:
        return ""

    def penalty(candidate):
        return (bool(re.search(r"[ыэёъЫЭЁЪ]|<unk>", candidate)),
                not bool(re.search("[а-яА-ЯіІїЇєЄґҐ]", candidate)),
                bool(re.search(r"[?!.]\s+[-–—]?\s*\w", candidate)),
                bool(re.search(r"\b(\w+),\s+\1\b", candidate, re.I)))

    text = min(options, key=penalty)
    text = re.sub(r"(?<=[а-яА-ЯіІїЇєЄґҐ])'(?=[а-яА-ЯіІїЇєЄґҐ])", "’", text)
    text = re.sub(r"\s+([,.!?])", r"\1", text)
    if ending := _ending(source):
        text = text.rstrip(".!?… ") + ending
    return text


class Translator:
    """One reusable CPU model. Loading is deferred until the first neural batch."""

    def __init__(self):
        self._model = None

    def _load(self):
        if self._model is not None:
            return
        if missing := missing_models():
            raise FileNotFoundError("Бракує файлів моделі перекладу: " + ", ".join(missing))
        import ctranslate2
        import sentencepiece

        self._tokenizer = sentencepiece.SentencePieceProcessor(
            model_proto=(DIRECTORY / "sentencepiece.bpe.model").read_bytes()
        )
        # Passing file contents avoids the ANSI-path limitation of some
        # Windows CTranslate2 builds when a user has a Cyrillic profile name.
        files = None
        if os.name == "nt" and not str(DIRECTORY).isascii():
            files = {name: (DIRECTORY / name).read_bytes() for name in
                     ("config.json", "model.bin", "shared_vocabulary.json")}
        self._model = ctranslate2.Translator(
            str(DIRECTORY), files=files, device="cpu", compute_type="int8",
            intra_threads=min(6, max(1, (os.cpu_count() or 2) // 2)),
        )

    def _batch(self, items: list[str], language: str) -> list[str]:
        tokens = [[_LANGUAGES[language], *self._tokenizer.encode(s, out_type=str), "</s>"]
                  for s in items]
        results = self._model.translate_batch(
            tokens, target_prefix=[[_TARGET]] * len(items),
            beam_size=3, num_hypotheses=3, no_repeat_ngram_size=3, disable_unk=True,
            max_decoding_length=min(512, 16 + 3 * max(map(len, tokens))),
        )
        return [_best(source, [self._tokenizer.decode(h[1:]) for h in result.hypotheses])
                for source, result in zip(items, results, strict=True)]

    def translate(self, texts: list[str], language: str,
                  cancelled: Callable[[], bool] = lambda: False) -> list[str]:
        """Return one translation per input, leaving unfinished bubbles blank."""
        if language not in _LANGUAGES:
            raise ValueError(f"Непідтримувана мова: {language}")
        if cancelled():
            return [""] * len(texts)
        bubbles = [_sentences(text, language) for text in texts]
        unique = dict.fromkeys(s for parts in bubbles for s in parts)
        done = {s: _short(s, language) for s in unique}
        pending = sorted((s for s in done if done[s] is None), key=len)
        for offset in range(0, len(pending), _BATCH):
            if cancelled():
                break
            self._load()
            if cancelled():
                break
            items = pending[offset:offset + _BATCH]
            done.update(zip(items, self._batch(items, language), strict=True))
        return [" ".join(done[s] for s in parts) if all(done[s] for s in parts) else ""
                for parts in bubbles]
