"""Where Memolens keeps everything: one SQLite file, and the uploaded files beside it.

Everything a person adds carries who added it. Nothing a person removes is erased: it is marked removed, so it
can be put back. The one exception is someone leaving a memory, or Memolens, who chooses to take what they added
with them: that is erased for good. A person sees a memory exactly when they are tagged in it ("who was there"), so
tagging a friend is what shares a memory with them.

Who may do what in a memory follows the person's role in it. Its creator (the memory's keeper, who started it
unless it was handed on) and its co-creators run it: they rename and re-date it, choose co-creators and moderators,
and remove anything anyone added (a co-creator anything but the creator's own). Moderators remove what moderators
and contributors added. Everyone else contributes, and removes only what they added themselves. When the keeper
leaves Memolens, the memory passes to a co-creator, else a moderator, else a contributor (whoever was tagged
first), and is removed when nobody is left.

Files live under the data directory: ``files/<id>/`` holds each upload exactly as it arrived, and
``derived/<id>/`` the smaller copies of a photo made for showing it, which can always be made again from the
upload and so are kept out of the backup.
"""

import json
import math
import re
import secrets
import shutil
import sqlite3
import tempfile
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Final

from loguru import logger
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
from workspace_layout.identity import RequestIdentity

from shared_memories.photo_meta import Facts, photo_facts, tint_of, video_facts
from shared_memories.models import (
    LabelModel,
    LimitsModel,
    MediaModel,
    MemoModel,
    MemoryModel,
    PersonModel,
    PlaceModel,
    StateModel,
    StickerModel,
    TaggedModel,
    VoiceModel,
    WelcomeModel,
)

# Photos straight off an iPhone are HEIC, which Pillow reads once this is registered.
register_heif_opener()

PALETTE: Final[tuple[str, ...]] = (
    "#d26645", "#4b6f8f", "#6a7a2a", "#97630c", "#8a4f7d", "#2f7f79", "#b0473f", "#5b5ea6", "#7a6a3a", "#3f6f4a",
)  # fmt: skip
PHOTO_SUFFIXES: Final[frozenset[str]] = frozenset(
    {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".avif", ".tif", ".tiff", ".bmp"}
)
VIDEO_SUFFIXES: Final[frozenset[str]] = frozenset({".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"})
AUDIO_SUFFIXES: Final[frozenset[str]] = frozenset(
    {".m4a", ".mp3", ".wav", ".webm", ".ogg", ".oga", ".aac", ".mp4", ".caf", ".flac"}
)
# What a removable thing is called on the wire, and the table it lives in.
REMOVABLE_TABLES: Final[dict[str, str]] = {
    "memory": "memories",
    "media": "media",
    "memo": "memos",
    "voice": "voices",
    "place": "places",
    "label": "labels",
    "sticker": "stickers",
}
# What someone is in a memory, highest first. The creator is the memory's keeper; the rest are kept with their tag.
ROLE_RANKS: Final[dict[str, int]] = {"creator": 3, "co-creator": 2, "moderator": 1, "contributor": 0}
TAG_ROLES: Final[tuple[str, ...]] = ("co-creator", "moderator", "contributor")
# The kinds of things a memory's creator may keep to the co-creators or to themselves, as LimitsModel names them,
# with what each lets someone do, for the refusal.
ADD_DOING: Final[dict[str, str]] = {
    "media": "add photos and videos", "memos": "add voice memos", "voices": "write how they remember it",
    "stickers": "put stickers on photos", "places": "add places and labels", "tags": "tag friends",
}  # fmt: skip
# The tables of what a person adds to a memory besides photos, videos, voice memos and stickers.
TEXT_CONTRIBUTION_TABLES: Final[tuple[str, ...]] = ("voices", "places", "labels")
DISPLAY_LIMIT: Final[int] = 2000
THUMB_LIMIT: Final[int] = 640
FACE_SIZE: Final[int] = 320
MAX_PEAKS: Final[int] = 96
# A photo taken within this far of one of a memory's places counts as taken there.
SAME_PLACE_KM: Final[float] = 30.0
# Columns added since the first version, as (table, column, definition); each is added to a store that lacks it.
ADDED_COLUMNS: Final[tuple[tuple[str, str, str], ...]] = (
    ("memories", "end_day", "TEXT"),
    ("memories", "precision", "TEXT NOT NULL DEFAULT 'day'"),
    ("memories", "when_from", "TEXT NOT NULL DEFAULT 'person'"),
    ("media", "taken_at", "TEXT"),
    ("media", "lat", "REAL"),
    ("media", "lon", "REAL"),
    ("media", "tint", "TEXT"),
    ("media", "facts_read", "INTEGER NOT NULL DEFAULT 0"),
    ("media", "place_checked", "INTEGER NOT NULL DEFAULT 0"),
    ("places", "source", "TEXT NOT NULL DEFAULT 'person'"),
    ("people", "photo_at", "TEXT"),
    ("people", "left_at", "TEXT"),
    ("memories", "keeper", "TEXT"),
    ("memory_people", "role", "TEXT NOT NULL DEFAULT 'contributor'"),
    ("memories", "limits", "TEXT NOT NULL DEFAULT '{}'"),
    ("people", "welcomed_at", "TEXT"),
)

SCHEMA: Final[str] = """
CREATE TABLE IF NOT EXISTS people (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT, user_id TEXT, is_owner INTEGER NOT NULL DEFAULT 0,
    color TEXT NOT NULL, created_by TEXT, created_at TEXT NOT NULL, joined_at TEXT
);
CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, day TEXT NOT NULL, created_by TEXT NOT NULL,
    created_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE IF NOT EXISTS memory_people (
    memory_id TEXT NOT NULL, person_id TEXT NOT NULL, added_by TEXT NOT NULL, added_at TEXT NOT NULL,
    PRIMARY KEY (memory_id, person_id)
);
CREATE TABLE IF NOT EXISTS media (
    id TEXT PRIMARY KEY, memory_id TEXT NOT NULL, kind TEXT NOT NULL, stored_name TEXT NOT NULL,
    original_name TEXT NOT NULL, mime TEXT NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
    added_by TEXT NOT NULL, added_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE IF NOT EXISTS memos (
    id TEXT PRIMARY KEY, memory_id TEXT NOT NULL, stored_name TEXT NOT NULL, original_name TEXT NOT NULL,
    mime TEXT NOT NULL, duration REAL NOT NULL, peaks TEXT NOT NULL, added_by TEXT NOT NULL,
    added_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE IF NOT EXISTS voices (
    id TEXT PRIMARY KEY, memory_id TEXT NOT NULL, text TEXT NOT NULL, added_by TEXT NOT NULL,
    added_at TEXT NOT NULL, updated_at TEXT, deleted_at TEXT
);
CREATE TABLE IF NOT EXISTS places (
    id TEXT PRIMARY KEY, memory_id TEXT NOT NULL, name TEXT NOT NULL, detail TEXT NOT NULL, lat REAL, lon REAL,
    raw TEXT NOT NULL, added_by TEXT NOT NULL, added_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE IF NOT EXISTS labels (
    id TEXT PRIMARY KEY, memory_id TEXT NOT NULL, name TEXT NOT NULL, added_by TEXT NOT NULL,
    added_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE IF NOT EXISTS stickers (
    id TEXT PRIMARY KEY, media_id TEXT NOT NULL, value TEXT NOT NULL, x REAL NOT NULL, y REAL NOT NULL,
    size REAL NOT NULL, added_by TEXT NOT NULL, added_at TEXT NOT NULL, updated_at TEXT, deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS memory_people_by_person ON memory_people (person_id);
CREATE INDEX IF NOT EXISTS media_by_memory ON media (memory_id);
CREATE INDEX IF NOT EXISTS stickers_by_media ON stickers (media_id);
"""


class MemoriesError(Exception):
    """Something Memolens refuses, with the words to tell the person."""


class NotFoundError(MemoriesError):
    """The thing asked for is not there, or not this person's to see."""


class NotAllowedError(MemoriesError):
    """The thing is there, but this person may not change it."""


class BadRequestError(MemoriesError):
    """What was sent cannot be used: a file that is not a photo, an empty name."""


def now_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return prefix + secrets.token_hex(6)


def _suffix_of(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    return suffix if re.fullmatch(r"\.[a-z0-9]{1,5}", suffix) else ""


def _name_from_email(email: str | None) -> str:
    if not email:
        return "Friend"
    local = re.split(r"[.+_\-]", email.split("@")[0])[0]
    return local[:1].upper() + local[1:] if local else "Friend"


def _upright_rgb(opened: Image.Image) -> Image.Image:
    upright = ImageOps.exif_transpose(opened)
    if upright.mode in ("RGBA", "LA", "P"):
        layered = upright.convert("RGBA")
        picture = Image.new("RGB", layered.size, "white")
        picture.paste(layered, mask=layered.getchannel("A"))
        return picture
    return upright.convert("RGB")


def _make_pictures(original: Path, derived: Path) -> tuple[int, int, Facts]:
    """Make the copies of a photo the app shows (upright, JPEG, two sizes); answers the photo's upright size and
    what the photo says about itself."""
    derived.mkdir(parents=True, exist_ok=True)
    try:
        with Image.open(original) as opened:
            facts = photo_facts(opened)
            picture = _upright_rgb(opened)
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise BadRequestError("That file could not be read as a photo.") from e
    width, height = picture.size
    for name, limit in (("display.jpg", DISPLAY_LIMIT), ("thumb.jpg", THUMB_LIMIT)):
        smaller = picture.copy()
        smaller.thumbnail((limit, limit))
        smaller.save(derived / name, "JPEG", quality=86)
    return width, height, Facts(taken_at=facts.taken_at, lat=facts.lat, lon=facts.lon, tint=tint_of(picture))


def _km_between(lat_a: float, lon_a: float, lat_b: float, lon_b: float) -> float:
    half = math.sin(math.radians(lat_b - lat_a) / 2) ** 2 + math.cos(math.radians(lat_a)) * math.cos(
        math.radians(lat_b)
    ) * math.sin(math.radians(lon_b - lon_a) / 2) ** 2
    return 6371 * 2 * math.asin(min(1.0, math.sqrt(half)))


def _clean_when(precision: str, day: str | None, end_day: str | None) -> tuple[str, str | None, str]:
    """When a memory happened, made consistent: the day, the last day if it ran over several, and how exactly
    it is known. A month is kept as its first day and a year as its first; one not known yet is kept as today,
    which is only where it sorts until its photos say."""
    if precision == "unknown" or day is None:
        return date.today().isoformat(), None, "unknown"
    try:
        start = date.fromisoformat(day)
        end = date.fromisoformat(end_day) if end_day else None
    except ValueError as e:
        raise BadRequestError("That is not a day on the calendar.") from e
    if precision == "month":
        return start.replace(day=1).isoformat(), None, "month"
    if precision == "year":
        return start.replace(month=1, day=1).isoformat(), None, "year"
    if end is not None and end < start:
        raise BadRequestError("The last day cannot be before the first day.")
    return start.isoformat(), end.isoformat() if end is not None and end != start else None, "day"


class Store:
    """Every read and write of Memolens' data."""

    def __init__(self, data_dir: Path) -> None:
        self._dir = data_dir.absolute()
        self._files = self._dir / "files"
        self._derived = self._dir / "derived"
        self._path = self._dir / "memories.sqlite3"
        uploads = self._dir / "tmp"
        for folder in (self._files, self._derived, uploads):
            folder.mkdir(parents=True, exist_ok=True)
        # The smaller copies can be made again from the uploads, and half-received uploads are worth nothing.
        (self._derived / ".nobackup").touch()
        (uploads / ".nobackup").touch()
        # A large upload is spooled to a temporary file while it arrives; the default place for those is a
        # small in-memory disk, which a video would fill.
        tempfile.tempdir = str(uploads)
        with self._db() as db:
            db.executescript(SCHEMA)
            db.execute("PRAGMA journal_mode = WAL")
            for table, column, definition in ADDED_COLUMNS:
                if column not in {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                    if column == "welcomed_at":
                        # Friends who came before the first-visit welcome are not welcomed again.
                        db.execute("UPDATE people SET welcomed_at = joined_at WHERE joined_at IS NOT NULL")
        self._read_unread_facts()

    def _read_unread_facts(self) -> None:
        """Read what each photo and video says about itself, for those added before the app read that."""
        with self._db() as db:
            unread = db.execute("SELECT id, kind, stored_name FROM media WHERE facts_read = 0").fetchall()
        for row in unread:
            original = self._files / row["id"] / row["stored_name"]
            facts = Facts()
            try:
                if row["kind"] == "photo":
                    with Image.open(original) as opened:
                        read = photo_facts(opened)
                        facts = Facts(taken_at=read.taken_at, lat=read.lat, lon=read.lon, tint=tint_of(_upright_rgb(opened)))
                else:
                    facts = video_facts(original)
            except (OSError, ValueError, Image.DecompressionBombError) as e:
                logger.warning("Could not read what {} says about itself: {}", original, e)
            with self._db() as db:
                db.execute("UPDATE media SET taken_at = ?, lat = ?, lon = ?, tint = ?, facts_read = 1 WHERE id = ?",
                           (facts.taken_at, facts.lat, facts.lon, facts.tint, row["id"]))  # fmt: skip
        if unread:
            with self._db() as db:
                for memory in db.execute("SELECT id FROM memories WHERE precision = 'unknown' OR when_from = 'photos'"):
                    self._when_from_photos(db, memory["id"])

    @contextmanager
    def _db(self) -> Generator[sqlite3.Connection]:
        connection = sqlite3.connect(self._path, timeout=15)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    # ---- people -------------------------------------------------------------

    def _next_color(self, db: sqlite3.Connection) -> str:
        count = db.execute("SELECT COUNT(*) FROM people").fetchone()[0]
        return PALETTE[count % len(PALETTE)]

    def _add_person(
        self, db: sqlite3.Connection, name: str, email: str | None, user_id: str | None, is_owner: bool,
        created_by: str | None, has_joined: bool,
    ) -> str:  # fmt: skip
        person_id = new_id("p")
        db.execute(
            "INSERT INTO people (id, name, email, user_id, is_owner, color, created_by, created_at, joined_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (person_id, name, email, user_id, int(is_owner), self._next_color(db), created_by, now_text(),
             now_text() if has_joined else None),
        )  # fmt: skip
        return person_id

    def person_for(self, identity: RequestIdentity, is_change: bool = False) -> str:
        """The person a request comes from, made on their first visit.

        The workspace's owner is one person however they arrive. A visitor is known by their account; one who
        arrives for the first time takes over the entry a friend made for their email, if there is one. Someone
        who left Memolens is back once they change something (``is_change``); a page of theirs still open, which
        keeps asking what it shows, does not bring them back.
        """
        email = identity.email.strip().lower() if identity.email else None
        with self._db() as db:
            if identity.owner:
                row = db.execute("SELECT id, user_id FROM people WHERE is_owner = 1").fetchone()
                if row is None:
                    return self._add_person(db, _name_from_email(email) if email else "Me", email, identity.user_id, True, None, True)
                if identity.user_id and row["user_id"] != identity.user_id:
                    # The owner may first have arrived with no account known (an unshared workspace, a script);
                    # the name made up for them then gives way to one from their email.
                    db.execute(
                        "UPDATE people SET user_id = ?, email = COALESCE(?, email), "
                        "name = CASE WHEN name = 'Me' AND ? IS NOT NULL THEN ? ELSE name END WHERE id = ?",
                        (identity.user_id, email, email, _name_from_email(email), row["id"]),
                    )
                return row["id"]
            if not identity.user_id:
                raise NotAllowedError("Memolens is for people who are signed in.")
            row = db.execute("SELECT id FROM people WHERE user_id = ?", (identity.user_id,)).fetchone()
            if row is not None:
                if is_change:
                    # Someone who left Memolens and comes back starts again, in none of the memories they left.
                    db.execute("UPDATE people SET left_at = NULL WHERE id = ? AND left_at IS NOT NULL", (row["id"],))
                return row["id"]
            if email:
                row = db.execute(
                    "SELECT id FROM people WHERE user_id IS NULL AND is_owner = 0 AND LOWER(email) = ?", (email,)
                ).fetchone()
                if row is not None:
                    db.execute("UPDATE people SET user_id = ?, joined_at = ? WHERE id = ?",
                               (identity.user_id, now_text(), row["id"]))  # fmt: skip
                    return row["id"]
            return self._add_person(db, _name_from_email(email), email, identity.user_id, False, None, True)

    def rename_me(self, person_id: str, name: str) -> None:
        with self._db() as db:
            db.execute("UPDATE people SET name = ? WHERE id = ?", (name.strip(), person_id))

    def welcome_me(self, person_id: str, name: str) -> None:
        """A friend's first visit is done: they said what everyone should call them."""
        with self._db() as db:
            db.execute("UPDATE people SET name = ?, welcomed_at = COALESCE(welcomed_at, ?) WHERE id = ?",
                       (name.strip(), now_text(), person_id))  # fmt: skip

    def add_person(self, person_id: str, name: str, email: str | None) -> str:
        """A friend who has not opened the app yet; their email is what later joins them to this entry."""
        clean_email = email.strip().lower() if email and email.strip() else None
        if clean_email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", clean_email):
            raise BadRequestError("That email address does not look right.")
        with self._db() as db:
            if clean_email:
                row = db.execute("SELECT id FROM people WHERE LOWER(email) = ?", (clean_email,)).fetchone()
                if row is not None:
                    return row["id"]
            return self._add_person(db, name.strip(), clean_email, None, False, person_id, False)

    def set_my_photo(self, person_id: str, filename: str, save: Callable[[Path], None]) -> None:
        """Keep the photo a person chose of themselves as it arrived, and make the square one the app shows."""
        folder = self._files / person_id
        folder.mkdir(parents=True, exist_ok=True)
        original = folder / ("face-original" + _suffix_of(filename))
        save(original)
        try:
            with Image.open(original) as opened:
                square = ImageOps.fit(_upright_rgb(opened), (FACE_SIZE, FACE_SIZE))
        except (OSError, ValueError, Image.DecompressionBombError) as e:
            original.unlink(missing_ok=True)
            raise BadRequestError("That file could not be read as a photo.") from e
        square.save(folder / "face.jpg", "JPEG", quality=88)
        with self._db() as db:
            db.execute("UPDATE people SET photo_at = ? WHERE id = ?", (now_text(), person_id))

    def remove_my_photo(self, person_id: str) -> None:
        with self._db() as db:
            db.execute("UPDATE people SET photo_at = NULL WHERE id = ?", (person_id,))

    def person_photo(self, person_id: str) -> Path:
        with self._db() as db:
            row = db.execute("SELECT photo_at FROM people WHERE id = ?", (person_id,)).fetchone()
        path = self._files / person_id / "face.jpg"
        if row is None or row["photo_at"] is None or not path.is_file():
            raise NotFoundError("That person has no photo.")
        return path

    # ---- what a person can see ------------------------------------------------

    def state(self, person_id: str, made: str | None = None) -> StateModel:
        """Everything this person can see: the memories they are in, and the people they know here."""
        with self._db() as db:
            me = db.execute("SELECT * FROM people WHERE id = ?", (person_id,)).fetchone()
            memory_rows = db.execute(
                "SELECT m.* FROM memories m JOIN memory_people mp ON mp.memory_id = m.id AND mp.person_id = ? "
                "WHERE m.deleted_at IS NULL ORDER BY m.day DESC, m.created_at DESC",
                (person_id,),
            ).fetchall()
            ids = [row["id"] for row in memory_rows]
            marks = ",".join("?" for _ in ids) or "NULL"

            def children(table: str, order: str = "added_at") -> dict[str, list[sqlite3.Row]]:
                grouped: dict[str, list[sqlite3.Row]] = {memory_id: [] for memory_id in ids}
                deleted = "" if table == "memory_people" else "deleted_at IS NULL AND "
                rows = db.execute(f"SELECT * FROM {table} WHERE {deleted}memory_id IN ({marks}) ORDER BY {order}", ids)
                for row in rows:
                    grouped[row["memory_id"]].append(row)
                return grouped

            tagged = children("memory_people")
            media = children("media")
            memos = children("memos")
            voices = children("voices")
            places = children("places")
            labels = children("labels")
            media_ids = [row["id"] for rows in media.values() for row in rows]
            sticker_marks = ",".join("?" for _ in media_ids) or "NULL"
            stickers: dict[str, list[StickerModel]] = {media_id: [] for media_id in media_ids}
            for row in db.execute(
                f"SELECT * FROM stickers WHERE deleted_at IS NULL AND media_id IN ({sticker_marks}) ORDER BY added_at",
                media_ids,
            ):
                stickers[row["media_id"]].append(
                    StickerModel(id=row["id"], value=row["value"], x=row["x"], y=row["y"], size=row["size"],
                                 by=row["added_by"])  # fmt: skip
                )
            taken_days = {
                memory_id: [x["taken_at"][:10] for x in rows if x["taken_at"]] for memory_id, rows in media.items()
            }
            memories = [
                MemoryModel(
                    id=row["id"], title=row["title"], day=row["day"], created_by=row["created_by"],
                    keeper=row["keeper"] or row["created_by"],
                    people=[TaggedModel(person=t["person_id"], by=t["added_by"], role=t["role"]) for t in tagged[row["id"]]],
                    end_day=row["end_day"], precision=row["precision"], when_from_photos=row["when_from"] == "photos",
                    photo_day=min(taken_days[row["id"]], default=None),
                    photo_end_day=max(taken_days[row["id"]], default=None),
                    unplaced_photos=len(self._unplaced(media[row["id"]], places[row["id"]])),
                    places=[
                        PlaceModel(id=p["id"], name=p["name"], detail=p["detail"], lat=p["lat"], lon=p["lon"],
                                   by=p["added_by"], from_photos=p["source"] == "photos")
                        for p in places[row["id"]]
                    ],
                    labels=[LabelModel(id=x["id"], name=x["name"], by=x["added_by"]) for x in labels[row["id"]]],
                    media=[
                        MediaModel(id=x["id"], kind=x["kind"], width=x["width"], height=x["height"],
                                   name=x["original_name"], by=x["added_by"], added_at=x["added_at"],
                                   taken_day=x["taken_at"][:10] if x["taken_at"] else None, tint=x["tint"],
                                   stickers=stickers[x["id"]])
                        for x in media[row["id"]]
                    ],
                    memos=[
                        MemoModel(id=x["id"], duration=x["duration"], peaks=json.loads(x["peaks"]),
                                  by=x["added_by"], added_at=x["added_at"])
                        for x in memos[row["id"]]
                    ],
                    voices=[
                        VoiceModel(id=x["id"], text=x["text"], by=x["added_by"], added_at=x["added_at"])
                        for x in voices[row["id"]]
                    ],
                    limits=self._limits_of(row),
                )
                for row in memory_rows
            ]  # fmt: skip
            welcome = None
            if not me["is_owner"] and me["welcomed_at"] is None:
                first = db.execute(
                    "SELECT mp.added_by, m.title FROM memory_people mp JOIN memories m ON m.id = mp.memory_id "
                    "WHERE mp.person_id = ? AND mp.added_by != ? AND m.deleted_at IS NULL ORDER BY mp.added_at LIMIT 1",
                    (person_id, person_id),
                ).fetchone()
                welcome = WelcomeModel(
                    invited_by=first["added_by"] if first is not None else me["created_by"],
                    memory_title=first["title"] if first is not None else None,
                )
            if me["is_owner"]:
                people_rows = db.execute("SELECT * FROM people ORDER BY created_at").fetchall()
            else:
                # Everyone named anywhere in what this person sees, someone who has since left included, and
                # whoever brought them in.
                named = {person_id}
                if welcome is not None and welcome.invited_by:
                    named.add(welcome.invited_by)
                for memory_row in memory_rows:
                    named.update((memory_row["created_by"], memory_row["keeper"] or memory_row["created_by"]))
                for grouped in (tagged, media, memos, voices, places, labels):
                    named.update(x["added_by"] for rows in grouped.values() for x in rows)
                named.update(t["person_id"] for rows in tagged.values() for t in rows)
                named.update(s.by for rows in stickers.values() for s in rows)
                name_marks = ",".join("?" for _ in named)
                people_rows = db.execute(
                    f"SELECT * FROM people WHERE created_by = ? OR id IN ({name_marks}) ORDER BY created_at",
                    [person_id, *named],
                ).fetchall()
            people = [
                PersonModel(
                    id=row["id"], name=row["name"], color=row["color"], is_me=row["id"] == person_id,
                    has_joined=row["joined_at"] is not None, photo=row["photo_at"], has_left=row["left_at"] is not None,
                    email=row["email"] if me["is_owner"] or row["created_by"] == person_id or row["id"] == person_id
                    else None,
                )
                for row in people_rows
            ]  # fmt: skip
            return StateModel(
                me=person_id, is_owner=bool(me["is_owner"]), people=people, memories=memories, made=made, welcome=welcome
            )

    def _memory_for(
        self, db: sqlite3.Connection, memory_id: str, person_id: str, is_removed_allowed: bool = False
    ) -> sqlite3.Row:
        """The memory, if this person is in it; anything else reads as not there."""
        row = db.execute(
            "SELECT m.* FROM memories m JOIN memory_people mp ON mp.memory_id = m.id AND mp.person_id = ? "
            "WHERE m.id = ?",
            (person_id, memory_id),
        ).fetchone()
        if row is None or (row["deleted_at"] is not None and not is_removed_allowed):
            raise NotFoundError("That memory is not here.")
        return row

    # ---- who may do what ------------------------------------------------------------

    @staticmethod
    def _keeper_of(memory: sqlite3.Row) -> str:
        """Who holds a memory now: whoever started it, until they leave Memolens and it is handed on."""
        return memory["keeper"] or memory["created_by"]

    def _role_of(self, db: sqlite3.Connection, memory: sqlite3.Row, person_id: str) -> str:
        """What someone is in a memory: its creator (the keeper), a co-creator, a moderator or a contributor.
        Someone no longer in it counts as a contributor."""
        if person_id == self._keeper_of(memory):
            return "creator"
        row = db.execute("SELECT role FROM memory_people WHERE memory_id = ? AND person_id = ?",
                         (memory["id"], person_id)).fetchone()  # fmt: skip
        return row["role"] if row is not None and row["role"] in ROLE_RANKS else "contributor"

    def _may_take_away(self, db: sqlite3.Connection, memory: sqlite3.Row, actor_id: str, owner_id: str) -> bool:
        """Whether someone may remove what another person added, or take that person out of the memory: anyone
        their own; the creator anything; a co-creator anything but the creator's; a moderator what moderators
        and contributors added; a contributor nothing of anyone else's."""
        if actor_id == owner_id:
            return True
        actor = ROLE_RANKS[self._role_of(db, memory, actor_id)]
        owner = ROLE_RANKS[self._role_of(db, memory, owner_id)]
        if actor == ROLE_RANKS["creator"]:
            return True
        if actor == ROLE_RANKS["co-creator"]:
            return owner < ROLE_RANKS["creator"]
        if actor == ROLE_RANKS["moderator"]:
            return owner < ROLE_RANKS["co-creator"]
        return False

    @staticmethod
    def _limits_of(memory: sqlite3.Row) -> LimitsModel:
        """Who may add what to a memory; a memory from before limits, or one whose record cannot be read, is open."""
        try:
            return LimitsModel.model_validate_json(memory["limits"] or "{}")
        except ValueError:
            return LimitsModel()

    def _require_may_add(self, db: sqlite3.Connection, memory: sqlite3.Row, person_id: str, kind: str) -> None:
        """Refuse someone the memory's creator did not let add this kind of thing. The creator may add anything; a
        kind kept to the co-creators admits them too."""
        who = getattr(self._limits_of(memory), kind)
        rank = ROLE_RANKS[self._role_of(db, memory, person_id)]
        if who == "everyone" or rank == ROLE_RANKS["creator"] or (who == "co-creators" and rank >= ROLE_RANKS["co-creator"]):
            return
        whom = "its creator" if who == "creator" else "its creator and co-creators"
        raise NotAllowedError(f"In this memory, only {whom} can {ADD_DOING[kind]}.")

    def _require_lead(self, db: sqlite3.Connection, memory: sqlite3.Row, person_id: str, doing: str) -> None:
        """Refuse anyone but the memory's creator and its co-creators."""
        if ROLE_RANKS[self._role_of(db, memory, person_id)] < ROLE_RANKS["co-creator"]:
            raise NotAllowedError(f"Only the memory's creator or a co-creator can {doing}.")

    # ---- memories -------------------------------------------------------------

    def add_memory(
        self, person_id: str, title: str, precision: str, day: str | None, end_day: str | None,
        limits: LimitsModel | None = None,
    ) -> str:  # fmt: skip
        memory_id = new_id("m")
        clean_day, clean_end, clean_precision = _clean_when(precision, day, end_day)
        with self._db() as db:
            db.execute(
                "INSERT INTO memories (id, title, day, end_day, precision, when_from, created_by, created_at, limits) "
                "VALUES (?, ?, ?, ?, ?, 'person', ?, ?, ?)",
                (memory_id, title.strip(), clean_day, clean_end, clean_precision, person_id, now_text(),
                 (limits or LimitsModel()).model_dump_json()),
            )  # fmt: skip
            db.execute("INSERT INTO memory_people (memory_id, person_id, added_by, added_at) VALUES (?, ?, ?, ?)",
                       (memory_id, person_id, person_id, now_text()))  # fmt: skip
        return memory_id

    def edit_memory(
        self, person_id: str, memory_id: str, title: str | None, precision: str | None, day: str | None,
        end_day: str | None, limits: LimitsModel | None = None,
    ) -> None:  # fmt: skip
        with self._db() as db:
            memory = self._memory_for(db, memory_id, person_id)
            self._require_lead(db, memory, person_id, "rename or re-date it")
            if limits is not None:
                if person_id != self._keeper_of(memory):
                    raise NotAllowedError("Only the memory's creator can change who may add what.")
                db.execute("UPDATE memories SET limits = ? WHERE id = ?", (limits.model_dump_json(), memory_id))
            if title:
                db.execute("UPDATE memories SET title = ? WHERE id = ?", (title.strip(), memory_id))
            if precision is not None:
                clean_day, clean_end, clean_precision = _clean_when(precision, day, end_day)
                db.execute(
                    "UPDATE memories SET day = ?, end_day = ?, precision = ?, when_from = 'person' WHERE id = ?",
                    (clean_day, clean_end, clean_precision, memory_id),
                )
                # One whose day is not known takes it from its photos, if they say.
                if clean_precision == "unknown":
                    self._when_from_photos(db, memory_id)

    def _when_from_photos(self, db: sqlite3.Connection, memory_id: str) -> bool:
        """Set when a memory happened from when its photos and videos were taken; False when none of them says."""
        row = db.execute(
            "SELECT MIN(SUBSTR(taken_at, 1, 10)) AS first, MAX(SUBSTR(taken_at, 1, 10)) AS last FROM media "
            "WHERE memory_id = ? AND deleted_at IS NULL AND taken_at IS NOT NULL",
            (memory_id,),
        ).fetchone()
        if row is None or row["first"] is None:
            return False
        db.execute(
            "UPDATE memories SET day = ?, end_day = ?, precision = 'day', when_from = 'photos' WHERE id = ?",
            (row["first"], row["last"] if row["last"] != row["first"] else None, memory_id),
        )
        return True

    def use_photo_days(self, person_id: str, memory_id: str) -> None:
        """Take a memory's days from its photos, at the ask of its creator or a co-creator."""
        with self._db() as db:
            memory = self._memory_for(db, memory_id, person_id)
            self._require_lead(db, memory, person_id, "re-date it")
            if not self._when_from_photos(db, memory_id):
                raise BadRequestError("None of this memory's photos says when it was taken.")

    @staticmethod
    def _unplaced(media_rows: list[sqlite3.Row], place_rows: list[sqlite3.Row]) -> list[tuple[float, float]]:
        """Where photos were taken that none of the memory's places covers, one spot per area."""
        known = [(p["lat"], p["lon"]) for p in place_rows if p["lat"] is not None and p["lon"] is not None]
        spots: list[tuple[float, float]] = []
        for item in media_rows:
            # A photo whose town was already looked up is not asked about again, whatever came of it:
            # a place the person removed stays removed.
            if item["lat"] is None or item["lon"] is None or item["place_checked"]:
                continue
            if any(_km_between(item["lat"], item["lon"], lat, lon) <= SAME_PLACE_KM for lat, lon in known + spots):
                continue
            spots.append((item["lat"], item["lon"]))
        return spots

    def unplaced_spots(self, person_id: str, memory_id: str) -> list[tuple[float, float]]:
        with self._db() as db:
            self._memory_for(db, memory_id, person_id)
            media_rows = db.execute(
                "SELECT lat, lon, place_checked FROM media WHERE memory_id = ? AND deleted_at IS NULL", (memory_id,)
            ).fetchall()
            place_rows = db.execute(
                "SELECT lat, lon FROM places WHERE memory_id = ? AND deleted_at IS NULL", (memory_id,)
            ).fetchall()
        return self._unplaced(media_rows, place_rows)

    def mark_places_checked(self, memory_id: str) -> None:
        """Every photo of the memory has had its town looked up."""
        with self._db() as db:
            db.execute("UPDATE media SET place_checked = 1 WHERE memory_id = ? AND lat IS NOT NULL", (memory_id,))

    def tag_person(
        self, person_id: str, memory_id: str, tagged_id: str | None, name: str | None, email: str | None
    ) -> None:
        """Tag someone as having been there, which lets them see the memory."""
        with self._db() as db:
            memory = self._memory_for(db, memory_id, person_id)
            self._require_may_add(db, memory, person_id, "tags")
        if tagged_id is None:
            if not name or not name.strip():
                raise BadRequestError("Say who to tag.")
            tagged_id = self.add_person(person_id, name, email)
        with self._db() as db:
            if db.execute("SELECT 1 FROM people WHERE id = ?", (tagged_id,)).fetchone() is None:
                raise NotFoundError("That person is not here.")
            db.execute(
                "INSERT OR IGNORE INTO memory_people (memory_id, person_id, added_by, added_at) VALUES (?, ?, ?, ?)",
                (memory_id, tagged_id, person_id, now_text()),
            )

    def untag_person(self, person_id: str, memory_id: str, tagged_id: str) -> None:
        """Take someone out of a memory. Taking yourself out is leaving it, keeping what you added there."""
        if tagged_id == person_id:
            self.leave_memory(person_id, memory_id, is_taking_contributions=False)
            return
        with self._db() as db:
            memory = self._memory_for(db, memory_id, person_id)
            if tagged_id == self._keeper_of(memory):
                raise NotAllowedError("The memory's creator stays in it.")
            row = db.execute("SELECT 1 FROM memory_people WHERE memory_id = ? AND person_id = ?",
                             (memory_id, tagged_id)).fetchone()  # fmt: skip
            if row is None:
                return
            if not self._may_take_away(db, memory, person_id, tagged_id):
                raise NotAllowedError(
                    "Only the memory's creator, a co-creator or a moderator can take someone else out of it."
                )
            db.execute("DELETE FROM memory_people WHERE memory_id = ? AND person_id = ?", (memory_id, tagged_id))

    def set_role(self, person_id: str, memory_id: str, target_id: str, role: str) -> None:
        """Make someone in a memory a co-creator, a moderator, or a contributor again. The creator and the
        co-creators may; the creator's own place is not changed this way."""
        if role not in TAG_ROLES:
            raise BadRequestError("A role is co-creator, moderator or contributor.")
        with self._db() as db:
            memory = self._memory_for(db, memory_id, person_id)
            self._require_lead(db, memory, person_id, "choose co-creators and moderators")
            if target_id == self._keeper_of(memory):
                raise NotAllowedError("The memory's creator stays its creator.")
            changed = db.execute("UPDATE memory_people SET role = ? WHERE memory_id = ? AND person_id = ?",
                                 (role, memory_id, target_id)).rowcount  # fmt: skip
            if not changed:
                raise NotFoundError("That person is not in this memory.")

    # ---- leaving -------------------------------------------------------------------

    def leave_memory(self, person_id: str, memory_id: str, is_taking_contributions: bool) -> None:
        """Leave a memory, after which it no longer shows for this person. They choose whether what they added
        stays, with their name on it, or goes with them, erased for good. The creator stays in it."""
        with self._db() as db:
            memory = self._memory_for(db, memory_id, person_id)
            if person_id == self._keeper_of(memory):
                raise NotAllowedError("The creator stays in a memory; leaving Memolens hands it on to someone else.")
            folders = self._erase_contributions(db, person_id, [memory_id]) if is_taking_contributions else []
            db.execute("DELETE FROM memory_people WHERE memory_id = ? AND person_id = ?", (memory_id, person_id))
        self._delete_folders(folders)

    def leave_memolens(self, person_id: str, is_taking_contributions: bool) -> None:
        """Leave Memolens: out of every memory, each memory this person keeps handed on (a co-creator, else a
        moderator, else a contributor, whoever was tagged first) or removed when nobody else is in it. They choose
        whether everything they ever added goes with them, erased for good, their photo of themselves included."""
        with self._db() as db:
            me = db.execute("SELECT is_owner FROM people WHERE id = ?", (person_id,)).fetchone()
            if me is None or me["is_owner"]:
                raise NotAllowedError("Memolens runs in your workspace, so you can't leave it.")
            kept = db.execute(
                "SELECT m.id FROM memories m JOIN memory_people mp ON mp.memory_id = m.id AND mp.person_id = ? "
                "WHERE COALESCE(m.keeper, m.created_by) = ?",
                (person_id, person_id),
            ).fetchall()
            for memory in kept:
                heir = db.execute(
                    "SELECT person_id FROM memory_people WHERE memory_id = ? AND person_id != ? ORDER BY "
                    "CASE role WHEN 'co-creator' THEN 0 WHEN 'moderator' THEN 1 ELSE 2 END, added_at, rowid LIMIT 1",
                    (memory["id"], person_id),
                ).fetchone()
                if heir is None:
                    db.execute("UPDATE memories SET deleted_at = COALESCE(deleted_at, ?) WHERE id = ?",
                               (now_text(), memory["id"]))  # fmt: skip
                else:
                    db.execute("UPDATE memories SET keeper = ? WHERE id = ?", (heir["person_id"], memory["id"]))
            folders: list[Path] = []
            if is_taking_contributions:
                touched: set[str] = set()
                for table in ("media", "memos", *TEXT_CONTRIBUTION_TABLES):
                    touched.update(r["memory_id"] for r in db.execute(
                        f"SELECT DISTINCT memory_id FROM {table} WHERE added_by = ?", (person_id,)))  # fmt: skip
                touched.update(r["memory_id"] for r in db.execute(
                    "SELECT DISTINCT m.memory_id FROM stickers s JOIN media m ON m.id = s.media_id WHERE s.added_by = ?",
                    (person_id,)))  # fmt: skip
                folders = self._erase_contributions(db, person_id, sorted(touched))
                db.execute("UPDATE people SET photo_at = NULL WHERE id = ?", (person_id,))
                folders.append(self._files / person_id)
            db.execute("DELETE FROM memory_people WHERE person_id = ?", (person_id,))
            db.execute("UPDATE people SET left_at = ? WHERE id = ?", (now_text(), person_id))
        self._delete_folders(folders)

    def _erase_contributions(self, db: sqlite3.Connection, person_id: str, memory_ids: list[str]) -> list[Path]:
        """Erase for good everything a person added to these memories, with every sticker on their photos, and
        re-date any memory whose days came from photos. Answers the folders of files to delete once saved."""
        if not memory_ids:
            return []
        marks = ",".join("?" for _ in memory_ids)
        mine = [person_id, *memory_ids]
        folders: list[Path] = []
        media_ids = [r["id"] for r in db.execute(
            f"SELECT id FROM media WHERE added_by = ? AND memory_id IN ({marks})", mine)]  # fmt: skip
        if media_ids:
            media_marks = ",".join("?" for _ in media_ids)
            db.execute(f"DELETE FROM stickers WHERE media_id IN ({media_marks})", media_ids)
            db.execute(f"DELETE FROM media WHERE id IN ({media_marks})", media_ids)
            for media_id in media_ids:
                folders += [self._files / media_id, self._derived / media_id]
        db.execute(
            f"DELETE FROM stickers WHERE added_by = ? AND media_id IN (SELECT id FROM media WHERE memory_id IN ({marks}))",
            mine,
        )
        memo_ids = [r["id"] for r in db.execute(
            f"SELECT id FROM memos WHERE added_by = ? AND memory_id IN ({marks})", mine)]  # fmt: skip
        db.execute(f"DELETE FROM memos WHERE added_by = ? AND memory_id IN ({marks})", mine)
        folders += [self._files / memo_id for memo_id in memo_ids]
        for table in TEXT_CONTRIBUTION_TABLES:
            db.execute(f"DELETE FROM {table} WHERE added_by = ? AND memory_id IN ({marks})", mine)
        for memory in db.execute(f"SELECT id, precision, when_from FROM memories WHERE id IN ({marks})", memory_ids):
            if memory["precision"] == "unknown" or memory["when_from"] == "photos":
                self._when_from_photos(db, memory["id"])
        return folders

    @staticmethod
    def _delete_folders(folders: list[Path]) -> None:
        for folder in folders:
            shutil.rmtree(folder, ignore_errors=True)

    # ---- what goes in a memory -------------------------------------------------

    def add_media(
        self, person_id: str, memory_id: str, filename: str, mime: str, save: Callable[[Path], None]
    ) -> str:
        """Keep an uploaded photo or video exactly as it arrived, and make a photo's smaller copies."""
        with self._db() as db:
            memory = self._memory_for(db, memory_id, person_id)
            self._require_may_add(db, memory, person_id, "media")
        suffix = _suffix_of(filename)
        if mime.startswith("image/") or suffix in PHOTO_SUFFIXES:
            kind = "photo"
        elif mime.startswith("video/") or suffix in VIDEO_SUFFIXES:
            kind = "video"
        else:
            raise BadRequestError(f"{filename or 'That file'} is not a photo or a video.")
        media_id = new_id("f")
        folder = self._files / media_id
        folder.mkdir(parents=True)
        stored_name = "original" + suffix
        save(folder / stored_name)
        width, height = 0, 0
        if kind == "photo":
            try:
                width, height, facts = _make_pictures(folder / stored_name, self._derived / media_id)
            except BadRequestError:
                (folder / stored_name).unlink(missing_ok=True)
                folder.rmdir()
                raise
        else:
            facts = video_facts(folder / stored_name)
        with self._db() as db:
            db.execute(
                "INSERT INTO media (id, memory_id, kind, stored_name, original_name, mime, width, height, added_by, "
                "added_at, taken_at, lat, lon, tint, facts_read) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
                (media_id, memory_id, kind, stored_name, filename or stored_name, mime, width, height, person_id,
                 now_text(), facts.taken_at, facts.lat, facts.lon, facts.tint),
            )  # fmt: skip
            memory = db.execute("SELECT precision, when_from FROM memories WHERE id = ?", (memory_id,)).fetchone()
            if memory["precision"] == "unknown" or memory["when_from"] == "photos":
                self._when_from_photos(db, memory_id)
        return media_id

    def add_memo(
        self, person_id: str, memory_id: str, filename: str, mime: str, duration: float, peaks: list[float],
        save: Callable[[Path], None],
    ) -> str:  # fmt: skip
        with self._db() as db:
            memory = self._memory_for(db, memory_id, person_id)
            self._require_may_add(db, memory, person_id, "memos")
        suffix = _suffix_of(filename)
        if not (mime.startswith("audio/") or mime.startswith("video/") or suffix in AUDIO_SUFFIXES):
            raise BadRequestError(f"{filename or 'That file'} is not a sound recording.")
        memo_id = new_id("a")
        folder = self._files / memo_id
        folder.mkdir(parents=True)
        stored_name = "audio" + suffix
        save(folder / stored_name)
        clean_peaks = [round(max(0.0, min(1.0, float(p))), 3) for p in peaks[:MAX_PEAKS]]
        with self._db() as db:
            db.execute(
                "INSERT INTO memos (id, memory_id, stored_name, original_name, mime, duration, peaks, added_by, "
                "added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (memo_id, memory_id, stored_name, filename or stored_name, mime, max(0.0, duration),
                 json.dumps(clean_peaks), person_id, now_text()),
            )  # fmt: skip
        return memo_id

    def add_voice(self, person_id: str, memory_id: str, text: str) -> str:
        voice_id = new_id("v")
        with self._db() as db:
            memory = self._memory_for(db, memory_id, person_id)
            self._require_may_add(db, memory, person_id, "voices")
            db.execute("INSERT INTO voices (id, memory_id, text, added_by, added_at) VALUES (?, ?, ?, ?, ?)",
                       (voice_id, memory_id, text.strip(), person_id, now_text()))  # fmt: skip
        return voice_id

    def edit_voice(self, person_id: str, voice_id: str, text: str) -> None:
        with self._db() as db:
            row = db.execute("SELECT * FROM voices WHERE id = ? AND deleted_at IS NULL", (voice_id,)).fetchone()
            if row is None:
                raise NotFoundError("That account is not here.")
            self._memory_for(db, row["memory_id"], person_id)
            if row["added_by"] != person_id:
                raise NotAllowedError("Only the person who wrote an account can change it.")
            db.execute("UPDATE voices SET text = ?, updated_at = ? WHERE id = ?", (text.strip(), now_text(), voice_id))

    def add_place(
        self, person_id: str, memory_id: str, name: str, detail: str, lat: float | None, lon: float | None, raw: str,
        is_from_photos: bool = False,
    ) -> str:  # fmt: skip
        place_id = new_id("l")
        with self._db() as db:
            memory = self._memory_for(db, memory_id, person_id)
            if not is_from_photos:
                self._require_may_add(db, memory, person_id, "places")
            same = db.execute("SELECT id FROM places WHERE memory_id = ? AND name = ? AND deleted_at IS NULL",
                              (memory_id, name.strip())).fetchone()  # fmt: skip
            if same is not None:
                return same["id"]
            db.execute(
                "INSERT INTO places (id, memory_id, name, detail, lat, lon, raw, source, added_by, added_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (place_id, memory_id, name.strip(), detail.strip(), lat, lon, raw,
                 "photos" if is_from_photos else "person", person_id, now_text()),
            )  # fmt: skip
        return place_id

    def add_label(self, person_id: str, memory_id: str, name: str) -> str:
        label = " ".join(name.split()).lower()
        if not label:
            raise BadRequestError("A label needs a word in it.")
        with self._db() as db:
            memory = self._memory_for(db, memory_id, person_id)
            self._require_may_add(db, memory, person_id, "places")
            row = db.execute("SELECT id FROM labels WHERE memory_id = ? AND name = ? AND deleted_at IS NULL",
                             (memory_id, label)).fetchone()  # fmt: skip
            if row is not None:
                return row["id"]
            label_id = new_id("t")
            db.execute("INSERT INTO labels (id, memory_id, name, added_by, added_at) VALUES (?, ?, ?, ?, ?)",
                       (label_id, memory_id, label, person_id, now_text()))  # fmt: skip
        return label_id

    # ---- stickers ----------------------------------------------------------------

    def _photo_for(self, db: sqlite3.Connection, media_id: str, person_id: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM media WHERE id = ? AND deleted_at IS NULL", (media_id,)).fetchone()
        if row is None:
            raise NotFoundError("That photo is not here.")
        self._memory_for(db, row["memory_id"], person_id)
        return row

    def add_sticker(self, person_id: str, media_id: str, value: str, x: float, y: float, size: float) -> str:
        sticker_id = new_id("s")
        with self._db() as db:
            photo = self._photo_for(db, media_id, person_id)
            if photo["kind"] != "photo":
                raise BadRequestError("Stickers go on photos; videos come later.")
            self._require_may_add(db, self._memory_for(db, photo["memory_id"], person_id), person_id, "stickers")
            db.execute(
                "INSERT INTO stickers (id, media_id, value, x, y, size, added_by, added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (sticker_id, media_id, value, x, y, size, person_id, now_text()),
            )
        return sticker_id

    def move_sticker(self, person_id: str, sticker_id: str, x: float, y: float, size: float) -> None:
        with self._db() as db:
            row = db.execute("SELECT * FROM stickers WHERE id = ? AND deleted_at IS NULL", (sticker_id,)).fetchone()
            if row is None:
                raise NotFoundError("That sticker is not here.")
            self._photo_for(db, row["media_id"], person_id)
            if person_id != row["added_by"]:
                raise NotAllowedError("Only whoever placed a sticker can move it.")
            db.execute("UPDATE stickers SET x = ?, y = ?, size = ?, updated_at = ? WHERE id = ?",
                       (x, y, size, now_text(), sticker_id))  # fmt: skip

    # ---- removing and putting back -------------------------------------------------

    def set_removed(self, person_id: str, kind: str, item_id: str, is_removed: bool) -> None:
        """Mark one thing removed, or put it back. Whoever added it may; the creator, a co-creator or a moderator
        may for what others added, as far as their role reaches (see _may_take_away). Only the memory's creator
        removes or puts back the whole memory."""
        table = REMOVABLE_TABLES.get(kind)
        if table is None:
            raise BadRequestError(f"There is no such thing to remove as a {kind}.")
        with self._db() as db:
            row = db.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone()
            if row is None:
                raise NotFoundError("That is not here.")
            if kind == "memory":
                memory = self._memory_for(db, item_id, person_id, is_removed_allowed=True)
                if person_id != self._keeper_of(memory):
                    raise NotAllowedError("Only the memory's creator can remove the whole memory.")
            else:
                if kind == "sticker":
                    photo = db.execute("SELECT * FROM media WHERE id = ?", (row["media_id"],)).fetchone()
                    memory = self._memory_for(db, photo["memory_id"], person_id)
                else:
                    memory = self._memory_for(db, row["memory_id"], person_id)
                if not self._may_take_away(db, memory, person_id, row["added_by"]):
                    raise NotAllowedError(
                        "Only whoever added that, the memory's creator, a co-creator or a moderator can remove it."
                    )
            db.execute(f"UPDATE {table} SET deleted_at = ? WHERE id = ?", (now_text() if is_removed else None, item_id))

    # ---- files -----------------------------------------------------------------------

    def media_file(self, person_id: str, media_id: str, variant: str) -> tuple[Path, str, str]:
        """The file to send for a photo or video, its type, and its own name: the upload itself ('original'), or
        one of a photo's smaller copies ('display', 'thumb'), which are made again if they have gone missing."""
        with self._db() as db:
            row = self._photo_for(db, media_id, person_id)
        original = self._files / media_id / row["stored_name"]
        if variant == "original" or row["kind"] != "photo":
            return original, row["mime"] or "application/octet-stream", row["original_name"]
        if variant not in ("display", "thumb"):
            raise NotFoundError("There is no such copy of that photo.")
        copy = self._derived / media_id / f"{variant}.jpg"
        if not copy.is_file():
            _make_pictures(original, self._derived / media_id)
        return copy, "image/jpeg", Path(row["original_name"]).stem + ".jpg"

    def memo_file(self, person_id: str, memo_id: str) -> tuple[Path, str]:
        with self._db() as db:
            row = db.execute("SELECT * FROM memos WHERE id = ? AND deleted_at IS NULL", (memo_id,)).fetchone()
            if row is None:
                raise NotFoundError("That voice memo is not here.")
            self._memory_for(db, row["memory_id"], person_id)
        return self._files / memo_id / row["stored_name"], row["mime"] or "application/octet-stream"

