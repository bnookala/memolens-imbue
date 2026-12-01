"""Looking a place up by name, through Photon, a free search over OpenStreetMap's places."""

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Final

from loguru import logger

from shared_memories.models import FoundPlaceModel

SEARCH_URL: Final[str] = "https://photon.komoot.io/api/"
REVERSE_URL: Final[str] = "https://photon.komoot.io/reverse"
CLIENT_NAME: Final[str] = "SharedMemoriesApp/0.1"
TIMEOUT_SECONDS: Final[float] = 6.0


class PlaceSearchError(Exception):
    """The place search could not be reached or answered something unreadable."""


def _text(properties: dict[str, object], key: str) -> str:
    value = properties.get(key)
    return value.strip() if isinstance(value, str) else ""


def _found_place(feature: object) -> FoundPlaceModel | None:
    if not isinstance(feature, dict):
        return None
    properties = feature.get("properties")
    geometry = feature.get("geometry")
    if not isinstance(properties, dict) or not isinstance(geometry, dict):
        return None
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        return None
    lon, lat = coordinates[0], coordinates[1]
    if not isinstance(lon, int | float) or not isinstance(lat, int | float):
        return None
    street = " ".join(part for part in (_text(properties, "housenumber"), _text(properties, "street")) if part)
    name = _text(properties, "name") or street or _text(properties, "city")
    if not name:
        return None
    around: list[str] = []
    for key in ("city", "county", "state", "country"):
        part = _text(properties, key)
        if part and part != name and part not in around:
            around.append(part)
    # A town and its county say the same thing twice; the town is the one people know.
    if _text(properties, "city") and _text(properties, "county") in around:
        around.remove(_text(properties, "county"))
    return FoundPlaceModel(name=name, detail=", ".join(around), lat=float(lat), lon=float(lon), raw=json.dumps(feature))


def _ask(url: str, what: str) -> object:
    request = urllib.request.Request(url, headers={"User-Agent": CLIENT_NAME, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as answer:
            return json.loads(answer.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        logger.warning("Place search for {} failed: {}", what, e)
        raise PlaceSearchError("The place search is not answering right now.") from e


def search_places(query: str, limit: int = 6) -> list[FoundPlaceModel]:
    """The places matching ``query``, best match first."""
    body = _ask(SEARCH_URL + "?" + urllib.parse.urlencode({"q": query, "limit": limit, "lang": "en"}), repr(query))
    features = body.get("features") if isinstance(body, dict) else None
    if not isinstance(features, list):
        raise PlaceSearchError("The place search answered something unreadable.")
    found: list[FoundPlaceModel] = []
    for feature in features:
        place = _found_place(feature)
        if place is not None and not any(p.name == place.name and p.detail == place.detail for p in found):
            found.append(place)
    return found


def town_at(lat: float, lon: float) -> FoundPlaceModel | None:
    """The town a spot is in, named no more closely than that: a photo taken at home should say the town, not
    the street. The spot kept with it is rounded to about a kilometre for the same reason."""
    body = _ask(REVERSE_URL + "?" + urllib.parse.urlencode({"lat": lat, "lon": lon, "lang": "en"}), "a spot")
    features = body.get("features") if isinstance(body, dict) else None
    if not isinstance(features, list) or not features or not isinstance(features[0], dict):
        return None
    properties = features[0].get("properties")
    if not isinstance(properties, dict):
        return None
    name = next((_text(properties, key) for key in ("city", "district", "locality", "county", "state") if _text(properties, key)), "")
    if not name:
        return None
    around = [part for part in (_text(properties, "state"), _text(properties, "country")) if part and part != name]
    kept = {key: properties[key] for key in ("city", "district", "county", "state", "country", "countrycode") if key in properties}
    return FoundPlaceModel(name=name, detail=", ".join(around), lat=round(lat, 2), lon=round(lon, 2), raw=json.dumps(kept))
