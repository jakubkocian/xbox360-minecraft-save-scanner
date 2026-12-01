"""End-to-end read-only open of an Xbox 360 Minecraft `.bin` world save.

Pipeline (port of LegacyEditor's `code/ConsoleParser/consoles/Xbox360BIN.cpp`):

    .bin  -> STFS container parse  -> locate `savegame.dat`
          -> extract               -> u32 (size + 8), u64 inflatedSize, LZX payload
          -> xdecompress (vendored xcompress) -> inner file listing

Nothing is written, moved or modified: the source file is opened `rb` and closed.
Terrain/chunk data is never decoded - we stop at the file table.

Upstream: zugebot/LegacyEditor tag v1.4.5 (9836221ccd3c8698cc16a5d1fc4e0bfd4b8b3364)
"""

from dataclasses import dataclass, field
from pathlib import Path

from . import listing as listing_mod
from . import stfs as stfs_mod
from . import xmem
from .reader import BIG, DataReader

SAVEGAME_HEADER_SIZE = 12
MAX_SOURCE_SIZE = 512 * 1024 * 1024


@dataclass
class OpenedSave:
    path: Path
    world_name: str
    stfs_entries: list = field(default_factory=list)
    oldest_version: int = 0
    latest_version: int = 0
    listing_endian: str = BIG
    files: list = field(default_factory=list)
    inflated_size: int = 0
    compressed_size: int = 0
    payload: bytes = b""

    @property
    def internal_filenames(self):
        return [f.file_name for f in self.files]

    def file_bytes(self, file_name: str) -> bytes:
        """Return the bytes of one internal file (requires keep_payload=True).

        Only ever used for small metadata files such as `level.dat`; region/chunk
        data is never decoded.
        """
        if not self.payload:
            raise ValueError("save was opened without keep_payload=True")
        for entry in self.files:
            if entry.file_name == file_name:
                return self.payload[entry.file_offset : entry.file_offset + entry.file_size]
        raise KeyError(file_name)


def read_source_bytes(path) -> bytes:
    """Read a source save strictly read-only."""
    with open(path, "rb") as handle:
        data = handle.read(MAX_SOURCE_SIZE + 1)
    if len(data) > MAX_SOURCE_SIZE:
        raise stfs_mod.StfsError("source save exceeds the 512 MiB safety limit")
    return data


def open_save(path, keep_payload: bool = False) -> OpenedSave:
    """Open and fully parse one `.bin` save. Raises on unparsable input.

    `keep_payload` retains the decompressed archive so individual small files
    (e.g. `level.dat`) can be inspected via `OpenedSave.file_bytes()`.
    """
    path = Path(path)
    raw = read_source_bytes(path)

    if len(raw) < SAVEGAME_HEADER_SIZE:
        raise stfs_mod.StfsError(f"file too small ({len(raw)} bytes)")

    package = stfs_mod.StfsPackage(raw)
    package.parse()

    stfs_entries = [name for name, _ in stfs_mod.iter_all_entries(package.file_listing)]

    entry = stfs_mod.find_savegame_entry(package.file_listing)
    if entry is None:
        raise stfs_mod.StfsError(
            "no `savegame.dat` entry inside the STFS container "
            f"(container held: {', '.join(stfs_entries) or 'nothing'})"
        )

    if not SAVEGAME_HEADER_SIZE <= entry.file_size <= len(raw):
        raise stfs_mod.StfsError("invalid savegame.dat entry size")
    extracted = package.extract_file(entry)
    if len(extracted) < SAVEGAME_HEADER_SIZE:
        raise stfs_mod.StfsError("extracted savegame.dat is truncated")

    reader = DataReader(extracted, BIG)
    compressed_size = reader.read_u32() - 8
    inflated_size = reader.read_u64()
    if not 0 < compressed_size <= min(
        len(extracted) - SAVEGAME_HEADER_SIZE, xmem.MAX_COMPRESSED_SIZE
    ):
        raise stfs_mod.StfsError("invalid or truncated compressed payload")
    if not 0 < inflated_size <= xmem.MAX_INFLATED_SIZE:
        raise stfs_mod.StfsError("invalid or excessive inflated size")
    payload = extracted[SAVEGAME_HEADER_SIZE : SAVEGAME_HEADER_SIZE + compressed_size]

    decompressed = xmem.xdecompress(payload, inflated_size)

    header, files, endian = listing_mod.read_listing(decompressed)

    return OpenedSave(
        path=path,
        world_name=package.metadata.display_name,
        stfs_entries=stfs_entries,
        oldest_version=header.oldest_version,
        latest_version=header.latest_version,
        listing_endian=endian,
        files=files,
        inflated_size=inflated_size,
        compressed_size=compressed_size,
        payload=decompressed if keep_payload else b"",
    )
