"""TranslateGemma 4B via the native completion endpoint of the local llama.cpp runner."""
from contextual import LocalModel, normalise, format_uk
from get_context import GEMMA

LANGUAGES = {"ja": "Japanese", "en": "English", "ru": "Russian"}


def prompt(source, language):
    # The GGUF chat template takes structured source_lang_code and target_lang_code.
    # llama.cpp's plain OpenAI message format drops those fields. Render the text turn
    # directly using the model's translation template and its three newline separator.
    lang = LANGUAGES[language]
    return (f"<start_of_turn>user\nYou are a professional {lang} ({language}) to "
            f"Ukrainian (uk) translator. Your goal is to accurately convey the meaning and "
            f"nuances of the original {lang} text while adhering to Ukrainian grammar, "
            "vocabulary, and cultural sensitivities.\n"
            "Produce only the Ukrainian translation, without any additional explanations or "
            f"commentary. Please translate the following {lang} text into Ukrainian:\n\n\n"
            f"{source.strip()}<end_of_turn>\n<start_of_turn>model\n")


class Gemma:
    def __init__(self, cancelled):
        self.model = LocalModel(cancelled, weights=GEMMA)

    def close(self):
        self.model.close()

    def translate(self, text, language, glossary=None):
        source = normalise(text, language, glossary or {})
        response = self.model.infer("/completion", {
            "prompt": prompt(source, language), "temperature": 0, "seed": 42,
            "n_predict": min(800, 64 + 3*len(source)), "cache_prompt": True,
            "stop": ["<end_of_turn>", "<start_of_turn>"],
        })
        return format_uk(response["content"])
