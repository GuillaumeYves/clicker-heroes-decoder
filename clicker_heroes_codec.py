"""Clicker Heroes save decoder, encoder, and small editing CLI.

The common Clicker Heroes save format is:

    32-character magic prefix + base64(raw-deflate(UTF-8 JSON))

This module keeps the codec functions reusable while also exposing a command
line tool for decode, encode, inspect, and simple field edits.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import re
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence
from urllib.parse import unquote


MAGIC = "7e8bb5a89f2842ac4af01b3b7e228592"
HEX_PREFIX_RE = re.compile(r"^[0-9a-fA-F]{32}")
BASE64_RE = re.compile(r"^[A-Za-z0-9+/=_-]*$")

DECODE_WBITS = (
    ("raw deflate", -zlib.MAX_WBITS),
    ("zlib", zlib.MAX_WBITS),
    ("gzip/zlib auto", zlib.MAX_WBITS | 32),
)

ENCODE_WBITS = {
    "raw": -zlib.MAX_WBITS,
    "zlib": zlib.MAX_WBITS,
    "gzip": zlib.MAX_WBITS | 16,
}

INTERESTING_KEY_TERMS = (
    "gold",
    "money",
    "coin",
    "ruby",
    "rubies",
    "soul",
    "ancient",
    "transcend",
    "ascend",
    "zone",
    "level",
    "hero",
    "gild",
    "relic",
    "mercenary",
    "quest",
)


class SaveFormatError(ValueError):
    """Raised when a save string cannot be decoded."""


class DataPathError(ValueError):
    """Raised when a data path cannot be parsed or applied."""


@dataclass(frozen=True)
class SaveMetadata:
    magic_prefix: str | None
    magic_matches: bool
    used_unknown_hex_prefix: bool
    body_characters: int
    base64_padding_added: int
    compressed_bytes: int
    compression: str
    json_bytes: int
    top_level_type: str


def clean_save_text(text: str) -> str:
    """Normalize a save copied from a file, browser storage, or quoted string."""
    text = unquote(text).strip()
    if not text:
        raise SaveFormatError("The save text is empty.")

    for _ in range(3):
        stripped = text.strip()
        if len(stripped) < 2 or stripped[0] != stripped[-1] or stripped[0] not in "\"'":
            text = stripped
            break

        if stripped[0] == '"':
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                parsed = stripped[1:-1]
            if isinstance(parsed, str):
                text = parsed
                continue

        text = stripped[1:-1]

    return re.sub(r"\s+", "", text)


def split_magic_prefix(save_text: str, *, strict_magic: bool = False) -> tuple[str | None, bool, bool, str]:
    """Return prefix, prefix-is-known, prefix-is-unknown-hex, base64 body."""
    if save_text.startswith(MAGIC):
        return MAGIC, True, False, save_text[len(MAGIC) :]

    if HEX_PREFIX_RE.match(save_text):
        if strict_magic:
            raise SaveFormatError(
                f"Save has a 32-character prefix, but it is not the expected Clicker Heroes prefix {MAGIC}."
            )
        return save_text[:32], False, True, save_text[32:]

    if strict_magic:
        raise SaveFormatError(f"Save does not start with the expected Clicker Heroes prefix {MAGIC}.")

    return None, False, False, save_text


def normalize_base64_body(body: str) -> tuple[str, int]:
    if not body:
        raise SaveFormatError("The save has no Base64 body after the prefix.")

    if not BASE64_RE.match(body):
        bad_chars = sorted(set(re.findall(r"[^A-Za-z0-9+/=_-]", body)))
        raise SaveFormatError(f"Save body contains non-Base64 characters: {''.join(bad_chars)!r}")

    body = body.translate(str.maketrans("-_", "+/"))

    if len(body) % 4 == 1:
        raise SaveFormatError(
            "Base64 length is impossible. The save is probably missing one or more characters."
        )

    padding = (-len(body)) % 4
    return body + ("=" * padding), padding


def decompress_save_payload(compressed: bytes) -> tuple[bytes, str]:
    errors: list[str] = []
    for name, wbits in DECODE_WBITS:
        try:
            return zlib.decompress(compressed, wbits), name
        except zlib.error as exc:
            errors.append(f"{name}: {exc}")

    details = "\n".join(f"- {line}" for line in errors)
    raise SaveFormatError(
        "Could not decompress the save payload. It may not be a clean in-game export, "
        f"or it may have been copied incompletely.\n{details}"
    )


def decode_save_text(save_text: str, *, strict_magic: bool = False) -> tuple[Any, SaveMetadata]:
    cleaned = clean_save_text(save_text)
    prefix, magic_matches, unknown_hex_prefix, body = split_magic_prefix(cleaned, strict_magic=strict_magic)
    body_characters = len(body)
    padded_body, padding_added = normalize_base64_body(body)

    try:
        compressed = base64.b64decode(padded_body, validate=True)
    except binascii.Error as exc:
        raise SaveFormatError(f"Base64 decode failed: {exc}") from exc

    decoded, compression_name = decompress_save_payload(compressed)

    try:
        json_text = decoded.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SaveFormatError(f"Payload decompressed, but it is not valid UTF-8: {exc}") from exc

    try:
        data = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise SaveFormatError(f"Payload decompressed, but it is not valid JSON: {exc}") from exc

    metadata = SaveMetadata(
        magic_prefix=prefix,
        magic_matches=magic_matches,
        used_unknown_hex_prefix=unknown_hex_prefix,
        body_characters=body_characters,
        base64_padding_added=padding_added,
        compressed_bytes=len(compressed),
        compression=compression_name,
        json_bytes=len(decoded),
        top_level_type=type(data).__name__,
    )
    return data, metadata


def compress_json_text(json_text: str, *, mode: str = "raw", level: int = 9) -> bytes:
    if mode not in ENCODE_WBITS:
        choices = ", ".join(sorted(ENCODE_WBITS))
        raise ValueError(f"Unknown compression mode {mode!r}. Expected one of: {choices}.")

    compressor = zlib.compressobj(
        level=level,
        method=zlib.DEFLATED,
        wbits=ENCODE_WBITS[mode],
    )
    return compressor.compress(json_text.encode("utf-8")) + compressor.flush()


def encode_save_data(
    data: Any,
    *,
    magic: str | None = MAGIC,
    compression: str = "raw",
    level: int = 9,
    ensure_ascii: bool = False,
) -> str:
    json_text = json.dumps(data, separators=(",", ":"), ensure_ascii=ensure_ascii)
    compressed = compress_json_text(json_text, mode=compression, level=level)
    encoded_body = base64.b64encode(compressed).decode("ascii")
    return f"{magic or ''}{encoded_body}"


def load_json_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SaveFormatError(f"Input file does not exist: {path}") from exc
    except json.JSONDecodeError as exc:
        raise SaveFormatError(f"{path} is not valid JSON: {exc}") from exc


def decode_save_file(path: Path, *, strict_magic: bool = False) -> tuple[Any, SaveMetadata]:
    try:
        save_text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise SaveFormatError(f"Input file does not exist: {path}") from exc
    return decode_save_text(save_text, strict_magic=strict_magic)


def load_data_auto(
    path: Path,
    *,
    input_format: str = "auto",
    strict_magic: bool = False,
) -> tuple[Any, SaveMetadata | None]:
    if input_format == "json" or (input_format == "auto" and path.suffix.lower() == ".json"):
        return load_json_file(path), None

    if input_format == "save":
        return decode_save_file(path, strict_magic=strict_magic)

    try:
        return decode_save_file(path, strict_magic=strict_magic)
    except SaveFormatError as decode_error:
        text = path.read_text(encoding="utf-8")
        stripped = text.lstrip()
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                return json.loads(text), None
            except json.JSONDecodeError:
                pass
        raise decode_error


def write_json_file(data: Any, path: Path, *, pretty: bool = True) -> None:
    if pretty:
        text = json.dumps(data, indent=2, ensure_ascii=False)
    else:
        text = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8")


def output_format_from_path(path: Path, output_format: str) -> str:
    if output_format != "auto":
        return output_format
    return "json" if path.suffix.lower() == ".json" else "save"


def summarize_value(value: Any, *, max_length: int = 90) -> str:
    if isinstance(value, dict):
        return f"object ({len(value)} keys)"
    if isinstance(value, list):
        return f"array ({len(value)} items)"

    text = repr(value)
    if len(text) > max_length:
        return text[: max_length - 3] + "..."
    return text


def iter_interesting_paths(data: Any, *, terms: Iterable[str] = INTERESTING_KEY_TERMS) -> Iterable[tuple[str, Any]]:
    lowered_terms = tuple(term.lower() for term in terms)

    def walk(value: Any, path: str) -> Iterable[tuple[str, Any]]:
        if isinstance(value, dict):
            for key, child in value.items():
                key_text = str(key)
                child_path = f"{path}.{key_text}" if path else key_text
                if any(term in key_text.lower() for term in lowered_terms):
                    yield child_path, child
                yield from walk(child, child_path)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                yield from walk(child, f"{path}[{index}]")

    yield from walk(data, "")


def format_metadata(metadata: SaveMetadata | None) -> list[str]:
    if metadata is None:
        return ["Input: JSON"]

    lines = [
        "Input: encoded save",
        f"Magic prefix: {'known Clicker Heroes prefix' if metadata.magic_matches else metadata.magic_prefix or 'none'}",
        f"Compression: {metadata.compression}",
        f"Base64 body characters: {metadata.body_characters}",
        f"Compressed bytes: {metadata.compressed_bytes}",
        f"JSON bytes: {metadata.json_bytes}",
        f"Top-level type: {metadata.top_level_type}",
    ]
    if metadata.base64_padding_added:
        lines.append(f"Base64 padding added while reading: {metadata.base64_padding_added}")
    if metadata.used_unknown_hex_prefix:
        lines.append("Warning: save had a 32-character hex prefix, but it was not the expected magic prefix.")
    return lines


def format_data_summary(data: Any, *, max_matches: int = 60) -> list[str]:
    lines: list[str] = []
    if isinstance(data, dict):
        lines.append(f"Top-level keys ({len(data)}): {', '.join(map(str, data.keys()))}")
    elif isinstance(data, list):
        lines.append(f"Top-level array items: {len(data)}")
    else:
        lines.append(f"Top-level value: {summarize_value(data)}")

    matches = list(iter_interesting_paths(data))
    if not matches:
        lines.append("No common resource/progression field names found.")
        return lines

    shown = matches[:max_matches]
    lines.append(f"Interesting fields ({len(matches)} found, showing {len(shown)}):")
    for path, value in shown:
        lines.append(f"- {path} = {summarize_value(value)}")
    if len(matches) > max_matches:
        lines.append(f"- ... {len(matches) - max_matches} more. Increase --max-matches to show them.")
    return lines


def parse_data_path(path: str) -> list[str | int]:
    if not path:
        raise DataPathError("Path cannot be empty.")

    tokens: list[str | int] = []
    current: list[str] = []
    index = 0

    def flush_current() -> None:
        if current:
            tokens.append("".join(current))
            current.clear()

    while index < len(path):
        char = path[index]
        if char == ".":
            flush_current()
            index += 1
            if index == len(path):
                raise DataPathError(f"Path cannot end with '.': {path}")
            continue

        if char == "[":
            flush_current()
            end = path.find("]", index + 1)
            if end == -1:
                raise DataPathError(f"Path has an unclosed '[': {path}")
            raw_token = path[index + 1 : end].strip()
            if not raw_token:
                raise DataPathError(f"Path has an empty bracket token: {path}")

            if raw_token[0:1] in "\"'":
                quote = raw_token[0]
                if len(raw_token) < 2 or raw_token[-1] != quote:
                    raise DataPathError(f"Quoted bracket token is not closed: {raw_token}")
                if quote == '"':
                    try:
                        tokens.append(json.loads(raw_token))
                    except json.JSONDecodeError as exc:
                        raise DataPathError(f"Invalid quoted bracket token {raw_token!r}: {exc}") from exc
                else:
                    tokens.append(raw_token[1:-1])
            else:
                try:
                    tokens.append(int(raw_token))
                except ValueError:
                    tokens.append(raw_token)
            index = end + 1
            continue

        current.append(char)
        index += 1

    flush_current()

    if not tokens or any(token == "" for token in tokens):
        raise DataPathError(f"Invalid path: {path}")

    return tokens


def parse_assignment(assignment: str) -> tuple[list[str | int], Any]:
    if "=" not in assignment:
        raise DataPathError(f"Assignment must look like path=value: {assignment}")
    raw_path, raw_value = assignment.split("=", 1)
    raw_path = raw_path.strip()
    raw_value = raw_value.strip()
    if not raw_path:
        raise DataPathError(f"Assignment has an empty path: {assignment}")

    try:
        value = json.loads(raw_value)
    except json.JSONDecodeError:
        if len(raw_value) >= 2 and raw_value[0] == raw_value[-1] and raw_value[0] in "\"'":
            value = raw_value[1:-1]
        else:
            value = raw_value

    return parse_data_path(raw_path), value


def set_data_path(data: Any, tokens: Sequence[str | int], value: Any, *, create_missing: bool = False) -> None:
    target = data
    for position, token in enumerate(tokens[:-1]):
        next_token = tokens[position + 1]
        if isinstance(token, int):
            if not isinstance(target, list):
                raise DataPathError(f"Cannot index non-array value at {tokens[:position]}.")
            try:
                target = target[token]
            except IndexError as exc:
                raise DataPathError(f"Array index out of range at {token}.") from exc
            continue

        if not isinstance(target, dict):
            raise DataPathError(f"Cannot access key {token!r} inside non-object value.")

        if token not in target:
            if not create_missing:
                raise DataPathError(f"Missing key {token!r}. Use --create-missing to create object paths.")
            target[token] = [] if isinstance(next_token, int) else {}
        target = target[token]

    final = tokens[-1]
    if isinstance(final, int):
        if not isinstance(target, list):
            raise DataPathError(f"Cannot index non-array value at final token {final}.")
        if final < 0 or final >= len(target):
            raise DataPathError(f"Final array index out of range: {final}.")
        target[final] = value
        return

    if not isinstance(target, dict):
        raise DataPathError(f"Cannot set key {final!r} inside non-object value.")
    target[final] = value


def sync_gold_stats(data: Any) -> list[str]:
    if not isinstance(data, dict) or "gold" not in data:
        return []

    try:
        gold_value = float(data["gold"])
    except (TypeError, ValueError):
        return []

    changed: list[str] = []
    for key in ("highestGold", "totalGoldThisGame", "totalGold"):
        current = data.get(key)
        try:
            current_value = float(current)
        except (TypeError, ValueError):
            current_value = float("-inf")
        if current_value < gold_value:
            data[key] = data["gold"]
            changed.append(key)
    return changed


def add_common_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--strict-magic",
        action="store_true",
        help="Reject saves that do not start with the known Clicker Heroes prefix.",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clicker_heroes_codec.py",
        description="Decode, inspect, edit, and re-encode Clicker Heroes save strings.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    decode = subparsers.add_parser("decode", help="Decode an encoded save file to JSON.")
    decode.add_argument("input", type=Path, help="Input save text file, usually save.txt.")
    decode.add_argument("output", type=Path, nargs="?", default=Path("decoded_save.json"), help="Output JSON path.")
    decode.add_argument("--compact", action="store_true", help="Write compact JSON instead of pretty JSON.")
    decode.add_argument("--inspect", action="store_true", help="Print a summary of useful-looking fields.")
    add_common_options(decode)

    encode = subparsers.add_parser("encode", help="Encode a decoded JSON file back to a save string.")
    encode.add_argument("input", type=Path, help="Input JSON path.")
    encode.add_argument("output", type=Path, nargs="?", default=Path("new_save.txt"), help="Output save text path.")
    encode.add_argument(
        "--compression",
        choices=sorted(ENCODE_WBITS),
        default="raw",
        help="Compression wrapper. The game export format normally uses raw.",
    )
    encode.add_argument("--level", type=int, choices=range(0, 10), default=9, help="zlib compression level.")
    encode.add_argument("--no-magic", action="store_true", help="Write only the Base64 body without the prefix.")

    inspect = subparsers.add_parser("inspect", help="Show save metadata and likely editable fields.")
    inspect.add_argument("input", type=Path, help="Input save or JSON path.")
    inspect.add_argument(
        "--format",
        choices=("auto", "save", "json"),
        default="auto",
        dest="input_format",
        help="Input type. Auto treats .json as JSON and other files as saves.",
    )
    inspect.add_argument("--max-matches", type=int, default=80, help="Maximum interesting fields to print.")
    add_common_options(inspect)

    set_parser = subparsers.add_parser("set", help="Set JSON paths and write JSON or an encoded save.")
    set_parser.add_argument("input", type=Path, help="Input save or JSON path.")
    set_parser.add_argument("output", type=Path, help="Output .json or save text path.")
    set_parser.add_argument("assignments", nargs="+", help="Assignments like gold=1e30 or heroes[0].level=100.")
    set_parser.add_argument(
        "--input-format",
        choices=("auto", "save", "json"),
        default="auto",
        help="Input type. Auto treats .json as JSON and other files as saves.",
    )
    set_parser.add_argument(
        "--output-format",
        choices=("auto", "save", "json"),
        default="auto",
        help="Output type. Auto writes JSON for .json paths and encoded saves otherwise.",
    )
    set_parser.add_argument("--create-missing", action="store_true", help="Create missing object paths.")
    set_parser.add_argument(
        "--sync-gold-stats",
        action="store_true",
        help="When gold is present, keep highestGold, totalGoldThisGame, and totalGold at least as high.",
    )
    set_parser.add_argument("--compact-json", action="store_true", help="Write compact JSON when output is JSON.")
    set_parser.add_argument(
        "--compression",
        choices=sorted(ENCODE_WBITS),
        default="raw",
        help="Compression wrapper when output is an encoded save.",
    )
    set_parser.add_argument("--level", type=int, choices=range(0, 10), default=9, help="zlib compression level.")
    add_common_options(set_parser)

    return parser


def command_decode(args: argparse.Namespace) -> int:
    data, metadata = decode_save_file(args.input, strict_magic=args.strict_magic)
    write_json_file(data, args.output, pretty=not args.compact)

    print(f"Decoded {args.input} -> {args.output}")
    for line in format_metadata(metadata):
        print(line)
    if args.inspect:
        print()
        for line in format_data_summary(data):
            print(line)
    return 0


def command_encode(args: argparse.Namespace) -> int:
    data = load_json_file(args.input)
    save_text = encode_save_data(
        data,
        magic=None if args.no_magic else MAGIC,
        compression=args.compression,
        level=args.level,
    )
    args.output.write_text(save_text, encoding="utf-8")
    print(f"Encoded {args.input} -> {args.output}")
    print(f"Characters: {len(save_text)}")
    print(f"Compression: {args.compression}")
    print(f"Magic prefix: {'omitted' if args.no_magic else 'included'}")
    return 0


def command_inspect(args: argparse.Namespace) -> int:
    data, metadata = load_data_auto(args.input, input_format=args.input_format, strict_magic=args.strict_magic)
    for line in format_metadata(metadata):
        print(line)
    print()
    for line in format_data_summary(data, max_matches=args.max_matches):
        print(line)
    return 0


def command_set(args: argparse.Namespace) -> int:
    data, _metadata = load_data_auto(args.input, input_format=args.input_format, strict_magic=args.strict_magic)

    for assignment in args.assignments:
        tokens, value = parse_assignment(assignment)
        set_data_path(data, tokens, value, create_missing=args.create_missing)
        print(f"Set {assignment.split('=', 1)[0]} = {summarize_value(value)}")

    if args.sync_gold_stats:
        changed = sync_gold_stats(data)
        if changed:
            print(f"Synced gold stats: {', '.join(changed)}")

    output_format = output_format_from_path(args.output, args.output_format)
    if output_format == "json":
        write_json_file(data, args.output, pretty=not args.compact_json)
        print(f"Wrote JSON -> {args.output}")
    else:
        save_text = encode_save_data(data, compression=args.compression, level=args.level)
        args.output.write_text(save_text, encoding="utf-8")
        print(f"Wrote encoded save -> {args.output}")
        print(f"Characters: {len(save_text)}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "decode":
            return command_decode(args)
        if args.command == "encode":
            return command_encode(args)
        if args.command == "inspect":
            return command_inspect(args)
        if args.command == "set":
            return command_set(args)
    except (SaveFormatError, DataPathError, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
