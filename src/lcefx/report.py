"""Report emitters: CSV, JSON, internal-file dump, and a console table."""

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from . import PARSER_VERSION, UPSTREAM_COMMIT, UPSTREAM_TAG, UPSTREAM_URL
from .players import VERY_HIGH, HIGH, sort_results
from .scan import CSV_COLUMNS

LIMITATION_NOTE = (
    "LIMITATION: Minecraft: Xbox 360 Edition saves contain no historical "
    "'maximum simultaneous players' field. No such value is recorded anywhere in "
    "the save container, the file listing, or level.dat. player_count is therefore "
    "a PROXY: it is the number of distinct persisted player records "
    "(players/*.dat) found in the save. Records can be missing or multiple "
    "records can belong to one person, so the count is neither a guaranteed "
    "lower nor upper bound on unique people, and says nothing about how many "
    "were online at the same time."
)


def csv_safe(value):
    """Neutralize spreadsheet formulas in untrusted textual fields.

    JSON retains the exact original data. Numeric values remain numeric.
    """
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n"))
        or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
    ):
        return "'" + value
    return value


def write_csv(records, out_path) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for record in records:
            writer.writerow({key: csv_safe(record.get(key, "")) for key in CSV_COLUMNS})
    return out_path


def write_json(records, out_path) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "parser_version": PARSER_VERSION,
        "upstream": {
            "project": UPSTREAM_URL,
            "tag": UPSTREAM_TAG,
            "commit": UPSTREAM_COMMIT,
        },
        "limitation": LIMITATION_NOTE,
        "player_count_definition": (
            "number of distinct persisted player records (players/*.dat), "
            "deduplicated on the exact internal filename"
        ),
        "confidence_scale": {
            "VERY_HIGH": ">=4 distinct player records, including a main player and >=3 others",
            "HIGH": ">=4 distinct player records, but classification is partially uncertain",
            "MEDIUM": "2 or 3 distinct player records",
            "LOW": "1 player record",
            "UNKNOWN": "parsing failed, or no player records could be interpreted",
        },
        "save_count": len(records),
        "results": records,
    }
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
    return out_path


def write_internal_files(records, out_path) -> Path:
    """Dump every internal filename of every save, for auditability."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "Internal file listing of every scanned save",
        f"parser: {PARSER_VERSION}",
        f"upstream: {UPSTREAM_URL} {UPSTREAM_TAG} @ {UPSTREAM_COMMIT}",
        f"generated: {datetime.now(timezone.utc).isoformat()}",
        "",
    ]
    for record in records:
        lines.append("=" * 78)
        lines.append(record["source_file"])
        lines.append(f"  path        : {record['full_source_path']}")
        lines.append(f"  profile_id  : {record['profile_id'] or '(none)'}")
        lines.append(f"  world name  : {record['embedded_world_name'] or '(none)'}")
        lines.append(f"  save version: {record['save_version'] or '(unknown)'}")
        lines.append(f"  status      : {record['status']}")
        if record.get("error"):
            lines.append(f"  error       : {record['error']}")
        files = record.get("internal_files") or []
        lines.append(f"  internal files ({len(files)}):")
        for name in files:
            marker = "  <-- PLAYER RECORD" if name in (record.get("player_records") or "").split(";") else ""
            lines.append(f"    {name}{marker}")
        lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def write_provenance(out_path) -> Path:
    """Record exactly which upstream code this scan depended on."""
    from . import UPSTREAM_SUBMODULE_LCE_COMMIT
    from .xmem import library_path

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        "\n".join(
            [
                "Upstream implementation used by this scan",
                "=" * 78,
                f"project           : {UPSTREAM_URL}",
                f"tag               : {UPSTREAM_TAG}",
                f"commit            : {UPSTREAM_COMMIT}",
                f"submodule include/lce commit : {UPSTREAM_SUBMODULE_LCE_COMMIT}",
                f"checkout location : vendor/LegacyEditor",
                f"parser version    : {PARSER_VERSION}",
                "",
                "Reused binary (NOT reimplemented):",
                f"  Xbox 360 XMemDecompress / LZX : {library_path()}",
                "  bound via ctypes; shipped inside the upstream checkout",
                "  (see vendor/LegacyEditor/include/xcompress/CMakeLists.txt)",
                "",
                "Ported from upstream source (structural parsers, no compression):",
                "  common/binfile/BINSupport.cpp        -> src/lcefx/stfs.py",
                "  code/SaveFile/fileListing.cpp        -> src/lcefx/listing.py",
                "  code/LCEFile/LCEFile.cpp             -> src/lcefx/players.py",
                "  common/data/DataReader.cpp           -> src/lcefx/reader.py",
                "  code/ConsoleParser/consoles/Xbox360BIN.cpp -> src/lcefx/savefile.py",
                "",
                f"generated: {datetime.now(timezone.utc).isoformat()}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return out_path


def print_console_table(records, stream=None) -> None:
    """Print a readable table sorted by player_count descending."""
    import sys

    stream = stream or sys.stdout
    ordered = sort_results(records)

    headers = [
        ("source_file", "SOURCE FILE", 44),
        ("profile_id", "PROFILE ID", 16),
        ("embedded_world_name", "WORLD NAME", 24),
        ("save_version", "VER", 3),
        ("player_count", "PLY", 3),
        ("main_player_count", "MAIN", 4),
        ("other_player_count", "OTHR", 4),
        ("likely_guest_count", "GST", 3),
        ("confidence", "CONFIDENCE", 10),
        ("status", "STATUS", 21),
    ]

    def row_text(values):
        cells = []
        for (_, _, width), value in zip(headers, values):
            text = str(value)
            if len(text) > width:
                text = text[: width - 1] + "…"
            cells.append(text.ljust(width))
        return "  ".join(cells).rstrip()

    line = "-" * (sum(w for _, _, w in headers) + 2 * (len(headers) - 1))
    print(line, file=stream)
    print(row_text([h for _, h, _ in headers]), file=stream)
    print(line, file=stream)
    for record in ordered:
        print(row_text([record.get(key, "") for key, _, _ in headers]), file=stream)
    print(line, file=stream)


def print_summary(records, stream=None) -> None:
    """Print the strongest candidate worlds and the proxy-metric limitation."""
    import sys

    stream = stream or sys.stdout
    ordered = sort_results(records)
    strong = [r for r in ordered if r.get("player_count", 0) >= 4]

    print(file=stream)
    print("=" * 78, file=stream)
    print("STRONGEST CANDIDATES (>= 4 distinct persisted player records)", file=stream)
    print("=" * 78, file=stream)

    if not strong:
        print("  None. No save in this corpus reaches 4 distinct player records.", file=stream)
        best = ordered[0] if ordered else None
        if best:
            print(
                f"  Highest observed: {best['source_file']} "
                f"with {best['player_count']} record(s).",
                file=stream,
            )
    else:
        for rank, record in enumerate(strong, start=1):
            print(
                f"{rank}. {record['source_file']}  "
                f"[{record['confidence']}]",
                file=stream,
            )
            print(f"     world        : {record['embedded_world_name']!r}", file=stream)
            print(f"     profile_id   : {record['profile_id']}", file=stream)
            print(
                f"     players      : {record['player_count']} distinct records "
                f"({record['main_player_count']} main, {record['other_player_count']} other, "
                f"{record['likely_guest_count']} likely guest)",
                file=stream,
            )
            print(f"     identities   : {record['extracted_player_names_or_ids']}", file=stream)
            print(f"     path         : {record['full_source_path']}", file=stream)
            print(file=stream)

    counts = {}
    for record in ordered:
        counts[record.get("confidence", "UNKNOWN")] = (
            counts.get(record.get("confidence", "UNKNOWN"), 0) + 1
        )
    print("Confidence distribution:", file=stream)
    for level in (VERY_HIGH, HIGH, "MEDIUM", "LOW", "UNKNOWN"):
        if counts.get(level):
            print(f"  {level:<10} {counts[level]}", file=stream)

    print(file=stream)
    for chunk in _wrap(LIMITATION_NOTE, 78):
        print(chunk, file=stream)


def _wrap(text: str, width: int):
    import textwrap

    return textwrap.wrap(text, width=width)
