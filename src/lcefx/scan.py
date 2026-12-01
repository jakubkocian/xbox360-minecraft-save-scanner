"""Per-save analysis producing one forensic report record.

Read-only throughout: `analyze_save` opens the source `.bin` with `open(..., "rb")`
and never writes, moves, renames or resigns anything.
"""

import re
import traceback
from pathlib import Path

from . import PARSER_VERSION
from . import nbt, savefile
from .players import (
    UNKNOWN,
    compute_confidence,
    describe_player_file,
    distinct_identities,
    distinct_player_records,
    is_player_file,
)

STATUS_OK = "OK"
STATUS_NO_PLAYERS = "OK_NO_PLAYER_RECORDS"
STATUS_FAILED = "PARSE_FAILED"

# Xbox 360 container filenames look like `E00000AA00000001__Save20200101000000.bin`
_PROFILE_PATTERN = re.compile(r"^(?P<profile>[0-9A-Fa-f]{16})__")

# CSV column order is fixed by the reporting spec.
CSV_COLUMNS = [
    "source_file",
    "profile_id",
    "embedded_world_name",
    "save_version",
    "player_count",
    "main_player_count",
    "other_player_count",
    "likely_guest_count",
    "player_records",
    "extracted_player_names_or_ids",
    "confidence",
    "status",
    "error",
]


def parse_profile_id(file_name: str) -> str:
    """Extract the Xbox 360 profile ID from a container filename, if present."""
    match = _PROFILE_PATTERN.match(Path(file_name).name)
    return match.group("profile").upper() if match else ""


def _empty_record(path: Path) -> dict:
    return {
        "source_file": path.name,
        "full_source_path": str(path.resolve()),
        "profile_id": parse_profile_id(path.name),
        "embedded_world_name": "",
        "save_version": "",
        "player_count": 0,
        "main_player_count": 0,
        "other_player_count": 0,
        "likely_guest_count": 0,
        "player_records": "",
        "extracted_player_names_or_ids": "",
        "confidence": UNKNOWN,
        "status": STATUS_FAILED,
        "error": "",
        # --- extra detail, emitted to JSON only ---
        "parser_version": PARSER_VERSION,
        "unclassified_player_count": 0,
        "distinct_identity_count": 0,
        "duplicate_player_records": 0,
        "oldest_version": "",
        "latest_version": "",
        "listing_endian": "",
        "internal_file_count": 0,
        "internal_files": [],
        "level_name": "",
        "source_size_bytes": 0,
        "player_details": [],
        "notes": [],
    }


def analyze_save(path) -> dict:
    """Analyze a single `.bin` save and return one report record."""
    path = Path(path)
    record = _empty_record(path)

    try:
        record["source_size_bytes"] = path.stat().st_size
    except OSError:
        pass

    try:
        save = savefile.open_save(path, keep_payload=True)
    except Exception as exc:  # noqa: BLE001 - a bad save must not stop the batch
        record["status"] = STATUS_FAILED
        record["confidence"] = UNKNOWN
        record["error"] = f"{type(exc).__name__}: {exc}"
        record["traceback"] = traceback.format_exc()
        return record

    record["embedded_world_name"] = save.world_name
    record["save_version"] = str(save.latest_version)
    record["oldest_version"] = save.oldest_version
    record["latest_version"] = save.latest_version
    record["listing_endian"] = save.listing_endian
    record["internal_file_count"] = len(save.files)
    record["internal_files"] = [f.file_name for f in save.files]

    # level.dat is small metadata, not terrain; failure here is non-fatal.
    try:
        record["level_name"] = str(nbt.level_data(save.file_bytes("level.dat")).get("LevelName", ""))
    except Exception:  # noqa: BLE001
        record["notes"].append("level.dat could not be parsed for LevelName")

    raw_player_names = [f.file_name for f in save.files if is_player_file(f.file_name)]
    player_names = distinct_player_records(raw_player_names)
    duplicates = len(raw_player_names) - len(player_names)
    if duplicates:
        record["notes"].append(
            f"{duplicates} duplicate player record filename(s) collapsed; counted once each"
        )
    record["duplicate_player_records"] = duplicates

    profile_id = record["profile_id"]
    infos = [describe_player_file(name, profile_id) for name in player_names]

    main_count = sum(1 for i in infos if i.is_main)
    other_count = sum(1 for i in infos if i.is_other)
    unclassified = sum(1 for i in infos if not i.is_main and not i.is_other)
    guest_count = sum(1 for i in infos if i.is_guest)

    record["player_count"] = len(player_names)
    record["main_player_count"] = main_count
    record["other_player_count"] = other_count
    record["unclassified_player_count"] = unclassified
    record["likely_guest_count"] = guest_count
    record["player_records"] = ";".join(player_names)
    record["extracted_player_names_or_ids"] = ";".join(i.identity for i in infos)
    record["distinct_identity_count"] = len(distinct_identities(infos))
    record["player_details"] = [
        {
            "file_name": i.file_name,
            "identity": i.identity,
            "role": i.role,
            "role_basis": i.role_basis,
            "scheme": i.scheme,
            "is_guest": i.is_guest,
            "xuid_hex": i.xuid_hex,
        }
        for i in infos
    ]

    if player_names:
        record["status"] = STATUS_OK
    else:
        record["status"] = STATUS_NO_PLAYERS
        record["notes"].append(
            "no players/*.dat records in this save; level.dat carries no embedded "
            "player data either, so no player ever persisted state in this world"
        )

    record["confidence"] = compute_confidence(
        record["player_count"], main_count, other_count, parse_ok=True
    )

    if unclassified and record["player_count"] >= 4:
        record["notes"].append(
            f"{unclassified} record(s) could not be assigned a main/other role"
        )

    if any(i.scheme == "xuid" for i in infos):
        record["notes"].append(
            "Xbox 360 naming: filenames carry no P_/N_ prefix and no name component, "
            "so main/other is resolved by XUID vs container profile ID, and guest "
            "status is not determinable from filenames"
        )

    return record


def scan_directory(root, pattern: str = "*.bin"):
    """Recursively analyze every matching save beneath `root`."""
    root = Path(root)
    return [analyze_save(p) for p in sorted(root.rglob(pattern))]
