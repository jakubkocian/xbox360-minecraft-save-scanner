"""Read-only batch scanner for Minecraft: Xbox 360 Edition `.bin` world saves.

Finds and ranks worlds by the number of distinct persisted player records.

Usage:
    python src/scan_worlds.py [--input DIR] [--output DIR]

Writes output/results.csv, output/results.json and output/internal-files.txt.
Never writes to, or modifies, anything under the input directory.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lcefx import PARSER_VERSION, UPSTREAM_COMMIT, UPSTREAM_TAG
from lcefx import report, xmem
from lcefx.players import sort_results
from lcefx.scan import STATUS_FAILED, analyze_save

ROOT = Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Rank Xbox 360 Minecraft saves by distinct persisted player records.",
    )
    parser.add_argument(
        "--input",
        default=str(ROOT / "input-worlds"),
        help="directory to scan recursively for .bin saves (opened read-only)",
    )
    parser.add_argument(
        "--output",
        default=str(ROOT / "output"),
        help="directory for results.csv, results.json and internal-files.txt",
    )
    parser.add_argument(
        "--pattern", default="*.bin", help="glob pattern for save files (default: *.bin)"
    )
    parser.add_argument("--quiet", action="store_true", help="suppress per-file progress")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    input_dir = Path(args.input)
    output_dir = Path(args.output)

    if not input_dir.is_dir():
        print(f"error: input directory not found: {input_dir}", file=sys.stderr)
        return 2

    # Hard safety rail: outputs must never land inside the read-only corpus.
    try:
        output_dir.resolve().relative_to(input_dir.resolve())
    except ValueError:
        pass
    else:
        print(
            f"error: refusing to write output inside the read-only input tree "
            f"({output_dir} is under {input_dir})",
            file=sys.stderr,
        )
        return 2

    saves = sorted(input_dir.rglob(args.pattern))
    if not saves:
        print(f"error: no files matching {args.pattern!r} under {input_dir}", file=sys.stderr)
        return 2

    print(f"parser      : {PARSER_VERSION}")
    print(f"upstream    : LegacyEditor {UPSTREAM_TAG} @ {UPSTREAM_COMMIT}")
    print(f"lzx library : {xmem.library_path()}")
    print(f"input       : {input_dir.resolve()}  (read-only)")
    print(f"output      : {output_dir.resolve()}")
    print(f"saves found : {len(saves)}")
    print()

    records = []
    for index, path in enumerate(saves, start=1):
        record = analyze_save(path)
        records.append(record)
        if not args.quiet:
            status = record["status"]
            detail = record["error"] if status == STATUS_FAILED else (
                f"{record['player_count']} player record(s)"
            )
            print(f"  [{index:>2}/{len(saves)}] {path.name:<46} {status:<21} {detail}")

    ordered = sort_results(records)

    csv_path = report.write_csv(ordered, output_dir / "results.csv")
    json_path = report.write_json(ordered, output_dir / "results.json")
    files_path = report.write_internal_files(ordered, output_dir / "internal-files.txt")
    prov_path = report.write_provenance(output_dir / "upstream-provenance.txt")

    print()
    report.print_console_table(ordered)
    report.print_summary(ordered)

    print()
    print("Wrote:")
    for path in (csv_path, json_path, files_path, prov_path):
        print(f"  {path}")

    failed = sum(1 for r in records if r["status"] == STATUS_FAILED)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
