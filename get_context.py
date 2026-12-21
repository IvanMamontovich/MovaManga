"""Download pinned free Qwen3.5 weights and a verified Windows llama.cpp build."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import time
from urllib.request import Request, urlopen
from zipfile import ZipFile

from get_translation import _verified

ROOT = Path(__file__).resolve().parent / "models" / "context"
MODEL = ROOT / "model.gguf"
VISION = ROOT / "mmproj-F16.gguf"
GEMMA = ROOT / "translategemma-4b-it.Q4_K_M.gguf"
HY = ROOT / "HY-MT1.5-1.8B-Q6_K.gguf"
EXTRA_MODELS = {
    GEMMA: ("mradermacher/translategemma-4b-it-GGUF", "d37868f759d2f817a43d28dd80cf9f982ffa62fd",
            2489909760, "81200d03e843d2ec1ece6eeafe7d13cb6e5211e1fcd336ade55790b683a08330"),
    HY: ("tencent/HY-MT1.5-1.8B-GGUF", "265b2e615a7dc9b06c435dc878829ad99a512ba2",
         1474785216, "c3819200ab9a79cb29b9a05ce8920e2eb01ae7ce520094fc5b57356494f3c641"),
}


def extra_missing():
    return [p.name for p, (_, _, size, _) in EXTRA_MODELS.items()
            if not p.is_file() or p.stat().st_size != size]


def install_extra():
    for path, (repo, revision, size, sha) in EXTRA_MODELS.items():
        if _verified(path, size, sha):
            continue
        url = f"https://huggingface.co/{repo}/resolve/{revision}/{path.name}"
        temp = path.with_suffix(".gguf.part")
        print(f"Downloading {path.name}", flush=True)
        with urlopen(url, timeout=120) as response, temp.open("wb") as handle:
            shutil.copyfileobj(response, handle, length=1024**2)
        if not _verified(temp, size, sha):
            raise IOError(f"{path.name}: SHA-256 mismatch")
        temp.replace(path)

SERVER = ROOT / "bin" / "llama-server.exe"
GPU_SERVER = ROOT / "vulkan" / "llama-server.exe"
CUDA_SERVER = ROOT / "cuda" / "llama-server.exe"
WEIGHTS = ("https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/"
           "e87f176479d0855a907a41277aca2f8ee7a09523/Qwen3.5-4B-Q4_K_M.gguf")
SIZE = 2740937888
SHA = "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"
LLAMA = "https://github.com/ggml-org/llama.cpp/releases/download/b13526/llama-b13526-bin-win-cpu-x64.zip"
ARCHIVE_SHA = "143ba3c139075cff930f65b2a8a042e4fdfbb1494df7d594e785d2d8a5477be2"
VULKAN = LLAMA.replace("win-cpu", "win-vulkan")
VULKAN_SHA = "c33bd0cfc352f926aed876feee6648c48e95ca96c06e4bf4a2d8024ff1ceeb61"
CUDA = LLAMA.replace("win-cpu", "win-cuda-12.4")
CUDA_SHA = "4e184bd798f295d0616821c07d824346c5d578ecd25fe044c503f9edf53db8d4"
CUDART = LLAMA.rsplit("/", 1)[0] + "/cudart-llama-bin-win-cuda-12.4-x64.zip"
CUDART_SHA = "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6"


def installed():
    return SERVER.is_file() and MODEL.is_file() and MODEL.stat().st_size == SIZE


def chunk(bounds):
    start, end = bounds
    target = ROOT / f"part-{start}.part"
    if target.exists() and target.stat().st_size == end - start:
        return target
    req = Request(WEIGHTS, headers={"Range": f"bytes={start}-{end-1}"})
    for attempt in range(4):
        try:
            with urlopen(req, timeout=100) as response:
                if response.headers.get("Content-Range") != f"bytes {start}-{end-1}/{SIZE}":
                    raise IOError("Unexpected response range")
                with target.open("wb") as stream:
                    shutil.copyfileobj(response, stream, length=1024**2)
            if target.stat().st_size != end-start:
                raise IOError("Incomplete download")
            return target
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2**attempt)


def runtime(filename, url, size, sha, server):
    package = ROOT / filename
    if not _verified(package, size, sha):
        with urlopen(url, timeout=120) as source, package.open("wb") as out:
            shutil.copyfileobj(source, out)
        if not _verified(package, size, sha):
            raise IOError("llama.cpp: SHA-256 mismatch")
    if not server.exists():
        with ZipFile(package) as archive:
            archive.extractall(server.parent)


def main():
    import sys
    ROOT.mkdir(exist_ok=True, parents=True)
    runtime("llama.zip", LLAMA, 27726376, ARCHIVE_SHA, SERVER)
    if "--cuda" in sys.argv:
        runtime("cuda.zip", CUDA, 408259842, CUDA_SHA, CUDA_SERVER)
        runtime("cudart.zip", CUDART, 391443627, CUDART_SHA, CUDA_SERVER.parent / "cudart64_12.dll")
    elif "--vulkan" in sys.argv:
        runtime("vulkan.zip", VULKAN, 31107162, VULKAN_SHA, GPU_SERVER)
    if not _verified(MODEL, SIZE, SHA):
        step = 32 * 1024**2
        ranges = [(i, min(i + step, SIZE)) for i in range(0, SIZE, step)]
        temp = ROOT / "model.download"
        with ThreadPoolExecutor(4) as pool, temp.open("wb") as dst:
            for i, part in enumerate(pool.map(chunk, ranges), 1):
                with part.open("rb") as src:
                    shutil.copyfileobj(src, dst, length=1024**2)
                print(f"Qwen3.5: {i}/{len(ranges)}", flush=True)
        for start, _ in ranges:
            (ROOT / f"part-{start}.part").unlink(missing_ok=True)
        if not _verified(temp, SIZE, SHA):
            raise IOError("Qwen3.5: SHA-256 mismatch")
        temp.replace(MODEL)
    if "--quality" in sys.argv:
        install_extra()
    print("Qwen3.5 + llama.cpp: OK")


if __name__ == "__main__":
    main()
