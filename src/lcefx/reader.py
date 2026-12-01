"""Minimal big/little-endian binary reader.

Port of the subset of LegacyEditor's `common/data/DataReader.{hpp,cpp}` that the
forensic scanner needs. Semantics (including the quirky `readWAsString`) are kept
faithful to upstream so that our parse matches LegacyEditor's parse.

Upstream: zugebot/LegacyEditor tag v1.4.5 (9836221ccd3c8698cc16a5d1fc4e0bfd4b8b3364)
"""

BIG = "big"
LITTLE = "little"


class DataReader:
    """Cursor over an immutable bytes buffer. Defaults to big-endian, as upstream does."""

    def __init__(self, data: bytes, endian: str = BIG):
        self._data = data
        self._pos = 0
        self._end = endian

    # --- navigation -------------------------------------------------------
    @property
    def size(self) -> int:
        return len(self._data)

    def tell(self) -> int:
        return self._pos

    def seek(self, pos: int) -> None:
        self._pos = pos

    def skip(self, n: int) -> None:
        self._pos += n

    def set_endian(self, endian: str) -> None:
        self._end = endian

    def can_read(self, n: int) -> bool:
        return self._pos + n <= len(self._data)

    # --- primitives -------------------------------------------------------
    def _take(self, n: int) -> bytes:
        if self._pos + n > len(self._data):
            raise EOFError(
                f"read of {n} bytes at offset {self._pos} exceeds buffer of {len(self._data)}"
            )
        chunk = self._data[self._pos : self._pos + n]
        self._pos += n
        return chunk

    def read_u8(self) -> int:
        return self._take(1)[0]

    def read_u16(self) -> int:
        return int.from_bytes(self._take(2), self._end)

    def read_u32(self) -> int:
        return int.from_bytes(self._take(4), self._end)

    def read_u64(self) -> int:
        return int.from_bytes(self._take(8), self._end)

    def read_int24(self) -> int:
        """3-byte integer. Mirrors DataReader::readInt24()."""
        b = self._take(3)
        if self._end == LITTLE:
            return (b[2] << 16) | (b[1] << 8) | b[0]
        return (b[0] << 16) | (b[1] << 8) | b[2]

    def read_bytes(self, n: int) -> bytes:
        return self._take(n)

    # --- strings ----------------------------------------------------------
    def read_string(self, length: int) -> str:
        """Fixed-width byte field truncated at the first NUL. Mirrors readString()."""
        raw = self._take(length)
        nul = raw.find(b"\x00")
        if nul >= 0:
            raw = raw[:nul]
        return raw.decode("utf-8", errors="replace")

    def read_null_terminated_wstring(self) -> str:
        """UTF-16 string terminated by a 0x0000 code unit. Mirrors readNullTerminatedWString()."""
        out = []
        while True:
            if not self.can_read(2):
                break
            unit = self.read_u16()
            if unit == 0:
                break
            out.append(unit)
        return "".join(chr(u) for u in out)

    def read_w_as_string(self, length: int) -> str:
        """Fixed-width UTF-16 field of `length` code units, decoded as upstream does.

        Faithful port of DataReader::readWAsString(). Upstream keeps only the low
        byte of each UTF-16 code unit; a low byte of 0x01 is an escape that consumes
        two further code units, and a low byte of 0x00 terminates the string (with
        the remainder of the fixed field skipped).

        We additionally surface the *full* code unit when the high byte is non-zero,
        so genuinely non-ASCII names are not silently mangled the way upstream's
        low-byte truncation would mangle them.
        """
        start = self._pos
        out = []
        consumed = 0
        while consumed < length:
            if not self.can_read(2):
                break
            unit = self.read_u16()
            consumed += 1
            low = unit & 0xFF
            if low == 0x01:
                # escape: skip two further code units
                self.skip(4)
                consumed += 2
                continue
            if low == 0x00:
                break
            out.append(unit if (unit >> 8) else low)
        # always leave the cursor at the end of the fixed-width field
        self._pos = start + length * 2
        return "".join(chr(c) for c in out)
