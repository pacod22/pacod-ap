"""Read an APK's identity straight from its compiled ``AndroidManifest.xml``.

An APK is a zip; its manifest is Android *binary* XML (AXML), not text. We need
four values from it — ``package``, ``versionCode``, ``versionName`` and
``uses-sdk/minSdkVersion`` — so that the admin never types a version by hand and
cannot label a build wrongly. A full parser (androguard, pyaxmlparser) is a heavy
dependency for that; the format subset we touch is small and stable:

    RES_XML_TYPE file header
      RES_STRING_POOL_TYPE         every string in the file (UTF-8 or UTF-16)
      RES_XML_RESOURCE_MAP_TYPE    string index → android attribute resource id
      RES_XML_START_ELEMENT_TYPE … one per element, with typed attributes

Android attributes are matched by **resource id** through the resource map, the
way the platform itself reads them — the attribute *name* string is only a
fallback (an obfuscating build tool may rename it). Checked against
``aapt2 dump badging`` (tests/fixtures/apk/build.sh).
"""

from __future__ import annotations

import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path

_RES_XML_TYPE = 0x0003
_RES_STRING_POOL_TYPE = 0x0001
_RES_XML_RESOURCE_MAP_TYPE = 0x0180
_RES_XML_START_ELEMENT_TYPE = 0x0102

_UTF8_FLAG = 0x100

_TYPE_REFERENCE = 0x01
_TYPE_STRING = 0x03
_TYPE_INT_DEC = 0x10
_TYPE_INT_HEX = 0x11

_ATTR_VERSION_CODE = 0x0101021B
_ATTR_VERSION_NAME = 0x0101021C
_ATTR_MIN_SDK = 0x0101020C

_NO_INDEX = 0xFFFFFFFF


class ApkError(ValueError):
    """The file is not an APK we can read. The message is safe to show an admin."""


@dataclass(frozen=True)
class ApkInfo:
    package_name: str
    version_code: int
    version_name: str
    min_sdk: int | None


def read_apk_info(path: Path) -> ApkInfo:
    """Identity of the APK at ``path``. Raises ``ApkError`` for anything that is
    not a well-formed APK (not a zip, no manifest, no ``classes.dex``, garbled AXML)."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            if "AndroidManifest.xml" not in names:
                raise ApkError("Not an APK: AndroidManifest.xml is missing.")
            if "classes.dex" not in names:
                raise ApkError("Not an APK: classes.dex is missing.")
            manifest = zf.read("AndroidManifest.xml")
    except zipfile.BadZipFile as e:
        raise ApkError("Not an APK: the file is not a zip archive.") from e
    return parse_manifest(manifest)


def parse_manifest(data: bytes) -> ApkInfo:
    try:
        return _parse(data)
    except ApkError:
        raise
    except (struct.error, IndexError, UnicodeDecodeError) as e:
        raise ApkError("Not an APK: the manifest could not be decoded.") from e


def _parse(data: bytes) -> ApkInfo:
    file_type, file_header = struct.unpack_from("<HH", data, 0)
    if file_type != _RES_XML_TYPE:
        raise ApkError("Not an APK: the manifest is not compiled Android XML.")

    strings: list[str] = []
    resource_ids: list[int] = []
    package: str | None = None
    version_code: int | None = None
    version_name: str | None = None
    min_sdk: int | None = None

    pos = file_header
    end = len(data)
    while pos + 8 <= end:
        chunk_type, header_size, chunk_size = struct.unpack_from("<HHI", data, pos)
        if chunk_size < 8 or pos + chunk_size > end:
            raise ApkError("Not an APK: the manifest is truncated.")
        if chunk_type == _RES_STRING_POOL_TYPE:
            strings = _string_pool(data, pos)
        elif chunk_type == _RES_XML_RESOURCE_MAP_TYPE:
            count = (chunk_size - header_size) // 4
            resource_ids = list(struct.unpack_from(f"<{count}I", data, pos + header_size))
        elif chunk_type == _RES_XML_START_ELEMENT_TYPE:
            element, attrs = _start_element(data, pos, header_size, strings, resource_ids)
            if element == "manifest":
                package = _as_str(attrs.get("package"))
                version_code = _as_int(attrs.get(_ATTR_VERSION_CODE))
                version_name = _as_str(attrs.get(_ATTR_VERSION_NAME))
            elif element == "uses-sdk":
                min_sdk = _as_int(attrs.get(_ATTR_MIN_SDK))
        pos += chunk_size

    if not package:
        raise ApkError("Not an APK: the manifest has no package name.")
    if version_code is None:
        raise ApkError("Not an APK: the manifest has no versionCode.")
    # A resource-reference versionName (@string/…) cannot be resolved without
    # resources.arsc. AGP always writes a literal, so the fallback is theoretical.
    return ApkInfo(
        package_name=package,
        version_code=version_code,
        version_name=version_name or str(version_code),
        min_sdk=min_sdk,
    )


def _string_pool(data: bytes, start: int) -> list[str]:
    (_, header_size, _, count, _style_count, flags, strings_start, _) = struct.unpack_from(
        "<HHIIIIII", data, start
    )
    offsets = struct.unpack_from(f"<{count}I", data, start + header_size)
    base = start + strings_start
    utf8 = bool(flags & _UTF8_FLAG)
    return [
        _utf8_string(data, base + o) if utf8 else _utf16_string(data, base + o) for o in offsets
    ]


def _utf8_string(data: bytes, pos: int) -> str:
    # Two varint-ish lengths: UTF-16 length (unused) then the UTF-8 byte length.
    _, pos = _len8(data, pos)
    n, pos = _len8(data, pos)
    return data[pos : pos + n].decode("utf-8")


def _len8(data: bytes, pos: int) -> tuple[int, int]:
    b0 = data[pos]
    if b0 & 0x80:
        return ((b0 & 0x7F) << 8) | data[pos + 1], pos + 2
    return b0, pos + 1


def _utf16_string(data: bytes, pos: int) -> str:
    (n,) = struct.unpack_from("<H", data, pos)
    pos += 2
    if n & 0x8000:
        (lo,) = struct.unpack_from("<H", data, pos)
        n = ((n & 0x7FFF) << 16) | lo
        pos += 2
    return data[pos : pos + n * 2].decode("utf-16-le")


def _start_element(
    data: bytes, pos: int, header_size: int, strings: list[str], resource_ids: list[int]
) -> tuple[str, dict[int | str, tuple[int, int, str | None]]]:
    """Element name plus its attributes, keyed by resource id when the attribute
    has one (android:*) and by name otherwise (``package``)."""
    ext = pos + header_size
    _ns, name_idx, attr_start, attr_size, attr_count = struct.unpack_from("<IIHHH", data, ext)
    element = strings[name_idx] if name_idx < len(strings) else ""
    attrs: dict[int | str, tuple[int, int, str | None]] = {}
    for i in range(attr_count):
        a = ext + attr_start + i * attr_size
        _ans, aname, raw, _size, _res0, dtype, value = struct.unpack_from("<IIIHBBI", data, a)
        raw_str = strings[raw] if raw != _NO_INDEX and raw < len(strings) else None
        if dtype == _TYPE_STRING and value < len(strings):
            raw_str = strings[value]
        key: int | str
        if aname < len(resource_ids) and resource_ids[aname]:
            key = resource_ids[aname]
        else:
            key = strings[aname] if aname < len(strings) else ""
        attrs[key] = (dtype, value, raw_str)
    return element, attrs


def _as_int(attr: tuple[int, int, str | None] | None) -> int | None:
    if attr is None:
        return None
    dtype, value, raw = attr
    if dtype in (_TYPE_INT_DEC, _TYPE_INT_HEX):
        return value
    if raw is not None and raw.isdigit():
        return int(raw)
    return None  # a codename minSdk ("VanillaIceCream") or an unresolved reference


def _as_str(attr: tuple[int, int, str | None] | None) -> str | None:
    if attr is None:
        return None
    dtype, value, raw = attr
    if dtype == _TYPE_REFERENCE:
        return None
    if raw is not None:
        return raw
    if dtype in (_TYPE_INT_DEC, _TYPE_INT_HEX):
        return str(value)
    return None
