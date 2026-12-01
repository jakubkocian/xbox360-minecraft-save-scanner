"""Player-record classification for Legacy Console Edition saves.

Two sources of truth, both from the pinned upstream checkout:

1. `code/LCEFile/LCEFile.cpp` :: LCEFile::initialize() - decides which internal
   filenames are `FILETYPE::PLAYER`. Upstream's rule, in order, is: a name is a
   PLAYER record if it starts with `players/` OR contains no `/` at all, *after*
   every other pattern (.mcr, GAMEDATA_000*, entities.dat, level.dat, data/*,
   *.grf) has failed to match.

2. `docs/players.md` - naming conventions observed across consoles:
       P_*   primary / main player
       N_*   other players
       names whose player-name component is empty (trailing `_`) are likely guests
       WiiU  players/<32 hex>.dat  (no P_/N_ prefix; role not encoded)

Upstream: zugebot/LegacyEditor tag v1.4.5 (9836221ccd3c8698cc16a5d1fc4e0bfd4b8b3364)
"""

import re
from dataclasses import dataclass

# --- FILETYPE names, matching lce::FILETYPE ------------------------------------
PLAYER = "PLAYER"
LEVEL = "LEVEL"
GRF = "GRF"
MAP = "MAP"
VILLAGE = "VILLAGE"
DATA_MAPPING = "DATA_MAPPING"
STRUCTURE = "STRUCTURE"
NONE = "NONE"
ENTITY_OVERWORLD = "ENTITY_OVERWORLD"
ENTITY_NETHER = "ENTITY_NETHER"
ENTITY_END = "ENTITY_END"
OLD_REGION_OVERWORLD = "OLD_REGION_OVERWORLD"
OLD_REGION_NETHER = "OLD_REGION_NETHER"
OLD_REGION_END = "OLD_REGION_END"
NEW_REGION_OVERWORLD = "NEW_REGION_OVERWORLD"
NEW_REGION_NETHER = "NEW_REGION_NETHER"
NEW_REGION_END = "NEW_REGION_END"

# --- confidence levels ---------------------------------------------------------
VERY_HIGH = "VERY_HIGH"
HIGH = "HIGH"
MEDIUM = "MEDIUM"
LOW = "LOW"
UNKNOWN = "UNKNOWN"

# --- roles ---------------------------------------------------------------------
ROLE_MAIN = "main"
ROLE_OTHER = "other"
ROLE_UNCLASSIFIED = "unclassified"

_NEW_REGION_DIMS = [NEW_REGION_OVERWORLD, NEW_REGION_NETHER, NEW_REGION_END]

# P_<hwid>_<session>_<name> / N_<hwid>_<session>_<name>
_PN_PATTERN = re.compile(r"^(?P<role>[PN])_(?P<hwid>[0-9A-Za-z]+)_(?P<session>[0-9]+)_(?P<name>.*)$")
# WiiU style: a bare 32-character hex UUID
_UUID_PATTERN = re.compile(r"^[0-9a-fA-F]{32}$")
# Xbox 360 style: a bare decimal 64-bit XUID, e.g. players/16140901794640297985.dat
_XUID_PATTERN = re.compile(r"^[0-9]{15,20}$")


def xuid_to_hex(decimal_text: str):
    """Render an Xbox 360 decimal XUID as its canonical 16-digit hex form.

    Xbox 360 stores player records as `players/<decimal XUID>.dat`; the hex form
    is what appears in the save container's own filename (the profile ID), which
    lets a record be matched against the profile that owns the save.
    """
    try:
        value = int(decimal_text)
    except (TypeError, ValueError):
        return None
    if value < 0 or value > 0xFFFFFFFFFFFFFFFF:
        return None
    return format(value, "016X")


def classify_filetype(name: str) -> str:
    """Port of LCEFile::initialize(). Returns the upstream FILETYPE name.

    `is_old_region` is irrelevant to player detection, so the OLD_* variants are
    reported for `.mcr` files (which is what Xbox 360 saves use).
    """
    if name.endswith(".mcr"):
        if name.startswith("DIM-1"):
            return OLD_REGION_NETHER
        if name.startswith("DIM1"):
            return OLD_REGION_END
        if name.startswith("r"):
            return OLD_REGION_OVERWORLD
        return NONE

    if name.startswith("GAMEDATA_000"):
        if len(name) < 13:
            return NONE
        dim = ord(name[12]) - 48
        if dim < 0 or dim > 2:
            return NONE
        return _NEW_REGION_DIMS[dim]

    if name == "entities.dat":
        return ENTITY_OVERWORLD

    if name.endswith("entities.dat"):
        if name.startswith("DIM-1"):
            return ENTITY_NETHER
        if name.startswith("DIM1/"):
            return ENTITY_END
        return NONE

    if name == "level.dat":
        return LEVEL

    if name.startswith("data/map_"):
        return MAP

    if name == "data/villages.dat":
        return VILLAGE

    if name == "data/largeMapDataMappings.dat":
        return DATA_MAPPING

    if name.startswith("data/"):
        return STRUCTURE

    if name.endswith(".grf"):
        return GRF

    # Upstream's catch-all: `players/` prefixed, or any name with no path separator.
    if name.startswith("players/") or "/" not in name:
        return PLAYER

    return NONE


def is_player_file(name: str) -> bool:
    """True if the internal filename is a persisted player record."""
    return classify_filetype(name) == PLAYER


def player_stem(name: str) -> str:
    """Strip the `players/` folder prefix and a trailing `.dat` extension."""
    stem = name
    if stem.startswith("players/"):
        stem = stem[len("players/") :]
    if stem.lower().endswith(".dat"):
        stem = stem[: -len(".dat")]
    return stem


@dataclass(frozen=True)
class PlayerFileInfo:
    """Interpretation of one player record filename."""

    file_name: str
    stem: str
    role: str
    is_guest: bool
    identity: str
    hwid: str = ""
    session: str = ""
    xuid_hex: str = ""
    scheme: str = "unknown"
    role_basis: str = "none"

    @property
    def is_main(self) -> bool:
        return self.role == ROLE_MAIN

    @property
    def is_other(self) -> bool:
        return self.role == ROLE_OTHER


def describe_player_file(name: str, profile_id: str = "") -> PlayerFileInfo:
    """Interpret a player record filename.

    Three naming schemes are recognised:

    `pn`    P_/N_ prefixed (PS3, PS4, Vita, Switch). Role is encoded in the
            prefix. A record whose player-name component is empty (stem ends in
            `_`) is flagged as a likely guest, per docs/players.md: "ending with
            '_' probably means joined as a guest".

    `xuid`  Xbox 360: `players/<decimal XUID>.dat`. The filename carries no role
            prefix, so the role is resolved by matching the record's XUID against
            `profile_id` - the profile that owns the save container, taken from
            the source `.bin` filename. That record is the main player; the rest
            are other players. Without a `profile_id` the role stays unclassified.

    `uuid`  WiiU: `players/<32 hex>.dat`. No role information is encoded.
    """
    stem = player_stem(name)

    role = ROLE_UNCLASSIFIED
    role_basis = "none"
    scheme = "unknown"
    hwid = ""
    session = ""
    xuid_hex = ""

    match = _PN_PATTERN.match(stem)
    name_component = None
    if stem.startswith("P_") or stem.startswith("N_"):
        scheme = "pn"
        role = ROLE_MAIN if stem.startswith("P_") else ROLE_OTHER
        role_basis = "filename_prefix"
        if match:
            hwid = match.group("hwid")
            session = match.group("session")
            identity = match.group("name")
            name_component = identity
        else:
            identity = stem[2:]
    elif _XUID_PATTERN.match(stem):
        scheme = "xuid"
        xuid_hex = xuid_to_hex(stem) or ""
        identity = xuid_hex or stem
        if profile_id and xuid_hex:
            if xuid_hex.upper() == profile_id.strip().upper():
                role = ROLE_MAIN
                role_basis = "xuid_matches_container_profile"
            else:
                role = ROLE_OTHER
                role_basis = "xuid_differs_from_container_profile"
    elif _UUID_PATTERN.match(stem):
        scheme = "uuid"
        identity = stem
    else:
        identity = stem

    # docs/players.md: an *empty name component* marks a likely guest.
    # This is deliberately not "the stem ends with '_'": a nonempty name can
    # itself end in an underscore (e.g. the synthetic example `Example_Name_`)
    # and must not be mistaken for a guest.
    # Xbox 360 / WiiU filenames carry no name component at all, so this signal is
    # simply unavailable there - it never fires, rather than guessing.
    if scheme != "pn":
        is_guest = False
    elif name_component is not None:
        is_guest = name_component == ""
    else:
        is_guest = stem.endswith("_")

    return PlayerFileInfo(
        file_name=name,
        stem=stem,
        role=role,
        is_guest=is_guest,
        identity=identity,
        hwid=hwid,
        session=session,
        xuid_hex=xuid_hex,
        scheme=scheme,
        role_basis=role_basis,
    )


def distinct_player_records(names):
    """Deduplicate player record filenames, preserving first-seen order.

    Duplicate *entries* for the same internal filename (which some saves contain)
    must not inflate the player count, so counting is done on the exact internal
    filename.
    """
    seen = set()
    ordered = []
    for name in names:
        if name in seen:
            continue
        seen.add(name)
        ordered.append(name)
    return ordered


def distinct_identities(infos):
    """Deduplicate players by identity, to show how many *people* are represented.

    A single person can persist several records (different sessions or gamertags),
    so this is reported alongside - never instead of - the record count.
    Guests are keyed by their full stem, since they carry no distinguishing name.
    """
    seen = set()
    ordered = []
    for info in infos:
        key = info.identity.lower() if info.identity else f"<guest>{info.stem}"
        if key in seen:
            continue
        seen.add(key)
        ordered.append(key)
    return ordered


def compute_confidence(player_count, main_count, other_count, parse_ok=True):
    """Map counts onto the required confidence scale.

    VERY_HIGH : >= 4 distinct records, including a main player and >= 3 others
    HIGH      : >= 4 distinct records, but classification is partially uncertain
    MEDIUM    : 2 or 3 distinct records
    LOW       : exactly 1 record
    UNKNOWN   : parsing failed, or no player records could be interpreted
    """
    if not parse_ok:
        return UNKNOWN
    if player_count <= 0:
        return UNKNOWN
    if player_count >= 4:
        if main_count >= 1 and other_count >= 3:
            return VERY_HIGH
        return HIGH
    if player_count >= 2:
        return MEDIUM
    return LOW


# Ordering used to break ties when sorting results by player_count descending.
_CONFIDENCE_RANK = {VERY_HIGH: 4, HIGH: 3, MEDIUM: 2, LOW: 1, UNKNOWN: 0}


def confidence_rank(confidence: str) -> int:
    return _CONFIDENCE_RANK.get(confidence, 0)


def sort_results(results):
    """Sort report rows by player_count desc, then confidence desc, then filename.

    `results` may be dicts or objects exposing `player_count`, `confidence` and
    `source_file`.
    """

    def key(row):
        get = row.get if isinstance(row, dict) else (lambda k, d=None: getattr(row, k, d))
        return (
            -int(get("player_count", 0) or 0),
            -confidence_rank(get("confidence", UNKNOWN)),
            str(get("source_file", "")).lower(),
        )

    return sorted(results, key=key)
