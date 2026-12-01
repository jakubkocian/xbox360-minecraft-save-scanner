"""Xbox 360 STFS (.bin savegame container) parser.

Direct port of LegacyEditor's `common/binfile/BINSupport.cpp` / `.hpp`.
Read-only: this module never writes to or mutates the source file.

Upstream: zugebot/LegacyEditor tag v1.4.5 (9836221ccd3c8698cc16a5d1fc4e0bfd4b8b3364)
"""

from dataclasses import dataclass, field

from .reader import BIG, LITTLE, DataReader


class StfsError(Exception):
    """Raised when a .bin file is not a parsable STFS savegame container."""


@dataclass
class StfsFileEntry:
    entry_index: int = 0
    name: str = ""
    name_len: int = 0
    flags: int = 0
    blocks_for_file: int = 0
    starting_block_num: int = 0
    path_indicator: int = 0
    file_size: int = 0
    created_timestamp: int = 0
    access_timestamp: int = 0
    file_entry_address: int = 0


@dataclass
class StfsFileListing:
    file_entries: list = field(default_factory=list)
    folder_entries: list = field(default_factory=list)
    folder: StfsFileEntry = field(default_factory=StfsFileEntry)


@dataclass
class StfsVD:
    size: int = 0
    block_separation: int = 0
    file_table_block_count: int = 0
    file_table_block_num: int = 0
    alloc_block_count: int = 0
    unallocated_block_count: int = 0


def _read_stfs_vd(reader: DataReader) -> StfsVD:
    """Port of StfsVD::readStfsVD()."""
    vd = StfsVD()
    vd.size = reader.read_u8()
    reader.read_u8()  # reserved
    vd.block_separation = reader.read_u8()
    reader.set_endian(LITTLE)
    vd.file_table_block_count = reader.read_u16()
    vd.file_table_block_num = reader.read_int24()
    reader.skip(0x14)  # hash
    reader.set_endian(BIG)
    vd.alloc_block_count = reader.read_u32()
    vd.unallocated_block_count = reader.read_u32()
    return vd


@dataclass
class BinHeader:
    header_size: int = 0
    stfs_vd: StfsVD = field(default_factory=StfsVD)
    display_name: str = ""
    content_type: int = 0


def _read_bin_header(reader: DataReader) -> BinHeader:
    """Port of BINHeader::readHeader(). Raises StfsError instead of printing."""
    header = BinHeader()
    reader.seek(0x340)
    header.header_size = reader.read_u32()

    header.content_type = reader.read_u32()
    if header.content_type != 1:
        raise StfsError(
            f".bin file is not a savegame (content type {header.content_type}, expected 1)"
        )

    reader.seek(0x3A9)
    if reader.read_u32():
        raise StfsError(".bin file is not in STFS format")

    reader.seek(0x379)
    header.stfs_vd = _read_stfs_vd(reader)

    reader.seek(0x411)
    header.display_name = reader.read_null_terminated_wstring()

    # thumbnail image is deliberately not read: not needed for player forensics
    return header


class StfsPackage:
    """Parses an STFS package and extracts embedded files. Port of StfsPackage."""

    def __init__(self, data: bytes):
        self.data = DataReader(data, BIG)
        self.metadata = BinHeader()
        self.file_listing = StfsFileListing()
        self._package_sex = 0
        self._block_step = [0, 0]
        self._first_hash_table_address = 0
        self._top_level = 0
        self._top_table_entries = []  # list of (status, next_block)
        self._tables_per_lvl = [0, 0, 0]

    # --- parsing ----------------------------------------------------------
    def parse(self) -> None:
        self.metadata = _read_bin_header(self.data)

        vd = self.metadata.stfs_vd
        self._package_sex = (~vd.block_separation) & 1

        if self._package_sex == 0:  # female
            self._block_step = [0xAB, 0x718F]
        else:  # male
            self._block_step = [0xAC, 0x723A]

        # first hash table sits immediately after the header, 4 KiB aligned
        self._first_hash_table_address = (self.metadata.header_size + 0x0FFF) & 0xFFFFF000

        abc = vd.alloc_block_count
        self._tables_per_lvl[0] = (abc // 0xAA) + (1 if abc % 0xAA != 0 else 0)
        self._tables_per_lvl[1] = (self._tables_per_lvl[0] // 0xAA) + (
            1 if (self._tables_per_lvl[0] % 0xAA != 0 and abc > 0xAA) else 0
        )
        self._tables_per_lvl[2] = (self._tables_per_lvl[1] // 0xAA) + (
            1 if (self._tables_per_lvl[1] % 0xAA != 0 and abc > 0x70E4) else 0
        )

        self._top_level = self._calculate_top_level()

        top_true_block = self._compute_level_n_backing_hash_block_number(0, self._top_level)
        base_address = (top_true_block << 0xC) + self._first_hash_table_address
        top_table_address = base_address + ((vd.block_separation & 2) << 0xB)
        self.data.seek(top_table_address)

        data_blocks_per_level = [1, 0xAA, 0x70E4]
        entry_count = abc // data_blocks_per_level[self._top_level]
        if abc > 0x70E4 and abc % 0x70E4 != 0:
            entry_count += 1
        elif abc > 0xAA and abc % 0xAA != 0:
            entry_count += 1

        self._top_table_entries = []
        for _ in range(entry_count):
            self.data.skip(0x14)  # block hash
            status = self.data.read_u8()
            next_block = self.data.read_int24()
            self._top_table_entries.append((status, next_block))

        root = StfsFileEntry(path_indicator=0xFFFF, name="Root", entry_index=0xFFFF)
        self.file_listing = StfsFileListing(folder=root)
        self._read_file_listing()

    def _calculate_top_level(self) -> int:
        abc = self.metadata.stfs_vd.alloc_block_count
        if abc <= 0xAA:
            return 0
        if abc <= 0x70E4:
            return 1
        if abc <= 0x4AF768:
            return 2
        raise StfsError("STFS: invalid number of allocated blocks")

    def _read_file_listing(self) -> None:
        """Port of StfsPackage::readFileListing()."""
        vd = self.metadata.stfs_vd
        block = vd.file_table_block_num
        flat = StfsFileListing()

        for x in range(vd.file_table_block_count):
            current_addr = self.block_to_address(block)
            self.data.seek(current_addr)

            for i in range(0x40):
                fe = StfsFileEntry()
                fe.file_entry_address = current_addr + (i * 0x40)
                fe.entry_index = (x * 0x40) + i
                fe.name = self.data.read_string(0x28)
                fe.name_len = self.data.read_u8()

                if (fe.name_len & 0x3F) == 0:
                    self.data.seek(current_addr + ((i + 1) * 0x40))
                    continue
                if not fe.name:
                    break

                self.data.set_endian(LITTLE)
                fe.blocks_for_file = self.data.read_int24()
                self.data.skip(3)
                fe.starting_block_num = self.data.read_int24()
                self.data.set_endian(BIG)
                fe.path_indicator = self.data.read_u16()
                fe.file_size = self.data.read_u32()
                fe.created_timestamp = self.data.read_u32()
                fe.access_timestamp = self.data.read_u32()

                fe.flags = fe.name_len >> 6
                fe.name_len &= 0x3F

                flat.file_entries.append(fe)

            block = self._get_block_hash_entry(block)[1]

        self._add_to_listing(flat, self.file_listing)

    def _add_to_listing(self, full: StfsFileListing, out: StfsFileListing) -> None:
        for fe in full.file_entries:
            is_directory = bool(fe.flags & 2)
            if fe.path_indicator == out.folder.entry_index:
                if not is_directory:
                    out.file_entries.append(fe)
                elif fe.entry_index != out.folder.entry_index:
                    out.folder_entries.append(StfsFileListing(folder=fe))
        for folder in out.folder_entries:
            self._add_to_listing(full, folder)

    # --- block address arithmetic ----------------------------------------
    def block_to_address(self, block_num: int) -> int:
        if block_num >= 0xFFFFFF:
            raise StfsError("STFS: block number must be less than 0xFFFFFF")
        return (
            self._compute_backing_data_block_number(block_num) << 0x0C
        ) + self._first_hash_table_address

    def _compute_backing_data_block_number(self, block_num: int) -> int:
        sex = self._package_sex
        to_return = (((block_num + 0xAA) // 0xAA) << sex) + block_num
        if block_num < 0xAA:
            return to_return
        if block_num < 0x70E4:
            return to_return + (((block_num + 0x70E4) // 0x70E4) << sex)
        return (1 << sex) + (to_return + (((block_num + 0x70E4) // 0x70E4) << sex))

    def _compute_level0_backing_hash_block_number(self, block_num: int) -> int:
        if block_num < 0xAA:
            return 0
        sex = self._package_sex
        num = (block_num // 0xAA) * self._block_step[0]
        num += ((block_num // 0x70E4) + 1) << sex
        if block_num // 0x70E4 == 0:
            return num
        return num + (1 << sex)

    def _compute_level1_backing_hash_block_number(self, block_num: int) -> int:
        if block_num < 0x70E4:
            return self._block_step[0]
        return (1 << self._package_sex) + (block_num // 0x70E4) * self._block_step[1]

    def _compute_level2_backing_hash_block_number(self) -> int:
        return self._block_step[1]

    def _compute_level_n_backing_hash_block_number(self, block_num: int, level: int) -> int:
        if level == 0:
            return self._compute_level0_backing_hash_block_number(block_num)
        if level == 1:
            return self._compute_level1_backing_hash_block_number(block_num)
        if level == 2:
            return self._compute_level2_backing_hash_block_number()
        raise StfsError("STFS: invalid level")

    def _get_hash_address_of_block(self, block_num: int) -> int:
        vd = self.metadata.stfs_vd
        if block_num >= vd.alloc_block_count:
            raise StfsError("STFS: reference to illegal block number")

        hash_addr = (
            self._compute_level0_backing_hash_block_number(block_num) << 0xC
        ) + self._first_hash_table_address
        hash_addr += (block_num % 0xAA) * 0x18

        if self._top_level == 0:
            hash_addr += (vd.block_separation & 2) << 0xB
        elif self._top_level == 1:
            hash_addr += (self._top_table_entries[block_num // 0xAA][0] & 0x40) << 6
        elif self._top_level == 2:
            level1_off = (self._top_table_entries[block_num // 0x70E4][0] & 0x40) << 6
            pos = (
                (self._compute_level1_backing_hash_block_number(block_num) << 0xC)
                + self._first_hash_table_address
                + level1_off
            ) + ((block_num % 0xAA) * 0x18)
            self.data.seek(pos + 0x14)
            hash_addr += (self.data.read_u8() & 0x40) << 6
        return hash_addr

    def _get_block_hash_entry(self, block_num: int):
        """Returns (status, next_block). Port of getBlockHashEntry()."""
        if block_num >= self.metadata.stfs_vd.alloc_block_count:
            raise StfsError("STFS: reference to illegal block number")
        self.data.seek(self._get_hash_address_of_block(block_num))
        self.data.skip(0x14)
        status = self.data.read_u8()
        next_block = self.data.read_int24()
        return status, next_block

    def _get_hash_table_skip_size(self, table_address: int) -> int:
        true_block_number = (table_address - self._first_hash_table_address) >> 0xC
        sex = self._package_sex

        if true_block_number == 0:
            return 0x1000 << sex
        if true_block_number == self._block_step[1]:
            return 0x3000 << sex
        if true_block_number > self._block_step[1]:
            true_block_number -= self._block_step[1] + (1 << sex)
        if true_block_number == self._block_step[0] or true_block_number % self._block_step[1] == 0:
            return 0x2000 << sex
        return 0x1000 << sex

    # --- extraction -------------------------------------------------------
    def extract_file(self, entry: StfsFileEntry) -> bytes:
        """Port of StfsPackage::extractFile(). Returns the file's bytes."""
        file_size = entry.file_size
        if file_size == 0:
            return b""

        out = bytearray()

        if entry.flags & 1:
            # blocks are consecutive
            start_address = self.block_to_address(entry.starting_block_num)
            self.data.seek(start_address)

            block_count = (
                self._compute_level0_backing_hash_block_number(entry.starting_block_num)
                + self._block_step[0]
            ) - ((start_address - self._first_hash_table_address) >> 0xC)

            if entry.blocks_for_file <= block_count:
                return bytes(self.data.read_bytes(entry.file_size))

            out += self.data.read_bytes(block_count << 0xC)

            temp_size = entry.file_size - (block_count << 0xC)
            while temp_size >= 0xAA000:
                pos = self.data.tell()
                self.data.seek(pos + self._get_hash_table_skip_size(pos))
                out += self.data.read_bytes(0xAA000)
                temp_size -= 0xAA000
                block_count += 0xAA

            if temp_size != 0:
                pos = self.data.tell()
                self.data.seek(pos + self._get_hash_table_skip_size(pos))
                out += self.data.read_bytes(temp_size)
        else:
            # walk the block chain
            full_reads = file_size // 0x1000
            remainder = file_size - (full_reads * 0x1000)
            block = entry.starting_block_num

            for _ in range(full_reads):
                out += self._extract_block(block, 0x1000)
                block = self._get_block_hash_entry(block)[1]

            if remainder != 0:
                out += self._extract_block(block, remainder)

        return bytes(out)

    def _extract_block(self, block_num: int, length: int) -> bytes:
        if block_num >= self.metadata.stfs_vd.alloc_block_count:
            raise StfsError("STFS: reference to illegal block number")
        if length > 0x1000:
            raise StfsError("STFS: length cannot be greater than 0x1000")
        self.data.seek(self.block_to_address(block_num))
        return self.data.read_bytes(length)


def iter_all_entries(listing: StfsFileListing, prefix: str = ""):
    """Yield (path, entry) for every file in the STFS listing, recursively."""
    for fe in listing.file_entries:
        yield prefix + fe.name, fe
    for folder in listing.folder_entries:
        yield from iter_all_entries(folder, prefix + folder.folder.name + "/")


def find_savegame_entry(listing: StfsFileListing):
    """Port of findSavegameFileEntry(): locate `savegame.dat` anywhere in the listing."""
    for fe in listing.file_entries:
        if fe.name == "savegame.dat":
            return fe
    for folder in listing.folder_entries:
        found = find_savegame_entry(folder)
        if found is not None:
            return found
    return None
