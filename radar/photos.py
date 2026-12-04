"""Private JPEG thumbnails imported with the user's explicit permission."""
import base64
import binascii
import re

MAX_PHOTO_BYTES = 150 * 1024
_PREFIX = "data:image/jpeg;base64,"
_SCAN_END = re.compile(b"\xff[^\xff\x00\xd0-\xd7]")


def read_photo(payload: dict) -> bytes | None:
    data = payload.get("photoData")
    if data is None or data == "":
        return None
    if payload.get("photoAuthorized") is not True:
        raise ValueError("Confirme que tu peux utiliser cette photo.")
    if not isinstance(data, str) or not data.startswith(_PREFIX) or len(data) > len(_PREFIX) + MAX_PHOTO_BYTES * 4 // 3:
        raise ValueError("Utilise une miniature JPEG de 150 Kio maximum.")
    try:
        raw = base64.b64decode(data[len(_PREFIX):], validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("Encodage de la miniature JPEG incorrect.") from None
    return _thumbnail(raw)


def _thumbnail(data: bytes) -> bytes:
    """Keep JPEG frame, tables and compressed scans. Drop EXIF/GPS, comments and profiles."""
    invalid = ValueError("Miniature JPEG invalide ou trop grande.")
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        raise invalid
    output = bytearray(data[:2])
    offset = 2
    width = scans = 0
    while offset < len(data):
        if data[offset] != 255:
            raise invalid
        while offset < len(data) and data[offset] == 255:
            offset += 1
        if offset >= len(data):
            raise invalid
        marker = data[offset]
        offset += 1
        if marker == 0xD9:
            if scans and width and offset == len(data):
                return bytes(output) + b"\xff\xd9"
            raise invalid
        size = int.from_bytes(data[offset:offset+2], "big")
        end = offset + size
        if size < 2 or end > len(data):
            raise invalid
        if 0xE0 <= marker <= 0xEF or marker == 0xFE:
            offset = end
            continue
        if marker not in (0xC0, 0xC2, 0xC4, 0xDB, 0xDD, 0xDA):
            raise invalid
        segment = data[offset:end]
        if marker in (0xC0, 0xC2):
            height = int.from_bytes(segment[3:5], "big")
            width = int.from_bytes(segment[5:7], "big")
            if len(segment) < 11 or not (1 <= width <= 4096 and 1 <= height <= 4096):
                raise invalid
        output.extend(bytes((255, marker)) + segment)
        offset = end
        if marker == 0xDA:
            next_marker = _SCAN_END.search(data, offset)
            if not width or next_marker is None:
                raise invalid
            output.extend(data[offset:next_marker.start()])
            offset = next_marker.start()
            scans += 1
    raise invalid
