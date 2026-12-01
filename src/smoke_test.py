"""Smoke test: open exactly ONE .bin save read-only and dump its internal files.

Usage:
    python src/smoke_test.py [path-to-save.bin]

Proves the whole read path works end to end: STFS container -> savegame.dat ->
LZX decompress via vendored xcompress -> inner file listing, and shows that
player-related records are detectable. Writes nothing.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lcefx import PARSER_VERSION, UPSTREAM_COMMIT, UPSTREAM_TAG
from lcefx import savefile, xmem
from lcefx.players import classify_filetype, describe_player_file, is_player_file
from lcefx.scan import parse_profile_id

ROOT = Path(__file__).resolve().parents[1]
INPUT_DIR = ROOT / "input-worlds"


def main() -> int:
    if len(sys.argv) > 1:
        target = Path(sys.argv[1])
    else:
        candidates = sorted(INPUT_DIR.rglob("*.bin"))
        if not candidates:
            print(f"no .bin files found under {INPUT_DIR}")
            return 1
        target = candidates[0]

    print("=" * 78)
    print("SMOKE TEST - single save, read-only")
    print("=" * 78)
    print(f"parser        : {PARSER_VERSION}")
    print(f"upstream      : LegacyEditor {UPSTREAM_TAG} @ {UPSTREAM_COMMIT}")
    print(f"lzx library   : {xmem.library_path()}")
    print(f"target        : {target}")
    print(f"size on disk  : {target.stat().st_size:,} bytes")
    print()

    save = savefile.open_save(target)

    print(f"STFS entries        : {', '.join(save.stfs_entries)}")
    print(f"embedded world name : {save.world_name!r}")
    print(f"listing endian      : {save.listing_endian}")
    print(f"save version        : latest={save.latest_version} oldest={save.oldest_version}")
    print(f"compressed / inflated: {save.compressed_size:,} -> {save.inflated_size:,} bytes")
    print(f"internal file count : {len(save.files)}")
    print()

    print("-" * 78)
    print("ALL INTERNAL FILENAMES")
    print("-" * 78)
    for f in save.files:
        marker = "  <-- PLAYER" if is_player_file(f.file_name) else ""
        print(
            f"  {f.file_name:<46} {f.file_size:>10,} B  @{f.file_offset:<10} "
            f"[{classify_filetype(f.file_name)}]{marker}"
        )
    print()

    players = [f.file_name for f in save.files if is_player_file(f.file_name)]
    print("-" * 78)
    print(f"PLAYER RECORDS DETECTED: {len(players)}")
    print("-" * 78)
    profile_id = parse_profile_id(target.name)
    print(f"  (container profile_id from source filename: {profile_id or '(none)'})")
    for name in players:
        info = describe_player_file(name, profile_id)
        print(
            f"  {name:<46} role={info.role:<12} guest={str(info.is_guest):<5} "
            f"id={info.identity!r} basis={info.role_basis}"
        )
    if not players:
        print("  (none)")
    print()
    print("OK - no files were written or modified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
