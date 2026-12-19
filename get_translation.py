"""One-time installer for Meta AI NLLB-200 distilled 600M.

Original: https://huggingface.co/facebook/nllb-200-distilled-600M
Converted to CTranslate2 int8 by mydubber-org; weights and bundled license:
https://huggingface.co/mydubber-org/nllb-200-distilled-600M-ct2-int8
CC BY-NC 4.0, https://creativecommons.org/licenses/by-nc/4.0/
"""

import hashlib
from pathlib import Path

DIRECTORY = Path(__file__).resolve().parent / "models" / "translation"
BASE_URL = ("https://huggingface.co/mydubber-org/nllb-200-distilled-600M-ct2-int8/"
            "resolve/9e63a771e9ec358ef812d2ea149d97e16d5f8cee/")
FILES = {
    "LICENSE": (19347, "41003d4a74749c0220e33dd415042164b5a1093ed401f36277234f772d22d3d0"),
    "config.json": (233, "72901fbd8abd89fb5cf4a388f26fc681f5c4c58a1e1a88b30b879f107270e7ee"),
    "shared_vocabulary.json": (6177383, "768aa4170693765cb4c62fc485ea4fd954cd3e5a44bc645d11d83f41f2393776"),
    "sentencepiece.bpe.model": (4852054, "14bb8dfb35c0ffdea7bc01e56cea38b9e3d5efcdcb9c251d6b40538e1aab555a"),
    "model.bin": (619704329, "2dd4860e679616ff223f46b7d8262d816996a7f25aea0adc39836131b1ef8558"),
}


def _verified(path: Path, size: int, digest: str) -> bool:
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def main():
    from shutil import copyfileobj
    from urllib.request import urlopen

    DIRECTORY.mkdir(parents=True, exist_ok=True)
    for name, (size, digest) in FILES.items():
        target = DIRECTORY / name
        if _verified(target, size, digest):
            continue
        temp = DIRECTORY / (name + ".part")
        if not _verified(temp, size, digest):
            print(f"NLLB: {name} ({size:,} bytes)", flush=True)
            with urlopen(BASE_URL + name, timeout=120) as source, temp.open("wb") as out:
                copyfileobj(source, out, length=1024 * 1024)
            if not _verified(temp, size, digest):
                raise RuntimeError(f"NLLB: SHA-256 mismatch for {name}.")
        temp.replace(target)
    print("NLLB: OK")


if __name__ == "__main__":
    main()
