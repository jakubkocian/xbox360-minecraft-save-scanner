"""Legacy Console Edition inner save "file listing" parser.

Direct port of LegacyEditor's `code/SaveFile/fileListing.cpp` (read path only).
The decompressed savegame payload is a flat archive: a 12-byte header, a data
region, then a fixed-size footer table of file entries.

    header  : u32 indexOffset | u32 fileCount | u16 oldestVersion | u16 latestVersion
    entry   : 64 UTF-16 chars name | u32 fileSize | u32 fileOffset | [u64 timestamp if v>1]

For latestVersion <= 1 the "fileCount" field actually stores a byte size and each
entry is 136 bytes; for v >= 2 it is a true count and entries are 144 bytes.

Upstream: zugebot/LegacyEditor tag v1.4.5 (9836221ccd3c8698cc16a5d1fc4e0bfd4b8b3364)
"""

from dataclasses import dataclass

from .reader import BIG, LITTLE, DataReader

FILELISTING_HEADER_SIZE = 12
WSTRING_SIZE = 64
MAX_FILE_COUNT = 32768
MAX_VERSION = 13


class ListingError(Exception):
    """Raised when the decompressed payload is not a valid LCE file listing."""


@dataclass
class ListingFile:
    file_name: str
    file_size: int
    file_offset: int
    timestamp: int


@dataclass
class ListingHeader:
    index_offset: int
    file_count: int
    oldest_version: int
    latest_version: int
    footer_entry_size: int


def read_header(reader: DataReader) -> ListingHeader:
    """Port of ListingHeader::ListingHeader()."""
    reader.seek(0)
    index_offset = reader.read_u32()
    file_count = reader.read_u32()
    oldest_version = reader.read_u16()
    latest_version = reader.read_u16()

    footer_entry_size = 144
    if latest_version <= 1:
        footer_entry_size = 136
        file_count //= 136

    return ListingHeader(
        index_offset=index_offset,
        file_count=file_count,
        oldest_version=oldest_version,
        latest_version=latest_version,
        footer_entry_size=footer_entry_size,
    )


def is_valid(reader: DataReader) -> bool:
    """Port of FileListing::isValid(). Used to probe endianness."""
    saved = reader.tell()

    def restore(result: bool) -> bool:
        reader.seek(saved)
        return result

    reader.seek(0)
    if reader.size < FILELISTING_HEADER_SIZE:
        return restore(False)

    try:
        index_offset_raw = reader.read_u32()
        raw_file_count_field = reader.read_u32()
        oldest_version = reader.read_u16()
        latest_version = reader.read_u16()
    except EOFError:
        return restore(False)

    if oldest_version > MAX_VERSION or latest_version > MAX_VERSION or latest_version < oldest_version:
        return restore(False)

    is_old = latest_version <= 1
    footer_entry_size = 136 if is_old else 144

    if is_old:
        if raw_file_count_field == 0 or (raw_file_count_field % 136) != 0:
            return restore(False)
        normalized_count = raw_file_count_field // 136
    else:
        normalized_count = raw_file_count_field

    if normalized_count > MAX_FILE_COUNT:
        return restore(False)

    buf_size = reader.size
    footer_bytes = normalized_count * footer_entry_size

    if index_offset_raw < FILELISTING_HEADER_SIZE or index_offset_raw > buf_size:
        return restore(False)
    if index_offset_raw + footer_bytes > buf_size:
        return restore(False)
    if normalized_count == 0 and index_offset_raw != FILELISTING_HEADER_SIZE:
        return restore(False)

    name_bytes = WSTRING_SIZE * 2
    remaining_after_name = footer_entry_size - name_bytes

    for i in range(normalized_count):
        entry_pos = index_offset_raw + i * footer_entry_size
        if entry_pos + footer_entry_size > buf_size:
            return restore(False)

        reader.seek(entry_pos)
        if not reader.can_read(name_bytes):
            return restore(False)
        reader.seek(reader.tell() + name_bytes)
        if not reader.can_read(remaining_after_name):
            return restore(False)

        file_size = reader.read_u32()
        file_offset = reader.read_u32()
        if not is_old:
            reader.read_u64()

        if file_offset < FILELISTING_HEADER_SIZE or file_offset >= index_offset_raw:
            return restore(False)
        file_end = file_offset + file_size
        if file_end > index_offset_raw or file_end > buf_size:
            return restore(False)

    return restore(True)


def detect_endian(payload: bytes):
    """Probe big- then little-endian, exactly as FileListing::readListing() does.

    Returns the endianness string, or None if neither interpretation validates.
    """
    reader = DataReader(payload, BIG)
    if is_valid(reader):
        return BIG
    reader.set_endian(LITTLE)
    if is_valid(reader):
        return LITTLE
    return None


def read_listing(payload: bytes):
    """Parse the decompressed savegame payload.

    Returns (ListingHeader, [ListingFile], endian). Only the file table is read;
    file *contents* are located but never decoded, so no terrain conversion occurs.
    """
    endian = detect_endian(payload)
    if endian is None:
        raise ListingError("payload is not a valid LCE file listing in either endianness")

    reader = DataReader(payload, endian)
    header = read_header(reader)

    files = []
    for index in range(header.file_count):
        reader.seek(header.index_offset + index * header.footer_entry_size)
        name = reader.read_w_as_string(WSTRING_SIZE)
        file_size = reader.read_u32()
        file_offset = reader.read_u32()
        timestamp = reader.read_u64() if header.latest_version > 1 else 0
        files.append(
            ListingFile(
                file_name=name,
                file_size=file_size,
                file_offset=file_offset,
                timestamp=timestamp,
            )
        )

    return header, files, endian
