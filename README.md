# Clicker Heroes Save Decoder / Encoder

Small dependency-free Python tools for decoding, inspecting, editing, and re-encoding Clicker Heroes save strings.

## How the Save Format Works

The common Clicker Heroes export format is a text string made from:

```text
32-character magic prefix + Base64(raw-deflate(UTF-8 JSON))
```

These scripts strip copy/paste whitespace, accept quoted save strings, add missing Base64 padding when safe, and try raw deflate first. The decoder can also read zlib/gzip-wrapped payloads for compatibility, but the encoder defaults to the raw deflate format the game export normally uses.

Always keep a backup of your original save before importing edited data.

## Quick Start

Put your exported save in `save.txt`, then decode it:

```powershell
python main.py
```

That writes `decoded_save.json` and prints a short summary of useful-looking fields.

After editing the JSON, encode it back to a game save:

```powershell
python encoder.py
```

That writes `new_save.txt`.

You can also call the main CLI directly:

```powershell
python clicker_heroes_codec.py decode save.txt decoded_save.json --inspect
python clicker_heroes_codec.py encode decoded_save.json new_save.txt
python clicker_heroes_codec.py inspect decoded_save.json
```

## Editing Without Manually Opening JSON

Use the `set` command for quick edits:

```powershell
python clicker_heroes_codec.py set decoded_save.json edited_save.txt gold=1e30 rubies=9999 --sync-gold-stats
```

The output format is chosen from the output extension:

- `.json` writes decoded JSON.
- Anything else writes an encoded save string.

Values are parsed as JSON when possible. Examples:

```powershell
python clicker_heroes_codec.py set decoded_save.json edited.json heroSouls=1000000 ancientSouls=100
python clicker_heroes_codec.py set save.txt edited.json gold=1e50 --input-format save --output-format json
python clicker_heroes_codec.py set decoded_save.json new_save.txt heroes[0].level=1000
```

Use bracket paths for arrays or keys that are awkward with dots:

```powershell
python clicker_heroes_codec.py set decoded_save.json edited.json heroes[0].level=100
python clicker_heroes_codec.py set decoded_save.json edited.json 'some.key["nested.name"]=value'
```

## Data You Can Find and Modify

The decoded file is normal JSON. Exact field names can vary by game version and save state, so run:

```powershell
python clicker_heroes_codec.py inspect decoded_save.json
```

Commonly interesting data includes:

- Currency and stats: `gold`, `highestGold`, `totalGold`, `totalGoldThisGame`.
- Premium currency: `rubies`.
- Progression resources: `heroSouls`, `ancientSouls`, primal/transcension/ascension-related fields.
- Progression state: zone, highest zone, hero levels, gilds, relics, mercenaries, quests, ancients.

When changing `gold`, `--sync-gold-stats` keeps `highestGold`, `totalGoldThisGame`, and `totalGold` at least as high as the current gold value. That helps avoid inconsistent stats.

## Command Reference

Decode:

```powershell
python clicker_heroes_codec.py decode <save.txt> [decoded_save.json] [--inspect] [--compact]
```

Encode:

```powershell
python clicker_heroes_codec.py encode <decoded_save.json> [new_save.txt]
```

Inspect:

```powershell
python clicker_heroes_codec.py inspect <save-or-json> [--format auto|save|json]
```

Set values:

```powershell
python clicker_heroes_codec.py set <input> <output> path=value [path=value ...]
```

The scripts require only Python 3.10+ and the standard library.
