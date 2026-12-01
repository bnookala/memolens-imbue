"""What a photo or video says about itself: when it was taken, where, and its overall colour.

A phone writes the day and the spot into every photo and video it takes. Reading them is what lets a memory
know its own dates and places without anyone typing them in. All of it is best effort: a file that says
nothing, or says it in a way this does not read, simply yields nothing.
"""

import colorsys
import re
from pathlib import Path
from typing import Final

from imbue.imbue_common.frozen_model import FrozenModel
from PIL import Image
from pydantic import Field

EXIF_IFD: Final[int] = 0x8769
GPS_IFD: Final[int] = 0x8825
TAG_TAKEN: Final[int] = 36867
TAG_CHANGED: Final[int] = 306
# How much of a video is searched for what the phone wrote about it; that sits at one end of the file or the other.
VIDEO_SCAN_BYTES: Final[int] = 4 * 1024 * 1024
_VIDEO_TAKEN: Final[re.Pattern[bytes]] = re.compile(rb"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})[+-]\d{2}:?\d{2}")
_VIDEO_SPOT: Final[re.Pattern[bytes]] = re.compile(rb"([+-]\d{2}\.\d{3,})([+-]\d{3}\.\d{3,})")


class Facts(FrozenModel):
    """What one photo or video says about itself."""

    taken_at: str | None = Field(default=None, description="When it was taken, as local YYYY-MM-DDTHH:MM:SS")
    lat: float | None = Field(default=None, description="The latitude it was taken at")
    lon: float | None = Field(default=None, description="The longitude it was taken at")
    tint: str | None = Field(default=None, description="Its overall colour, as #rrggbb")


def _is_real_day(year: int, month: int, day: int) -> bool:
    return 1900 < year < 2200 and 1 <= month <= 12 and 1 <= day <= 31


def _taken_at(value: object) -> str | None:
    """EXIF writes a moment as 'YYYY:MM:DD HH:MM:SS'."""
    found = re.fullmatch(r"(\d{4})[:\-](\d{2})[:\-](\d{2})[ T](\d{2}):(\d{2}):(\d{2}).*", str(value).strip()) if value else None
    if found is None:
        return None
    year, month, day, hour, minute, second = (int(part) for part in found.groups())
    if not _is_real_day(year, month, day):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}"


def _degrees(parts: object, direction: object) -> float | None:
    """EXIF writes a coordinate as degrees, minutes and seconds, with the hemisphere beside it."""
    if not isinstance(parts, tuple | list) or len(parts) != 3:
        return None
    try:
        degrees = float(parts[0]) + float(parts[1]) / 60 + float(parts[2]) / 3600
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if str(direction).strip().upper() in ("S", "W"):
        degrees = -degrees
    return degrees


def _spot(lat: float | None, lon: float | None) -> tuple[float | None, float | None]:
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None, None
    return round(lat, 5), round(lon, 5)


def tint_of(picture: Image.Image) -> str:
    """The picture's overall colour, brightened into a wash a page can wear: every pixel averaged into one, then
    made lighter and more itself, since a plain average of a photo is nearly always a muddy brown."""
    pixel = picture.convert("RGB").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    red, green, blue = pixel if isinstance(pixel, tuple) else (128, 128, 128)
    hue, saturation, value = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
    red_out, green_out, blue_out = colorsys.hsv_to_rgb(hue, min(1.0, saturation * 1.7 + 0.1), max(value, 0.8))
    return f"#{round(red_out * 255):02x}{round(green_out * 255):02x}{round(blue_out * 255):02x}"


def photo_facts(opened: Image.Image) -> Facts:
    """What an opened photo's own record (its EXIF) says. The colour is the caller's to add."""
    exif = opened.getexif()
    taken = _taken_at(exif.get_ifd(EXIF_IFD).get(TAG_TAKEN)) or _taken_at(exif.get(TAG_CHANGED))
    gps = exif.get_ifd(GPS_IFD)
    lat, lon = _spot(_degrees(gps.get(2), gps.get(1)), _degrees(gps.get(4), gps.get(3)))
    return Facts(taken_at=taken, lat=lat, lon=lon)


def video_facts(path: Path) -> Facts:
    """What a phone's video says about itself, found by its shape in the file's first and last stretch."""
    size = path.stat().st_size
    with path.open("rb") as file:
        head = file.read(VIDEO_SCAN_BYTES)
        tail = b""
        if size > VIDEO_SCAN_BYTES:
            file.seek(max(VIDEO_SCAN_BYTES, size - VIDEO_SCAN_BYTES))
            tail = file.read(VIDEO_SCAN_BYTES)
    taken = None
    lat: float | None = None
    lon: float | None = None
    for chunk in (head, tail):
        if taken is None:
            found = _VIDEO_TAKEN.search(chunk)
            if found is not None:
                year, month, day, hour, minute, second = (int(part) for part in found.groups())
                if _is_real_day(year, month, day):
                    taken = f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}"
        if lat is None:
            # A phone writes the spot right after one of these two names for it.
            for marker in (b"location.ISO6709", b"\xa9xyz"):
                at = chunk.find(marker)
                spot = _VIDEO_SPOT.search(chunk, at, at + 200) if at >= 0 else None
                if spot is not None:
                    lat, lon = _spot(float(spot.group(1)), float(spot.group(2)))
                    break
    return Facts(taken_at=taken, lat=lat, lon=lon)
