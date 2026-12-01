"""Automated tests for player classification, guest detection, counting,
confidence calculation and sorting.

Run:  python src/tests/test_scanner.py       (or: python run.ps1 -Test)
"""

import sys
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lcefx import players, report, savefile, stfs, xmem
from lcefx.players import (
    HIGH,
    LOW,
    MEDIUM,
    PLAYER,
    ROLE_MAIN,
    ROLE_OTHER,
    ROLE_UNCLASSIFIED,
    UNKNOWN,
    VERY_HIGH,
    classify_filetype,
    compute_confidence,
    describe_player_file,
    distinct_identities,
    distinct_player_records,
    is_player_file,
    player_stem,
    sort_results,
    xuid_to_hex,
)
from lcefx.scan import parse_profile_id

# Synthetic Xbox 360 XUIDs. These are made-up values in the real XUID range
# (0xE0.. offline/live profile space); they are NOT taken from any real save.
OWNER = "E00000AA00000001"
OWNER_DEC = "16140901794640297985"
OTHER_DEC = "16140901867654742018"  # E00000BB00000002


class TestFileTypeClassification(unittest.TestCase):
    """classify_filetype must match LegacyEditor's LCEFile::initialize()."""

    def test_xbox360_player_records_are_players(self):
        self.assertEqual(classify_filetype(f"players/{OWNER_DEC}.dat"), PLAYER)
        self.assertTrue(is_player_file(f"players/{OWNER_DEC}.dat"))

    def test_console_pn_records_are_players(self):
        for name in (
            "P_abcdef000001_00000001_Example_Player.dat",
            "N_abcdef000001_00000003_.dat",
            "players/00000000000040008000000000000001.dat",
        ):
            with self.subTest(name=name):
                self.assertTrue(is_player_file(name), name)

    def test_non_player_files_are_not_players(self):
        cases = {
            "level.dat": "LEVEL",
            "entities.dat": "ENTITY_OVERWORLD",
            "DIM-1entities.dat": "ENTITY_NETHER",
            "DIM1/entities.dat": "ENTITY_END",
            "data/villages.dat": "VILLAGE",
            "data/largeMapDataMappings.dat": "DATA_MAPPING",
            "data/map_0.dat": "MAP",
            "data/mapDataMappings.dat": "STRUCTURE",
            "requiredGameRules.grf": "GRF",
            "r.0.0.mcr": "OLD_REGION_OVERWORLD",
            "DIM-1r.0.0.mcr": "OLD_REGION_NETHER",
            "DIM1/r.0.0.mcr": "OLD_REGION_END",
            "GAMEDATA_0000ff00": "NEW_REGION_OVERWORLD",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(classify_filetype(name), expected)
                self.assertFalse(is_player_file(name))

    def test_level_dat_is_never_counted_as_a_player(self):
        # `level.dat` has no '/', so the catch-all rule would wrongly claim it
        # if the ordering of upstream's checks were not preserved.
        self.assertFalse(is_player_file("level.dat"))
        self.assertFalse(is_player_file("entities.dat"))

    def test_player_stem_strips_folder_and_extension(self):
        self.assertEqual(player_stem(f"players/{OWNER_DEC}.dat"), OWNER_DEC)
        self.assertEqual(player_stem("P_a_1_Example.dat"), "P_a_1_Example")
        self.assertEqual(player_stem("P_abcdef000004_abcdef_1"), "P_abcdef000004_abcdef_1")


class TestXuidConversion(unittest.TestCase):
    def test_decimal_xuid_to_hex(self):
        self.assertEqual(xuid_to_hex(OWNER_DEC), OWNER)
        self.assertEqual(xuid_to_hex(OTHER_DEC), "E00000BB00000002")

    def test_rejects_non_numeric_and_out_of_range(self):
        self.assertIsNone(xuid_to_hex("notanumber"))
        self.assertIsNone(xuid_to_hex(str(2**64)))

    def test_profile_id_parsed_from_container_filename(self):
        self.assertEqual(
            parse_profile_id("E00000AA00000001__Save20200101000000.bin"), OWNER
        )
        self.assertEqual(
            parse_profile_id("E00000AA00000001__Tave20200101000000.bin"), OWNER
        )
        self.assertEqual(parse_profile_id("random-name.bin"), "")


class TestRoleClassification(unittest.TestCase):
    def test_pn_prefix_drives_role(self):
        self.assertEqual(describe_player_file("P_abcdef000001_00000001_Example_Player.dat").role, ROLE_MAIN)
        self.assertEqual(describe_player_file("N_abcdef000001_00000003_x.dat").role, ROLE_OTHER)

    def test_pn_name_extraction(self):
        info = describe_player_file("N_abcdef000002_123456789_Example_Other.dat")
        self.assertEqual(info.identity, "Example_Other")
        self.assertEqual(info.hwid, "abcdef000002")
        self.assertEqual(info.session, "123456789")

    def test_xbox360_owner_record_is_main(self):
        info = describe_player_file(f"players/{OWNER_DEC}.dat", profile_id=OWNER)
        self.assertEqual(info.role, ROLE_MAIN)
        self.assertEqual(info.identity, OWNER)
        self.assertEqual(info.role_basis, "xuid_matches_container_profile")

    def test_xbox360_non_owner_record_is_other(self):
        info = describe_player_file(f"players/{OTHER_DEC}.dat", profile_id=OWNER)
        self.assertEqual(info.role, ROLE_OTHER)
        self.assertEqual(info.identity, "E00000BB00000002")

    def test_xbox360_role_unclassified_without_profile_id(self):
        info = describe_player_file(f"players/{OWNER_DEC}.dat")
        self.assertEqual(info.role, ROLE_UNCLASSIFIED)
        self.assertEqual(info.scheme, "xuid")

    def test_profile_id_match_is_case_insensitive(self):
        info = describe_player_file(f"players/{OWNER_DEC}.dat", profile_id=OWNER.lower())
        self.assertEqual(info.role, ROLE_MAIN)

    def test_wiiu_uuid_record_has_no_role(self):
        info = describe_player_file("players/00000000000040008000000000000001.dat")
        self.assertEqual(info.scheme, "uuid")
        self.assertEqual(info.role, ROLE_UNCLASSIFIED)


class TestGuestDetection(unittest.TestCase):
    """docs/players.md: a trailing '_' (empty name component) marks a likely guest."""

    def test_trailing_underscore_marks_guest(self):
        self.assertTrue(describe_player_file("N_abcdef000001_00000003_.dat").is_guest)
        self.assertTrue(describe_player_file("N_abcdef000001_100000001_.dat").is_guest)

    def test_named_player_is_not_a_guest(self):
        self.assertFalse(describe_player_file("P_abcdef000001_00000001_Example_Player.dat").is_guest)
        self.assertFalse(describe_player_file("N_abcdef000003_123456791_Example_Name_.dat").is_guest)

    def test_guest_flag_never_fires_on_xbox360_names(self):
        # Xbox 360 filenames carry no name component, so guest status is simply
        # not determinable - it must report False rather than guess.
        info = describe_player_file(f"players/{OWNER_DEC}.dat", profile_id=OWNER)
        self.assertFalse(info.is_guest)


class TestDistinctCounting(unittest.TestCase):
    def test_duplicate_filenames_counted_once(self):
        names = [
            f"players/{OWNER_DEC}.dat",
            f"players/{OTHER_DEC}.dat",
            f"players/{OWNER_DEC}.dat",  # duplicate entry
        ]
        self.assertEqual(len(distinct_player_records(names)), 2)

    def test_order_is_preserved(self):
        names = ["players/3.dat", "players/1.dat", "players/3.dat", "players/2.dat"]
        self.assertEqual(
            distinct_player_records(names),
            ["players/3.dat", "players/1.dat", "players/2.dat"],
        )

    def test_distinct_records_differ_from_distinct_identities(self):
        # One person, two persisted records (different sessions) -> 2 records, 1 identity.
        names = [
            "P_abcdef000002_123456788_Example_Other.dat",
            "P_abcdef000002_123456790_Example_Other.dat",
        ]
        self.assertEqual(len(distinct_player_records(names)), 2)
        infos = [describe_player_file(n) for n in names]
        self.assertEqual(len(distinct_identities(infos)), 1)

    def test_guests_are_not_merged_together(self):
        names = ["N_aa_1_.dat", "N_bb_2_.dat"]
        infos = [describe_player_file(n) for n in names]
        self.assertEqual(len(distinct_identities(infos)), 2)

    def test_empty_input(self):
        self.assertEqual(distinct_player_records([]), [])
        self.assertEqual(distinct_identities([]), [])


class TestConfidence(unittest.TestCase):
    def test_very_high_requires_main_plus_three_others(self):
        self.assertEqual(compute_confidence(4, 1, 3), VERY_HIGH)
        self.assertEqual(compute_confidence(6, 1, 5), VERY_HIGH)

    def test_four_records_without_clean_split_is_high(self):
        self.assertEqual(compute_confidence(4, 0, 4), HIGH)  # no main identified
        self.assertEqual(compute_confidence(4, 1, 2), HIGH)  # one unclassified
        self.assertEqual(compute_confidence(4, 0, 0), HIGH)  # roles unknown entirely

    def test_medium_for_two_or_three(self):
        self.assertEqual(compute_confidence(2, 1, 1), MEDIUM)
        self.assertEqual(compute_confidence(3, 1, 2), MEDIUM)

    def test_low_for_single_record(self):
        self.assertEqual(compute_confidence(1, 1, 0), LOW)
        self.assertEqual(compute_confidence(1, 0, 0), LOW)

    def test_unknown_for_zero_records_or_failed_parse(self):
        self.assertEqual(compute_confidence(0, 0, 0), UNKNOWN)
        self.assertEqual(compute_confidence(5, 1, 4, parse_ok=False), UNKNOWN)

    def test_boundary_between_medium_and_high(self):
        self.assertEqual(compute_confidence(3, 1, 2), MEDIUM)
        self.assertEqual(compute_confidence(4, 1, 3), VERY_HIGH)


class TestSorting(unittest.TestCase):
    def test_sorts_by_player_count_descending(self):
        rows = [
            {"source_file": "a.bin", "player_count": 1, "confidence": LOW},
            {"source_file": "b.bin", "player_count": 4, "confidence": VERY_HIGH},
            {"source_file": "c.bin", "player_count": 2, "confidence": MEDIUM},
        ]
        self.assertEqual(
            [r["source_file"] for r in sort_results(rows)], ["b.bin", "c.bin", "a.bin"]
        )

    def test_confidence_breaks_ties_on_equal_counts(self):
        rows = [
            {"source_file": "a.bin", "player_count": 4, "confidence": HIGH},
            {"source_file": "b.bin", "player_count": 4, "confidence": VERY_HIGH},
        ]
        self.assertEqual(
            [r["source_file"] for r in sort_results(rows)], ["b.bin", "a.bin"]
        )

    def test_filename_breaks_remaining_ties(self):
        rows = [
            {"source_file": "z.bin", "player_count": 2, "confidence": MEDIUM},
            {"source_file": "a.bin", "player_count": 2, "confidence": MEDIUM},
        ]
        self.assertEqual(
            [r["source_file"] for r in sort_results(rows)], ["a.bin", "z.bin"]
        )

    def test_failed_rows_sink_to_the_bottom(self):
        rows = [
            {"source_file": "bad.bin", "player_count": 0, "confidence": UNKNOWN},
            {"source_file": "ok.bin", "player_count": 1, "confidence": LOW},
        ]
        self.assertEqual(
            [r["source_file"] for r in sort_results(rows)], ["ok.bin", "bad.bin"]
        )

    def test_sorting_does_not_mutate_input(self):
        rows = [
            {"source_file": "a.bin", "player_count": 1, "confidence": LOW},
            {"source_file": "b.bin", "player_count": 4, "confidence": VERY_HIGH},
        ]
        sort_results(rows)
        self.assertEqual(rows[0]["source_file"], "a.bin")


class TestEndToEndClassification(unittest.TestCase):
    """The full main/other/guest tally for a realistic 4-player Xbox 360 world."""

    def test_four_player_world_scores_very_high(self):
        names = [
            "players/16140901940669186051.dat",  # E00000CC00000003
            f"players/{OWNER_DEC}.dat",  # the owner
            "players/16140902013683630084.dat",  # E00000DD00000004
            f"players/{OTHER_DEC}.dat",
        ]
        distinct = distinct_player_records(names)
        infos = [describe_player_file(n, profile_id=OWNER) for n in distinct]
        main = sum(1 for i in infos if i.is_main)
        other = sum(1 for i in infos if i.is_other)
        guests = sum(1 for i in infos if i.is_guest)

        self.assertEqual((len(distinct), main, other, guests), (4, 1, 3, 0))
        self.assertEqual(compute_confidence(len(distinct), main, other), VERY_HIGH)

    def test_mixed_pn_world_with_guests(self):
        names = [
            "P_abcdef000001_00000001_Example_Player.dat",
            "N_abcdef000001_00000003_.dat",
            "N_abcdef000001_100000001_.dat",
            "N_abcdef000002_123456789_Example_Other.dat",
        ]
        infos = [describe_player_file(n) for n in names]
        main = sum(1 for i in infos if i.is_main)
        other = sum(1 for i in infos if i.is_other)
        guests = sum(1 for i in infos if i.is_guest)
        self.assertEqual((main, other, guests), (1, 3, 2))
        self.assertEqual(compute_confidence(len(names), main, other), VERY_HIGH)


class TestReleaseSafety(unittest.TestCase):
    def test_formula_cells_are_neutralized(self):
        for value in ("=1+1", " +1", "-1", "@SUM(1)", "\ttext", "\rtext",
                      "\ntext", "＝1", " ＠x"):
            with self.subTest(value=value):
                self.assertEqual(report.csv_safe(value), "'" + value)
        for value in ("plain text", "", 4, -1):
            self.assertEqual(report.csv_safe(value), value)

    def test_invalid_decompression_sizes_fail_before_native_load(self):
        with patch.object(xmem, "load_library") as load:
            for size in (0, -1, xmem.MAX_INFLATED_SIZE + 1, 2**32):
                with self.assertRaises(xmem.XMemError):
                    xmem.xdecompress(b"x", size)
            with self.assertRaises(xmem.XMemError):
                xmem.xdecompress(b"", 1)
            with patch.object(xmem, "MAX_COMPRESSED_SIZE", 1):
                with self.assertRaises(xmem.XMemError):
                    xmem.xdecompress(b"xx", 1)
            load.assert_not_called()

    def test_source_size_limit(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.bin"
            path.write_bytes(b"abcd")
            with patch.object(savefile, "MAX_SOURCE_SIZE", 3):
                with self.assertRaises(stfs.StfsError):
                    savefile.read_source_bytes(path)
            self.assertEqual(path.read_bytes(), b"abcd")

    def test_untrusted_dll_is_rejected(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "xcompress.dll"
            path.write_bytes(b"not the upstream binary")
            with self.assertRaises(xmem.XMemError):
                xmem.verify_library(path)
            path.write_bytes(b"x" * xmem._DLL_SIZE)
            with self.assertRaises(xmem.XMemError):
                xmem.verify_library(path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
