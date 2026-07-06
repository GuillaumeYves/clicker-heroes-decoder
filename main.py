"""Compatibility entry point for decoding Clicker Heroes saves.

Default behavior:
    python main.py

is equivalent to:
    python clicker_heroes_codec.py decode save.txt decoded_save.json --inspect
"""

from __future__ import annotations

import sys

from clicker_heroes_codec import main as codec_main


SUBCOMMANDS = {"decode", "encode", "inspect", "set", "-h", "--help"}


def _argv() -> list[str]:
    args = sys.argv[1:]
    if not args:
        return ["decode", "save.txt", "decoded_save.json", "--inspect"]
    if args[0] in SUBCOMMANDS:
        return args
    if args[0].startswith("-"):
        return ["decode", "save.txt", "decoded_save.json", *args]
    return ["decode", *args]


if __name__ == "__main__":
    raise SystemExit(codec_main(_argv()))
