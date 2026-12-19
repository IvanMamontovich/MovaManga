"""One-time, optional OCR model installation. Run with Python 3.12+.

The recognizer uses local files only. This installer never needs a PDF.

Sources and licenses as listed in the model cards
https://huggingface.co/kuanhusn/mangayaku-onnx-int8
    dmMaze/comic-text-detector (GPL-3.0).
    kha-white/manga-ocr via mayocream, quantized by kuanhusn (Apache-2.0).
https://huggingface.co/monkt/paddleocr-onnx
    English and East Slavic PP-OCRv5, PaddlePaddle (Apache-2.0).
https://huggingface.co/sapienkit/LaMa-ONNX
    LaMa image inpainting, Suvorov et al. (Apache-2.0).
"""

from pathlib import Path

MODEL_DIR = Path(__file__).resolve().parent / "models" / "ocr"
MANGA = "https://huggingface.co/kuanhusn/mangayaku-onnx-int8/resolve/main/"
PADDLE = "https://huggingface.co/monkt/paddleocr-onnx/resolve/main/languages/english/"
ESLAV = ("https://huggingface.co/monkt/paddleocr-onnx/resolve/"
         "7b02d0a30a07ba2b92ad1ff5a8941ae2c633de65/languages/eslav/")

# File, source, byte count and SHA-256. Pin the contents, including dictionaries.
FILES = {
    "comic-text-detector.onnx": (
        MANGA + "comic-text-detector.onnx", 94669756,
        "1a86ace74961413cbd650002e7bb4dcec4980ffa21b2f19b86933372071d718f",
    ),
    "encoder_int8.onnx": (
        MANGA + "encoder_int8.onnx", 88720502,
        "57e72eedf7b3b21ba986e8d6b66b2ea1ee6b77e4f8cb066bc95e8aad8db3bd61",
    ),
    "decoder_int8.onnx": (
        MANGA + "decoder_int8.onnx", 44940527,
        "681c79789d4a92e47ffdb4e715c1c35c5476284a05d53e1ee5a8998c28ff3878",
    ),
    "vocab.txt": (
        MANGA + "vocab.txt", 30216,
        "5cb5c5586d98a2f331d9f8828e4586479b0611bfba5d8c3b6dadffc84d6a36a3",
    ),
    "en_ppocr.onnx": (
        PADDLE + "rec.onnx", 7830888,
        "4e16deb22c4da6468bdca539b2cd3c8687825538b67109177c47d359ab994cd7",
    ),
    "en_dict.txt": (
        PADDLE + "dict.txt", 1416,
        "e025a66d31f327ba0c232e03f407ae8d105e1e709e7ccb3f408aa778c24e70d6",
    ),
    "ru_ppocr.onnx": (
        ESLAV + "rec.onnx", 7870092,
        "dc6bf0e855247decce214ba6dae5bc135fa0ad725a5918a7fcfb59fad6c9cdee",
    ),
    "ru_dict.txt": (
        ESLAV + "dict.txt", 1663,
        "3e95f1581557162870cacdba5af91a4c6be2890710d395b0c3c7578e7ee5e6eb",
    ),
}


def install(directory=MODEL_DIR, files=FILES):
    import hashlib
    import time
    from urllib.request import urlopen

    directory.mkdir(parents=True, exist_ok=True)
    for name, (url, size, digest) in files.items():
        target = directory / name
        if target.is_file() and target.stat().st_size == size:
            with target.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == digest:
                    print("OK", name)
                    continue
        part = target.with_suffix(target.suffix + ".part")
        for attempt in range(3):
            try:
                print("Downloading", name, flush=True)
                checksum = hashlib.sha256()
                with urlopen(url, timeout=90) as response, part.open("wb") as stream:
                    while chunk := response.read(1024 * 1024):
                        if stream.tell() + len(chunk) > size:
                            raise ValueError(f"{name} exceeds expected size")
                        checksum.update(chunk)
                        stream.write(chunk)
                if checksum.hexdigest() != digest:
                    raise ValueError(f"{name} failed integrity check")
                part.replace(target)
                break
            except (OSError, ValueError):
                if attempt == 2:
                    raise
                time.sleep(2**attempt)
            finally:
                part.unlink(missing_ok=True)


if __name__ == "__main__":
    install()
    install(MODEL_DIR.parent / "cleanup", {
        "lama_fp32.onnx": (
            "https://huggingface.co/sapienkit/LaMa-ONNX/resolve/main/lama_fp32.onnx",
            208044816,
            "1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6",
        )
    })
