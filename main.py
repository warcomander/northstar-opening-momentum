"""Sandbox entrypoint: copy the bind receipt to /output, byte for byte.

The live race runs outside the sandbox (bot.py); the grader only reads
PREDICTED.json, so this program is deliberately tiny and deterministic.
"""
import os
import shutil
import sys
from pathlib import Path


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    src = bot_dir / "PREDICTED.json"
    if not src.is_file():
        print(f"missing bind receipt at {src}", file=sys.stderr)
        return 1
    # Byte-identical copy: the receipt signature covers these exact bytes,
    # so never re-serialise the JSON here.
    shutil.copyfile(src, output_dir / "PREDICTED.json")
    print("PREDICTED.json copied to /output")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
