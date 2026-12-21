"""Child process for long-running work. Status messages are UTF-8 JSON lines."""
import argparse
import json
from pathlib import Path
import sys
import traceback

from engine import process, Cancelled, SOURCE_SCRIPTS
from adaptive import MODES


def status(**message):
    print(json.dumps(message), flush=True)


def main():
    parser = argparse.ArgumentParser(description="MovaManga · PDF → українська")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--work", type=Path, required=True, help="Окрема папка сеансу")
    parser.add_argument("--lang", choices=tuple(SOURCE_SCRIPTS), default="en")
    parser.add_argument("--edge", type=int, default=2000)
    parser.add_argument("--font", default="auto")
    parser.add_argument("--page", nargs="+", type=int)
    parser.add_argument("--review", action="store_true")
    parser.add_argument("--mode", choices=MODES, default="fast")
    parser.add_argument("--series", default="")
    args = parser.parse_args()
    pages = None if not args.page else [i-1 for i in dict.fromkeys(args.page)]
    if pages is not None and min(pages) < 0:
        parser.error("Нумерація починається з 1")
    try:
        job = process(args.source, args.output, args.work, args.lang, args.edge, args.font,
                      pages, report=status, cancelled=(args.work / "stop").exists,
                      review=args.review, mode=args.mode, series_name=args.series)
    except Cancelled:
        status(cancelled=True)
        return 2
    except Exception as exc:
        traceback.print_exc()
        status(error=str(exc) or type(exc).__name__)
        return 1
    status(**job)
    return 0


if __name__ == "__main__":
    sys.exit(main())
