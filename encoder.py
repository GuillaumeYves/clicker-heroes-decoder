"""Compatibility entry point for encoding Clicker Heroes saves.

Default behavior:
    python encoder.py

is equivalent to:
    python clicker_heroes_codec.py encode decoded_save.json new_save.txt
"""

from __future__ import annotations

import sys

from clicker_heroes_codec import main as codec_main


SUBCOMMANDS = {"decode", "encode", "inspect", "set", "-h", "--help"}


def _argv() -> list[str]:
    args = sys.argv[1:]
    if not args:
        return ["encode", "decoded_save.json", "new_save.txt"]
    if args[0] in SUBCOMMANDS:
        return args
    if args[0].startswith("-"):
        return ["encode", "decoded_save.json", "new_save.txt", *args]
    return ["encode", *args]


if __name__ == "__main__":
    raise SystemExit(codec_main(_argv()))
