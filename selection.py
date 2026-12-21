"""Translation memory, style statistics and selection. No network or model calls."""
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re
import unicodedata

from contextual import format_uk, plausible


def read_examples(filename, language):
    path = Path(filename)
    if path.stat().st_size > 16 * 1024**2:
        raise ValueError("Файл прикладів завеликий. Межа — 16 МБ.")
    text = path.read_text("utf-8-sig")
    terms = {}
    if path.suffix.lower() == ".jsonl":
        data = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        data = json.loads(text)
    if isinstance(data, dict):
        if data.get("source", language) != language or data.get("target", "uk") != "uk":
            raise ValueError("Виберіть мову оригіналу, що відповідає профілю.")
        terms = data.get("glossary", {})
        data = [{"source":s, "translation":t} for group in data["examples"].values()
                for s,t in group]
    if not isinstance(data, list) or not isinstance(terms, dict):
        raise ValueError("Невідомий формат прикладів.")
    if not all(isinstance(s, str) and isinstance(t, str) and s.strip() and t.strip()
               and max(len(s), len(t)) <= 150 and '\n' not in s+t for s,t in terms.items()):
        raise ValueError("Невірний формат словника.")
    pairs = []
    for r in data:
        if not isinstance(r, dict) or r.get("approved", True) is not True:
            continue
        if r.get("from", r.get("lang", language)) != language or r.get("to","uk") != "uk":
            continue
        s, t = r.get("source"), r.get("translation", r.get("text"))
        if isinstance(s, str) and isinstance(t, str) and s.strip() and t.strip():
            pairs.append((s, t))
    if not pairs or len(pairs) > 3000:
        raise ValueError("Потрібно від 1 до 3000 перевірених пар для вибраної мови.")
    return terms, pairs


def folded(s):
    return "".join(c for c in s.casefold() if c.isalnum())


def words(text):
    tokens = set(re.findall(r"[^\W_]{3,}", text.casefold()))
    for span in re.findall("[ぁ-ヿ一-鿿]+", text):
        tokens.update(span[i:i+2] for i in range(len(span)-1))
    return tokens


def grams(text, size):
    return Counter(text[i:i+size] for i in range(len(text)-size+1))


def similarity(left, right):
    a, b = folded(left), folded(right)
    if a == b:
        return 1.
    n = min(4, len(a), len(b))
    return sum(2 * (grams(a, k) & grams(b, k)).total() / (len(a)+len(b)-2*k+2)
               for k in range(1, n+1)) / max(1, n)


def clean_answer(source, answer, lang):
    if not isinstance(answer, str):
        return ""
    text = format_uk(answer)
    if "|" in text:
        parts = [s.strip() for s in text.split("|")]
        if len(set(parts)) != 1:
            return ""
        text = parts[0]
    if (not plausible(source, text, lang) or re.search(r"[\u3400-\u9fff\uac00-\ud7af]|https?://|<[^>]*>", text, re.I)
            or Counter(re.findall(r"\d+", source)) != Counter(re.findall(r"\d+", text))):
        return ""
    if len(folded(source)) >= 15 and len(folded(text)) < len(folded(source)) * .22 and lang != "ja":
        return ""
    if re.search(r"\b([a-z]{3,})\b", text, re.I | re.ASCII):
        original = set(re.findall("[a-z]+", source.lower()))
        if any(w not in original for w in re.findall("[a-z]{3,}", text.lower())):
            return ""
        if re.search(r"\b(?:the|and|but|you|your|are|this|that|was|were|have|with)\b", text, re.I | re.ASCII):
            return ""
    return text


def polish(source, text):
    """Conservative local edits for common calques. Never edit approved pairs."""
    if re.search(r"\blet me give you\b", source, re.I):
        text = re.sub(r"(?<!\w)Дозволь(?:те)? (?:мені )?дати (вам|тобі)\b",
                      r"Я дам \1", text)
    if re.search(r"\b(?:teach(?:es|ing)?|taught|learn(?:ed|ing|t)?)\b", source, re.I):
        # Вчити когось чого. Restrict changes to known noun forms and a
        # teaching verb so that a dative in an unrelated clause is untouched.
        nouns = {"словам":"слів", "мовам":"мов", "правилам":"правил",
                 "трюкам":"трюків", "прийомам":"прийомів", "речам":"речей"}
        modifiers = {"різним":"різних", "багатьом":"багатьох", "новим":"нових",
                     "цим":"цих", "таким":"таких", "всім":"усіх", "усім":"усіх"}
        def case(match):
            modifier = modifiers.get((match[2] or "").lower(), "")
            if modifier and re.search(r"\ball (?:kinds|sorts) of\b", source, re.I):
                modifier = "різних"
            return match[1] + (modifier + " " if modifier else "") + nouns[match[3].lower()]
        text = re.sub(r"(\b(?:на)?[ву]ч(?:ить|у|иш|ать|ив|ила|или|ати|ити|ав|ала|али) "
                      r"(?:(?:мене|тебе|нас|його|її|вас|їх) )?)"
                      r"(?:(" + "|".join(modifiers) + r") )?(" + "|".join(nouns) + r")\b",
                      case, text, flags=re.I)
    return text


def has_term(source, term):
    if re.search("[ぁ-ヿ一-鿿]", term):
        return term in source
    return bool(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", source, re.I))


def canonical(name):
    """Fold likely variation in transliteration for matching proper names only."""
    return unicodedata.normalize("NFC", name.casefold()).translate(str.maketrans("иґе", "ігє"))


def character_genders(notes):
    """Only explicit declarations such as 'Ліна — дівчина' in the series notes."""
    labels = {"дівчина", "дівчинка", "жінка", "вона", "сестра", "донька", "мати"}
    male = {"юнак", "хлопець", "хлопчик", "чоловік", "він", "брат", "син", "батько"}
    result = {}
    for name, role in re.findall(r"(?<!\w)([А-ЯІЇЄҐ][а-яіїєґ’'-]+)\s*[-—–:]\s*(\w+)", notes):
        if role.lower() in labels | male:
            result[name] = "female" if role.lower() in labels else "male"
    return result


_AGREEMENT = [
    ("готовий", "готова"), ("впевнений", "впевнена"), ("певен", "певна"),
    ("сам", "сама"), ("живий", "жива"), ("втомився", "втомилася"),
    ("забув", "забула"), ("прийшов", "прийшла"), ("зрозумів", "зрозуміла"),
    ("був", "була"), ("бачив", "бачила"), ("чув", "чула"), ("сказав", "сказала"),
]


class Style:
    def __init__(self, examples, glossary, notes=""):
        self.examples, self.glossary = examples, glossary
        self.genders = character_genders(notes)
        self.exact = {s.casefold(): t for s,t in examples}
        self.length = sum(len(folded(t)) for _, t in examples) / max(
            1, sum(len(folded(s)) for s,_ in examples))
        self.counts = [Counter() for _ in range(5)]
        self.source_count, self.target_count = Counter(), Counter()
        self.lexicon = defaultdict(Counter)
        self.index = []
        for source,target in examples:
            s = " " + re.sub("[^а-яіїєґ]+", " ", target.lower()).strip() + " "
            for n in range(1, 5):
                self.counts[n].update(grams(s, n))
            src, dst = words(source), words(target)
            self.source_count.update(src)
            self.target_count.update(dst)
            self.index.append((source, target, src))
            if len(src) <= 75 and len(dst) <= 75:
                for w in src:
                    self.lexicon[w].update(dst)
        self.total = self.counts[1].total()

    def examples_for(self, batch):
        skip = set("the this that there you they like for your what about was have are with who him her will not from why all and could would had that she his how one really here were going like just when but".split())
        wanted = words(" ".join(batch)) - skip
        current = {s.casefold() for s in batch}
        ranked = []
        for src, dst, tokens in self.index:
            shared = tokens & wanted
            if not shared or src.casefold() in current or len(src)+len(dst) > 480:
                continue
            weight = sum(math.log((len(self.examples)+1) / self.source_count[k]) for k in shared)
            ranked.append((weight/max(1, len(tokens-skip))**.4, src, dst))
        return [[s,t] for _,s,t in sorted(ranked, reverse=True)[:3]]

    def score(self, source, target):
        if not self.examples:
            return 0.
        s = " " + re.sub("[^а-яіїєґ]+", " ", target.lower()).strip() + " "
        lm = 0.
        for i in range(1, len(s)):
            prob = 1/36
            for k in range(1, min(4, i+1)+1):
                prev = s[i+1-k:i]
                den = self.counts[k-1][prev] if prev else self.total
                prob = (self.counts[k][prev+s[i]] + 6*prob) / (den+6)
            lm += math.log(prob)
        seen = words(source) & self.lexicon.keys()
        dst = words(target)
        lexical = sum(max((self.lexicon[w][v]/(2+self.target_count[v]) for v in dst), default=0.)
                      for w in seen) / max(len(seen), 1)
        ratio = (len(folded(target))+3)/(len(folded(source))*self.length+3)
        return .11*lm/max(1,len(s)-1) + .36*lexical - .13*abs(math.log(ratio))

    def restore_names(self, source, text):
        for name, target in self.glossary.items():
            if (not target.istitle() or not target.isalpha() or len(target)<4
                    or not has_term(source, name)):
                continue
            def repair(match):
                observed = match[0]
                if (observed[0].isupper() and len(observed)==len(target)
                        and canonical(observed) == canonical(target)):
                    return target
                return observed
            text = re.sub(r"[А-Яа-яІіЇїЄєҐґ]+", repair, text)
        # Restrict agreement fixes to a direct, explicitly named addressee.
        # A statement about another character must retain its own gender.
        for name, gender in self.genders.items():
            if not (re.match(re.escape(name) + r"[,!]\s*", text) or
                    re.search(r",\s*" + re.escape(name) + r"[.!?…]*$", text)):
                continue
            for m, f in _AGREEMENT:
                wrong, right = (m, f) if gender == "female" else (f, m)
                text = re.sub(r"(\bти\s+(?:(?:вже|ще|не|точно|справді)\s+){0,2})" + wrong + r"\b",
                              lambda match: match[1] + right, text, flags=re.I)
            break
        return text

    def choose(self, source, candidates, lang):
        choices = []
        for name, answer in candidates.items():
            s = clean_answer(source, answer, lang)
            if s:
                choices.append((name, self.restore_names(source,s)))
        if not choices:
            return "", True
        terms = [v.lower() for k,v in self.glossary.items() if has_term(source,k)]
        def rank(candidate):
            key, text = candidate
            support = sum(similarity(text, other) for n,other in choices if key!=n) / max(1,len(choices)-1)
            cost = .09 if ("?" in source) != ("?" in text) else 0
            for term in terms:
                stem = term[:-1] if len(term)>4 and term[-1] in "аияійеь" else term
                if stem not in text.lower():
                    cost += .52
            if len(folded(source)) > 9 and len(folded(text)) < .32*len(folded(source)):
                cost += .5
            return support + self.score(source, text) - cost, support, -cost
        winner = max(choices, key=rank)
        _, support, neg = rank(winner)
        return polish(source,winner[1]), neg <= -.35 or (len(choices)>1 and support < .29)
