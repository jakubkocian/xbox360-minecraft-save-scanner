# Third-Party Notices

This project reuses third-party work. This file records what was reused, from
where, and under what terms.

---

## LegacyEditor

| | |
| --- | --- |
| Project | LegacyEditor |
| Repository | https://github.com/zugebot/LegacyEditor |
| Author | Jerrin Shirks (zugebot) |
| Copyright | Copyright (C) 2023-2024 Jerrin Shirks |
| License | GNU General Public License v3.0 or later |
| License text | https://github.com/zugebot/LegacyEditor/blob/v1.4.5/LICENSE.md |

### Exact upstream pin

| | |
| --- | --- |
| Tag | `v1.4.5` |
| Commit | `9836221ccd3c8698cc16a5d1fc4e0bfd4b8b3364` |
| Submodule `include/lce` | `a6b147ad0504284e3cb82a909fb8f58d9e45a9a0` |
| Local checkout path | `vendor/LegacyEditor` (created by `setup.ps1`, **not committed**) |

`setup.ps1` clones only from the official repository above, checks out that tag,
and refuses to continue unless `HEAD` is exactly that commit.

---

## What this project reuses

### 1. Ported source (structural parsers, reimplemented in Python)

The modules below are direct ports of upstream C++ into Python. They implement
the same parsing logic, field order and edge-case handling as upstream, so that
this scanner's reading of a save matches LegacyEditor's. Because these are
derivative works, this project is licensed GPL-3.0-or-later — see `LICENSE`.

| Upstream source | Local module | What was ported |
| --- | --- | --- |
| `common/binfile/BINSupport.cpp` / `.hpp` | `src/lcefx/stfs.py` | Xbox 360 STFS `.bin` container parsing: header, metadata (display name), file listing, block extraction. Read path only. |
| `code/SaveFile/fileListing.cpp` | `src/lcefx/listing.py` | The inner save "file listing" archive format: 12-byte header, entry table, the v≤1 vs v≥2 entry-size and count semantics, endian detection. Read path only. |
| `code/LCEFile/LCEFile.cpp` (`LCEFile::initialize()`) | `src/lcefx/players.py` | The `FILETYPE` classification rules that decide which internal filenames are player records, including the ordering of the checks and the catch-all rule. |
| `common/data/DataReader.hpp` / `.cpp` | `src/lcefx/reader.py` | The subset of the big/little-endian cursor reader the scanner needs, including upstream's `readWAsString` semantics. |
| `code/ConsoleParser/consoles/Xbox360BIN.cpp` | `src/lcefx/savefile.py` | The Xbox 360 `.bin` open pipeline: locate `savegame.dat`, read the `u32` compressed size and `u64` inflated size, hand the payload to LZX decompression. |

Additionally, `docs/players.md` from the same upstream checkout is the source of
the player-record naming conventions used by `src/lcefx/players.py`
(`P_` = main player, `N_` = other player, empty name component = likely guest,
Wii U `players/<32 hex>.dat`). The example filenames appearing in
`src/tests/test_scanner.py` for `P_`/`N_` platforms are synthetic and follow
the naming conventions in that public upstream document.

`src/lcefx/nbt.py` is not a port; it is a minimal independent big-endian NBT
reader used only to read `LevelName` from `level.dat`.

### 2. Loaded binary (not reimplemented, not redistributed)

Xbox 360 saves are compressed with LZX / `XMemDecompress`. This project does
**not** reimplement that algorithm. `src/lcefx/xmem.py` loads, via `ctypes`, the
prebuilt `xcompress` shared library that ships inside the upstream checkout —
the same binary LegacyEditor itself links against (see
`include/xcompress/CMakeLists.txt` upstream):

```
vendor/LegacyEditor/include/xcompress/bin/MSVC/xcompress.dll   (Windows x64)
```

**`xcompress.dll` is not committed to this repository and is not redistributed
by it.** It is obtained solely by cloning the pinned upstream repository with
`setup.ps1`, lives under the git-ignored `vendor/` directory, and is loaded from
there at runtime, after verifying SHA-256
`82056761ccfd790c68dd534c04c7a07d16f96c23688f281246c6541f7f76d8a1`. Every scan records the resolved library path in
`output/upstream-provenance.txt`.

The exported symbol used is:

```c
int xdecompress(uint8_t *dst, uint32_t *dst_len, uint8_t *src, uint32_t src_len);
```

---

## Obtaining the upstream source

Under the GPL you are entitled to the corresponding source of the upstream work.
It is available from the official repository:

```
git clone --recursive --branch v1.4.5 https://github.com/zugebot/LegacyEditor
```

This project does not mirror, repackage or redistribute LegacyEditor; it fetches
it from that URL only.
