# xbox360-minecraft-save-forensics

A read-only forensic scanner for **Minecraft: Xbox 360 Edition** `.bin` world
saves. It opens a corpus of saves, parses the container down to the internal
file table, and ranks each world by the number of **distinct persisted player
records** it contains.

The intended use is answering questions such as *"which of these worlds shows
evidence of the most people having played in it?"* against a set of saves you
are authorised to examine.

---

## Safety model: strictly read-only

This tool never modifies the saves it examines.

- Source `.bin` files are opened with `open(path, "rb")` and closed. There is no
  write, rename, move, delete or re-sign path anywhere in the code.
- No STFS re-signing, no repacking, no output ever written back into the input
  tree. `src/scan_worlds.py` refuses to run if the requested output directory
  resolves to somewhere inside the input directory.
- Terrain and chunk data are never decoded. Parsing stops at the internal file
  listing; only `level.dat` (small metadata, for the world name) is read out of
  the decompressed archive.
- The LZX/XMemDecompress step is not reimplemented — it binds to the prebuilt
  `xcompress` library that ships inside the pinned upstream checkout.

The only thing written anywhere is the report set, into the output directory
(default `./output`).

---

## Supported input

- **Minecraft: Xbox 360 Edition** world saves, i.e. STFS-packaged `.bin`
  containers holding a compressed `savegame.dat`.
- Container filenames of the form `<16-hex profile id>__Save<timestamp>.bin`
  are recognised, and the leading profile ID is used to tell the save owner's
  player record apart from everyone else's. Files without that prefix still
  parse; their records simply stay role-unclassified.
- Player-record naming from other Legacy Console Edition platforms
  (`P_*` / `N_*` on PS3/PS4/Vita/Switch, `players/<32-hex uuid>.dat` on Wii U)
  is understood by the classifier, but only Xbox 360 `.bin` containers are a
  supported *input format*.

---

## How the scanner works

For each `.bin` file found under the input directory:

1. **STFS container parse** (`src/lcefx/stfs.py`) — read the package header,
   metadata (including the display name shown on the console) and the file
   listing; locate the `savegame.dat` entry and extract its blocks.
2. **Savegame header** (`src/lcefx/savefile.py`) — read the big-endian
   `u32` compressed size and `u64` inflated size that prefix the LZX payload.
3. **Decompress** (`src/lcefx/xmem.py`) — call `xdecompress` in the vendored
   `xcompress` library via `ctypes`.
4. **Inner file listing** (`src/lcefx/listing.py`) — walk the decompressed
   archive's file table: name, size, offset, plus the save version fields.
5. **Classify each internal file** (`src/lcefx/players.py`) — a port of
   upstream's `LCEFile::initialize()` decides which entries are
   `FILETYPE::PLAYER`. Player records are deduplicated on the exact internal
   filename, decimal XUIDs are rendered to their canonical hex form, and each
   record is labelled *main* / *other* / *unclassified* (Xbox 360: by matching
   the record's XUID against the container's profile ID; `P_`/`N_` platforms:
   by the filename prefix).
6. **Score and report** (`src/lcefx/scan.py`, `src/lcefx/report.py`) — assign a
   confidence level, sort by player count descending, and emit the reports.

A failure on one save is recorded on that save's row and does not stop the
batch.

Source files and compressed/decompressed payloads are capped at 512 MiB each.
The native decompressor is loaded only after verifying the pinned DLL SHA-256.
These checks are not a sandbox: scan only trusted saves, preferably on an
isolated machine if the source is unknown. Malformed files may still cause
native-library crashes or substantial memory use.

---

## Requirements

- **Windows x64** (the scanner loads the upstream `xcompress.dll` build).
- **Python 3.9 or newer** on `PATH` (as `python` or `py`). No third-party Python
  packages are required — standard library only.
- **Git**, to fetch the pinned upstream checkout.
- Roughly 1 GB of disk for `vendor/LegacyEditor` with submodules.

---

## Setup

From the repository root:

```powershell
.\setup.ps1
```

This clones `zugebot/LegacyEditor` into `vendor/LegacyEditor`, checks out tag
`v1.4.5`, verifies the exact commit, initialises submodules recursively, and
confirms the x64 `xcompress.dll` is present and verifies its SHA-256. It only ever clones from the
official GitHub repository, and it fails loudly rather than continuing on any
mismatch.

`vendor/` is **not** committed to this repository — it is recreated by
`setup.ps1`.

To re-verify an existing checkout without touching it, run `.\setup.ps1` again;
to force a clean re-clone, use `.\setup.ps1 -Force`.

Then place the saves you want to examine under `input-worlds\` (or point
`-InputDir` elsewhere). That directory is git-ignored.

---

## Usage

All entry points go through `run.ps1` in the repository root.

```powershell
# Scan the default corpus (.\input-worlds) and write reports to .\output
.\run.ps1

# Run the automated test suite (no saves needed)
.\run.ps1 -Test

# Run the single-save smoke test against the first save found in .\input-worlds
.\run.ps1 -Smoke

# Smoke-test one specific save
.\run.ps1 -Smoke -SavePath 'D:\saves\E00000AA00000001__Save20200101000000.bin'

# Scan a different corpus and write the reports somewhere else
.\run.ps1 -InputDir 'D:\saves' -OutputDir 'D:\report'

# Suppress the per-file progress lines
.\run.ps1 -Quiet
```

Exit codes: `0` success, `1` at least one save failed to parse, `2` a setup or
argument problem (no Python, missing vendor checkout, missing input directory).

The Python entry points can also be called directly if you prefer:

```powershell
python src\scan_worlds.py --input .\input-worlds --output .\output
python src\smoke_test.py <path-to-save.bin>
python src\tests\test_scanner.py
```

---

## Tests

```powershell
.\run.ps1 -Test
```

or

```powershell
python src\tests\test_scanner.py
```

The suite covers file-type classification against upstream's rules, XUID
conversion, profile-ID extraction, main/other role assignment, guest detection,
distinct-record counting, the confidence scale, and result sorting.

It is entirely offline and uses **synthetic** filenames and XUIDs — no world
save, no real profile, and no generated report is required or referenced. The
smoke test (`-Smoke`) is the only entry point that needs an actual save, and it
is deliberately not part of the test suite.

---

## Results

A scan writes four files into the output directory (default `.\output`):

### `results.csv`

One row per save, sorted by `player_count` descending, then confidence, then
filename. UTF-8 with BOM, so Excel opens it cleanly. Text that could be interpreted
as a spreadsheet formula is prefixed with an apostrophe; use JSON for exact
original values. Columns:

| Column | Meaning |
| --- | --- |
| `source_file` | Save filename |
| `profile_id` | 16-hex Xbox 360 profile ID from the container filename |
| `embedded_world_name` | Display name stored in the STFS metadata |
| `save_version` | Latest save-format version in the inner listing |
| `player_count` | **Distinct persisted player records** (see limitation below) |
| `main_player_count` | Records attributed to the save owner |
| `other_player_count` | Records attributed to someone other than the owner |
| `likely_guest_count` | `P_`/`N_` records with an empty name component |
| `player_records` | `;`-separated internal filenames of those records |
| `extracted_player_names_or_ids` | `;`-separated identities (hex XUID, gamertag or UUID) |
| `confidence` | `VERY_HIGH` / `HIGH` / `MEDIUM` / `LOW` / `UNKNOWN` |
| `status` | `OK`, `OK_NO_PLAYER_RECORDS` or `PARSE_FAILED` |
| `error` | Exception text when parsing failed |

Confidence scale:

- `VERY_HIGH` — ≥4 distinct records, including a main player and ≥3 others
- `HIGH` — ≥4 distinct records, but the role split is partially uncertain
- `MEDIUM` — 2 or 3 distinct records
- `LOW` — exactly 1 record
- `UNKNOWN` — parsing failed, or no player records could be interpreted

### `results.json`

The same rows plus everything that does not fit a spreadsheet: generation
timestamp, parser version, the upstream tag/commit the scan depended on, the
explicit definition of `player_count`, the confidence scale, and per-save extras
— full source path, per-record detail (identity, role, the *basis* for that
role, naming scheme, XUID hex), the complete internal file list, listing endian,
duplicate-record count, distinct-identity count, and free-text notes explaining
anything unusual about that save.

Use `results.csv` for review; use `results.json` when you need to justify a
number.

### `internal-files.txt`

Every internal filename of every scanned save, with player records marked — so a
count can be audited by hand rather than taken on trust.

### `upstream-provenance.txt`

Exactly which upstream tag, commit, submodule commit and binary the scan used.

---

## Limitation: player records do not prove simultaneous play

**`player_count` is a proxy, not a headcount, and it says nothing about how many
people were online at once.**

Minecraft: Xbox 360 Edition saves contain no "maximum simultaneous players"
field. No such value is recorded in the save container, the internal file
listing, or `level.dat`. What the scanner counts is the number of distinct
persisted player records (`players/*.dat`) present in the save.

That means:

- It is **not a guaranteed lower or upper bound** on the number of people.
  Someone who joined but whose state was never persisted leaves no record,
  while a single person may leave multiple records.
- Records accumulate **over the world's lifetime**. Four records are consistent
  with four people playing together, and equally consistent with four people
  playing alone on four different days.
- One person can leave **several records** (different sessions or gamertags), so
  the record count can exceed the number of people. `results.json` reports a
  separate `distinct_identity_count` alongside it — never instead of it.
- Guest detection is only available for `P_`/`N_` platforms. Xbox 360 filenames
  carry no name component, so the scanner reports "not a guest" rather than
  guessing.

Treat the ranking as *evidence worth looking at*, not as a conclusion.

---

## Privacy warning

**The inputs and outputs of this tool are personal data. Do not commit them and
do not share them casually.**

- World saves (`input-worlds/`) contain Xbox 360 profile IDs, XUIDs, gamertags,
  world names, timestamps and the world contents themselves.
- Generated reports (`output/`) concentrate exactly that identifying material —
  `results.csv` and `results.json` list XUIDs and extracted identities, and
  `internal-files.txt` lists every internal filename including every player
  record.
- A XUID identifies a real Xbox Live account. Publishing one, or a gamertag
  attached to one, exposes a real person.

`.gitignore` excludes `input-worlds/`, `output/`, `vendor/`, `*.bin`, `*.csv`
and the report filenames by default. Before pushing anything, check
`git status` and `git add --dry-run .`, and re-read any file you are about to
publish. Nothing in the committed source tree is derived from a real save: the
tests use synthetic XUIDs, and the `P_`/`N_` example filenames are synthetic, based on the naming
conventions documented in upstream's public `docs/players.md`.

---

## Upstream attribution

This project is built on **[LegacyEditor](https://github.com/zugebot/LegacyEditor)**
by Jerrin Shirks (zugebot), licensed GNU GPL v3.0 or later. The STFS container
parser, inner file-listing parser and player file-type classification are direct
ports of upstream source, and the Xbox 360 LZX decompression is upstream's own
prebuilt binary, loaded — not reimplemented, and not redistributed here.

Current upstream pin:

| | |
| --- | --- |
| Repository | https://github.com/zugebot/LegacyEditor |
| Tag | `v1.4.5` |
| Commit | `9836221ccd3c8698cc16a5d1fc4e0bfd4b8b3364` |
| Submodule `include/lce` | `a6b147ad0504284e3cb82a909fb8f58d9e45a9a0` |

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the module-by-module
mapping.

---

## License

GNU General Public License v3.0 or later — see [LICENSE](LICENSE). This project
ports parts of LegacyEditor and is therefore a derivative work carrying the same
license.
