"""What Memolens' API reads and answers, as the models its API document publishes."""

from imbue.imbue_common.frozen_model import FrozenModel
from pydantic import Field

# A picture's own space, which its stickers are placed in: always this wide, and as tall as the picture's
# shape makes it. A sticker therefore lands on the same spot of the picture at any size it is drawn.
PICTURE_WIDTH = 1000


class PersonModel(FrozenModel):
    """Someone who can be in a memory."""

    id: str = Field(description="The person's id")
    name: str = Field(description="What the person is called")
    color: str = Field(description="The colour the person's initial is drawn on")
    is_me: bool = Field(description="Whether this is the person asking")
    has_joined: bool = Field(description="Whether the person has opened the app themselves")
    email: str | None = Field(default=None, description="Their email, shown only to whoever added them and the owner")
    photo: str | None = Field(default=None, description="Set when they have a photo of themselves: a stamp that changes with it")
    has_left: bool = Field(default=False, description="Whether the person has left Memolens")


class StickerModel(FrozenModel):
    """A sticker on a photo."""

    id: str = Field(description="The sticker's id")
    value: str = Field(description="The emoji the sticker shows")
    x: float = Field(description="Its centre, across the picture's own space (0 to 1000)")
    y: float = Field(description="Its centre, down the picture's own space")
    size: float = Field(description="Its size in the picture's own space")
    by: str = Field(description="The id of the person who placed it")


class MediaModel(FrozenModel):
    """A photo or video in a memory."""

    id: str = Field(description="The photo's or video's id")
    kind: str = Field(description="'photo' or 'video'")
    width: int = Field(description="Its width in pixels, 0 for a video")
    height: int = Field(description="Its height in pixels, 0 for a video")
    name: str = Field(description="The file's own name when it was added")
    by: str = Field(description="The id of the person who added it")
    added_at: str = Field(description="When it was added")
    taken_day: str | None = Field(description="The day it was taken, as YYYY-MM-DD, when the file says")
    tint: str | None = Field(description="Its overall colour, as #rrggbb, when known")
    stickers: list[StickerModel] = Field(description="The stickers friends put on it")


class MemoModel(FrozenModel):
    """A voice memo in a memory."""

    id: str = Field(description="The voice memo's id")
    duration: float = Field(description="How long it runs, in seconds")
    peaks: list[float] = Field(description="How loud it is along its length (0 to 1), for drawing its shape")
    by: str = Field(description="The id of the person who recorded it")
    added_at: str = Field(description="When it was added")


class VoiceModel(FrozenModel):
    """One person's written account of a memory."""

    id: str = Field(description="The account's id")
    text: str = Field(description="What they wrote")
    by: str = Field(description="The id of the person who wrote it")
    added_at: str = Field(description="When it was written")


class PlaceModel(FrozenModel):
    """A place a memory happened at."""

    id: str = Field(description="The place's id within the memory")
    name: str = Field(description="The place's name")
    detail: str = Field(description="Where the place is (its town, region and country)")
    lat: float | None = Field(description="Its latitude, when known")
    lon: float | None = Field(description="Its longitude, when known")
    by: str = Field(description="The id of the person who added it")
    from_photos: bool = Field(description="Whether it was worked out from where a photo was taken")


class LabelModel(FrozenModel):
    """A label on a memory, such as 'beach trip'."""

    id: str = Field(description="The label's id within the memory")
    name: str = Field(description="The label")
    by: str = Field(description="The id of the person who added it")


class TaggedModel(FrozenModel):
    """Someone who was there, which is also what lets them see the memory."""

    person: str = Field(description="The id of the person who was there")
    by: str = Field(description="The id of the person who tagged them")
    role: str = Field(
        default="contributor",
        description="What they are in the memory: 'co-creator', 'moderator' or 'contributor' (its creator is its keeper)",
    )


ADD_WHO = r"^(everyone|co-creators|creator)$"


class LimitsModel(FrozenModel):
    """Who may add each kind of thing to a memory: everyone in it, its co-creators (with its creator), or its creator
    alone. The creator chooses, and may always add anything; what was added before a limit stays."""

    media: str = Field(default="everyone", pattern=ADD_WHO, description="Who may add photos and videos")
    memos: str = Field(default="everyone", pattern=ADD_WHO, description="Who may add voice memos")
    voices: str = Field(default="everyone", pattern=ADD_WHO, description="Who may write how they remember it")
    stickers: str = Field(default="everyone", pattern=ADD_WHO, description="Who may put stickers on its photos")
    places: str = Field(default="everyone", pattern=ADD_WHO, description="Who may add places and labels")
    tags: str = Field(default="everyone", pattern=ADD_WHO, description="Who may tag friends into it")


class MemoryModel(FrozenModel):
    """One memory with everything friends added to it."""

    id: str = Field(description="The memory's id")
    title: str = Field(description="The memory's title")
    day: str = Field(description="The day it happened or began, as YYYY-MM-DD (the first of the month or year when only that is known)")
    end_day: str | None = Field(description="The last day, as YYYY-MM-DD, for one that ran over several days")
    precision: str = Field(description="How exactly the day is known: 'day', 'month', 'year', or 'unknown'")
    when_from_photos: bool = Field(description="Whether the days were worked out from when its photos were taken")
    photo_day: str | None = Field(description="The earliest day any of its photos or videos was taken, when they say")
    photo_end_day: str | None = Field(description="The latest day any of its photos or videos was taken, when they say")
    unplaced_photos: int = Field(description="How many of its photos were taken somewhere none of its places covers")
    created_by: str = Field(description="The id of the person who started it")
    keeper: str = Field(description="The id of its creator now: whoever started it, unless it was handed on when they left")
    people: list[TaggedModel] = Field(description="Who was there")
    places: list[PlaceModel] = Field(description="Where it happened")
    labels: list[LabelModel] = Field(description="Its labels")
    media: list[MediaModel] = Field(description="Its photos and videos")
    memos: list[MemoModel] = Field(description="Its voice memos")
    voices: list[VoiceModel] = Field(description="How each person remembers it")
    limits: LimitsModel = Field(default_factory=LimitsModel, description="Who may add what to it, as its creator chose")


class WelcomeModel(FrozenModel):
    """For a friend's first visit: who brought them in, and to what."""

    invited_by: str | None = Field(default=None, description="The id of the person who first tagged or invited them")
    memory_title: str | None = Field(default=None, description="The memory they were first tagged in, if any")


class StateModel(FrozenModel):
    """Everything the person asking can see."""

    me: str = Field(description="The id of the person asking")
    is_owner: bool = Field(description="Whether the person asking owns the workspace this app runs in")
    people: list[PersonModel] = Field(description="The people the person asking knows here")
    memories: list[MemoryModel] = Field(description="The memories the person asking is in, newest first")
    made: str | None = Field(default=None, description="The id of what this request just made, if it made something")
    welcome: WelcomeModel | None = Field(
        default=None, description="Set until a friend on their first visit says what everyone should call them"
    )


class FoundPlaceModel(FrozenModel):
    """A place the search found."""

    name: str = Field(description="The place's name")
    detail: str = Field(description="Where the place is (its town, region and country)")
    lat: float = Field(description="Its latitude")
    lon: float = Field(description="Its longitude")
    raw: str = Field(description="The search service's own record of the place, as JSON, kept with the memory")


class PlaceResultsModel(FrozenModel):
    """What a place search found."""

    places: list[FoundPlaceModel] = Field(description="The places found, best match first")


class RenameMeRequest(FrozenModel):
    """A new name for the person asking."""

    name: str = Field(min_length=1, max_length=60, description="What to be called")


class NewPersonRequest(FrozenModel):
    """A friend to add."""

    name: str = Field(min_length=1, max_length=60, description="The friend's name")
    email: str | None = Field(default=None, max_length=200, description="The email they will sign in with, if known")


WHEN_KINDS = r"^(day|month|year|unknown)$"
DAY = r"^\d{4}-\d{2}-\d{2}$"


class NewMemoryRequest(FrozenModel):
    """A memory to start. When it happened can be left out, and is then taken from its photos."""

    title: str = Field(min_length=1, max_length=120, description="The memory's title")
    precision: str = Field(default="unknown", pattern=WHEN_KINDS, description="How exactly the day is known")
    day: str | None = Field(default=None, pattern=DAY, description="The day it happened or began, as YYYY-MM-DD")
    end_day: str | None = Field(default=None, pattern=DAY, description="The last day, for one over several days")
    limits: LimitsModel | None = Field(default=None, description="Who may add what; everyone may add anything when left out")


class EditMemoryRequest(FrozenModel):
    """A change to a memory's title, to when it happened, or (by its creator) to who may add what."""

    title: str | None = Field(default=None, min_length=1, max_length=120, description="The new title")
    precision: str | None = Field(default=None, pattern=WHEN_KINDS, description="How exactly the day is known")
    day: str | None = Field(default=None, pattern=DAY, description="The day it happened or began, as YYYY-MM-DD")
    end_day: str | None = Field(default=None, pattern=DAY, description="The last day, for one over several days")
    limits: LimitsModel | None = Field(default=None, description="Who may add what (the memory's creator only)")


class TagPersonRequest(FrozenModel):
    """Someone to tag in a memory: a person already here, or a new friend by name."""

    person_id: str | None = Field(default=None, description="The id of a person already here")
    name: str | None = Field(default=None, min_length=1, max_length=60, description="A new friend's name")
    email: str | None = Field(default=None, max_length=200, description="The new friend's email, if known")


class UploadRequest(FrozenModel):
    """Files to add, sent as a multipart form rather than JSON."""

    files: list[str] = Field(description="The form's 'files' parts: the photos, videos or recording to add")
    duration: float | None = Field(default=None, description="For a voice memo, the form's 'duration' part in seconds")
    peaks: str | None = Field(default=None, description="For a voice memo, the form's 'peaks' part: a JSON list")


class TextRequest(FrozenModel):
    """A written account."""

    text: str = Field(min_length=1, max_length=20000, description="What the person wrote")


class NewPlaceRequest(FrozenModel):
    """A place to add to a memory."""

    name: str = Field(min_length=1, max_length=200, description="The place's name")
    detail: str = Field(default="", max_length=300, description="Where the place is")
    lat: float | None = Field(default=None, ge=-90, le=90, description="Its latitude, when known")
    lon: float | None = Field(default=None, ge=-180, le=180, description="Its longitude, when known")
    raw: str = Field(default="", max_length=20000, description="The search service's own record of the place")


class NewLabelRequest(FrozenModel):
    """A label to add to a memory."""

    name: str = Field(min_length=1, max_length=60, description="The label")


class NewStickerRequest(FrozenModel):
    """A sticker to put on a photo."""

    value: str = Field(min_length=1, max_length=16, description="The emoji to show")
    x: float = Field(ge=0, le=PICTURE_WIDTH, description="Its centre, across the picture's own space")
    y: float = Field(ge=0, le=PICTURE_WIDTH * 20, description="Its centre, down the picture's own space")
    size: float = Field(ge=20, le=800, description="Its size in the picture's own space")


class MoveStickerRequest(FrozenModel):
    """Where a sticker now sits and how big it is."""

    x: float = Field(ge=0, le=PICTURE_WIDTH, description="Its centre, across the picture's own space")
    y: float = Field(ge=0, le=PICTURE_WIDTH * 20, description="Its centre, down the picture's own space")
    size: float = Field(ge=20, le=800, description="Its size in the picture's own space")


class RoleRequest(FrozenModel):
    """What someone in a memory becomes."""

    person_id: str = Field(description="The id of a person in the memory")
    role: str = Field(pattern=r"^(co-creator|moderator|contributor)$", description="co-creator, moderator or contributor")


class LeaveRequest(FrozenModel):
    """Leaving a memory, or Memolens altogether."""

    is_taking_contributions: bool = Field(
        default=False,
        description="Whether everything the person added goes with them, erased for good, rather than staying with their name on it",
    )


class ItemRequest(FrozenModel):
    """One thing in a memory, to remove or put back."""

    kind: str = Field(description="What it is: memory, media, memo, voice, place, label or sticker")
    id: str = Field(description="Its id")
