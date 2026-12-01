"""Minimal read-only big-endian NBT parser.

Scope is deliberately tiny: it exists only to inspect `level.dat`, which on
Legacy Console Edition is *uncompressed* big-endian NBT. It is used to detect a
host player record embedded in the level (the `Data.Player` compound) and to read
`Data.LevelName`. No chunk/region NBT is ever parsed.
"""

import struct

TAG_END = 0
TAG_BYTE = 1
TAG_SHORT = 2
TAG_INT = 3
TAG_LONG = 4
TAG_FLOAT = 5
TAG_DOUBLE = 6
TAG_BYTE_ARRAY = 7
TAG_STRING = 8
TAG_LIST = 9
TAG_COMPOUND = 10
TAG_INT_ARRAY = 11
TAG_LONG_ARRAY = 12


class NbtError(Exception):
    """Raised when a buffer is not parsable as NBT."""


class _Cursor:
    __slots__ = ("data", "pos")

    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def take(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise NbtError(f"NBT read past end of buffer at {self.pos}")
        chunk = self.data[self.pos : self.pos + n]
        self.pos += n
        return chunk

    def u1(self) -> int:
        return self.take(1)[0]

    def i2(self) -> int:
        return struct.unpack(">h", self.take(2))[0]

    def u2(self) -> int:
        return struct.unpack(">H", self.take(2))[0]

    def i4(self) -> int:
        return struct.unpack(">i", self.take(4))[0]

    def i8(self) -> int:
        return struct.unpack(">q", self.take(8))[0]

    def f4(self) -> float:
        return struct.unpack(">f", self.take(4))[0]

    def f8(self) -> float:
        return struct.unpack(">d", self.take(8))[0]

    def string(self) -> str:
        length = self.u2()
        return self.take(length).decode("utf-8", errors="replace")


def _read_payload(cur: _Cursor, tag_type: int):
    if tag_type == TAG_BYTE:
        return cur.u1()
    if tag_type == TAG_SHORT:
        return cur.i2()
    if tag_type == TAG_INT:
        return cur.i4()
    if tag_type == TAG_LONG:
        return cur.i8()
    if tag_type == TAG_FLOAT:
        return cur.f4()
    if tag_type == TAG_DOUBLE:
        return cur.f8()
    if tag_type == TAG_BYTE_ARRAY:
        return cur.take(max(cur.i4(), 0))
    if tag_type == TAG_STRING:
        return cur.string()
    if tag_type == TAG_LIST:
        item_type = cur.u1()
        count = cur.i4()
        if count <= 0:
            return []
        return [_read_payload(cur, item_type) for _ in range(count)]
    if tag_type == TAG_COMPOUND:
        out = {}
        while True:
            child_type = cur.u1()
            if child_type == TAG_END:
                break
            name = cur.string()
            out[name] = _read_payload(cur, child_type)
        return out
    if tag_type == TAG_INT_ARRAY:
        count = max(cur.i4(), 0)
        return list(struct.unpack(f">{count}i", cur.take(4 * count)))
    if tag_type == TAG_LONG_ARRAY:
        count = max(cur.i4(), 0)
        return list(struct.unpack(f">{count}q", cur.take(8 * count)))
    raise NbtError(f"unknown NBT tag type {tag_type}")


def parse(data: bytes):
    """Parse an uncompressed big-endian NBT buffer. Returns (root_name, value)."""
    if not data:
        raise NbtError("empty buffer")
    cur = _Cursor(data)
    tag_type = cur.u1()
    if tag_type != TAG_COMPOUND:
        raise NbtError(f"expected a root TAG_Compound, got tag type {tag_type}")
    root_name = cur.string()
    return root_name, _read_payload(cur, TAG_COMPOUND)


def level_data(level_dat_bytes: bytes) -> dict:
    """Return the `Data` compound of a parsed level.dat (or the root if absent)."""
    _, root = parse(level_dat_bytes)
    if isinstance(root, dict) and isinstance(root.get("Data"), dict):
        return root["Data"]
    return root if isinstance(root, dict) else {}
