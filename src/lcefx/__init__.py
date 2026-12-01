"""Read-only forensic reader for Minecraft: Xbox 360 Edition `.bin` world saves.

Built around the upstream LegacyEditor project:
    https://github.com/zugebot/LegacyEditor
    tag       v1.4.5
    commit    9836221ccd3c8698cc16a5d1fc4e0bfd4b8b3364
    submodule include/lce @ a6b147ad0504284e3cb82a909fb8f58d9e45a9a0

The LZX/XMemDecompress step is not reimplemented; it binds to the prebuilt
`xcompress` library shipped inside that checkout. The STFS container and inner
file-listing parsers are direct ports of LegacyEditor's own source.
"""

PARSER_VERSION = "lcefx-1.0.0+LegacyEditor-v1.4.5"
UPSTREAM_TAG = "v1.4.5"
UPSTREAM_COMMIT = "9836221ccd3c8698cc16a5d1fc4e0bfd4b8b3364"
UPSTREAM_SUBMODULE_LCE_COMMIT = "a6b147ad0504284e3cb82a909fb8f58d9e45a9a0"
UPSTREAM_URL = "https://github.com/zugebot/LegacyEditor"
