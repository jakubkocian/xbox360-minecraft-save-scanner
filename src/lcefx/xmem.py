"""Xbox 360 XMemDecompress (LZX) binding.

This deliberately does NOT reimplement LZX. It binds, via ctypes, to the prebuilt
`xcompress` shared library that ships inside the upstream LegacyEditor checkout at
`vendor/LegacyEditor/include/xcompress/`, which is the same binary LegacyEditor
itself links against (see include/xcompress/CMakeLists.txt).

Exported symbol (include/xcompress/include/xdecompress.h):
    int xdecompress(uint8_t *dst, uint32_t *dst_len, uint8_t *src, uint32_t src_len);

Upstream: zugebot/LegacyEditor tag v1.4.5 (9836221ccd3c8698cc16a5d1fc4e0bfd4b8b3364)
"""

import ctypes
import hashlib
import sys
from pathlib import Path

_VENDOR_XCOMPRESS = (
    Path(__file__).resolve().parents[2] / "vendor" / "LegacyEditor" / "include" / "xcompress"
)

# Only the documented Windows x64 binary is supported and pinned.
_DLL_RELATIVE_PATH = "bin/MSVC/xcompress.dll"
_DLL_SHA256 = "82056761ccfd790c68dd534c04c7a07d16f96c23688f281246c6541f7f76d8a1"
_DLL_SIZE = 44032
MAX_INFLATED_SIZE = 512 * 1024 * 1024
MAX_COMPRESSED_SIZE = 512 * 1024 * 1024


class XMemError(Exception):
    """Raised when LZX decompression fails or the library cannot be loaded."""


_lib = None
_lib_path = None


def library_path() -> str:
    """Path of the loaded xcompress shared library (for provenance reporting)."""
    if _lib_path is None:
        load_library()
    return str(_lib_path)


def verify_library(path):
    """Reject missing, substituted or modified DLLs before loading native code."""
    try:
        with Path(path).open("rb") as handle:
            data = handle.read(_DLL_SIZE + 1)
    except OSError as exc:
        raise XMemError(f"cannot read pinned xcompress DLL: {exc}") from exc
    if len(data) != _DLL_SIZE or hashlib.sha256(data).hexdigest() != _DLL_SHA256:
        raise XMemError("xcompress DLL integrity check failed; run setup.ps1 -Force")


def load_library():
    """Load and memoize the vendored xcompress shared library."""
    global _lib, _lib_path
    if _lib is not None:
        return _lib

    if sys.platform != "win32" or ctypes.sizeof(ctypes.c_void_p) != 8:
        raise XMemError("the pinned xcompress DLL requires Windows x64 Python")
    candidate = _VENDOR_XCOMPRESS / _DLL_RELATIVE_PATH
    verify_library(candidate)
    try:
        lib = ctypes.CDLL(str(candidate))
    except OSError as exc:  # pragma: no cover - platform specific
        raise XMemError(f"could not load pinned xcompress DLL: {exc}") from exc
    lib.xdecompress.restype = ctypes.c_int
    lib.xdecompress.argtypes = [
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_uint32,
    ]
    _lib = lib
    _lib_path = candidate
    return _lib


def xdecompress(src: bytes, inflated_size: int) -> bytes:
    """Decompress Xbox 360 LZX data.

    Args:
        src: the compressed byte stream.
        inflated_size: expected decompressed size, from the savegame.dat header.

    Returns:
        Exactly `inflated_size` bytes of decompressed data (truncated to the size
        the library reports, which may legitimately be smaller on the final block).
    """
    if not 0 < inflated_size <= MAX_INFLATED_SIZE:
        raise XMemError(f"invalid or excessive inflated size {inflated_size}")
    if not 0 < len(src) <= MAX_COMPRESSED_SIZE:
        raise XMemError(f"invalid or excessive compressed size {len(src)}")

    lib = load_library()
    dst = (ctypes.c_uint8 * inflated_size)()
    dst_len = ctypes.c_uint32(inflated_size)
    src_buf = (ctypes.c_uint8 * len(src)).from_buffer_copy(src)

    rc = lib.xdecompress(dst, ctypes.byref(dst_len), src_buf, ctypes.c_uint32(len(src)))
    if rc != 0:
        raise XMemError(f"xdecompress failed with code {rc}")

    if not 0 < dst_len.value <= inflated_size:
        raise XMemError(f"invalid decompressor output size {dst_len.value}")
    return bytes(memoryview(dst)[: dst_len.value])
