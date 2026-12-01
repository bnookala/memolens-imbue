"""What a memory's creator lets each person add, and a friend's first visit.

The creator of a memory chooses, kind by kind, who may add photos and videos, voice memos, written accounts, stickers,
places and labels, and tags: everyone in it, its co-creators (and the creator), or the creator alone. A friend's first
visit says who brought them in and asks what everyone should call them. Everything runs against a real store in a
scratch folder, and through the app's routes as a share's proxy reaches them.
"""

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image
from workspace_layout.identity import RequestIdentity

from shared_memories.models import LimitsModel
from shared_memories.runner import app
from shared_memories.store import NotAllowedError, Store

KINDS = ("media", "memos", "voices", "stickers", "places", "tags")


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "data")


def visitor(store: Store, name: str) -> str:
    person = store.person_for(RequestIdentity(owner=False, user_id="u-" + uuid4().hex, email=f"{name}-{uuid4().hex}@example.com"))
    store.welcome_me(person, name)
    return person


def photo(path: Path) -> None:
    Image.new("RGB", (64, 48), (200, 120, 80)).save(path, "JPEG")


def sound(path: Path) -> None:
    path.write_bytes(b"a recording, kept as it arrived")


def add(store: Store, kind: str, person_id: str, memory_id: str, photo_id: str) -> Callable[[], object]:
    """Adding one thing of a kind, as that person."""
    doing: dict[str, Callable[[], object]] = {
        "media": lambda: store.add_media(person_id, memory_id, "p.jpg", "image/jpeg", photo),
        "memos": lambda: store.add_memo(person_id, memory_id, "a.m4a", "audio/mp4", 2.0, [0.5], sound),
        "voices": lambda: store.add_voice(person_id, memory_id, "How I remember it"),
        "stickers": lambda: store.add_sticker(person_id, photo_id, "*", 500, 300, 120),
        "places": lambda: store.add_label(person_id, memory_id, "lake " + uuid4().hex[:6]),
        "tags": lambda: store.tag_person(person_id, memory_id, None, "Newcomer " + uuid4().hex[:6], None),
    }
    return doing[kind]


def kept(store: Store, who: str) -> tuple[str, dict[str, str], str]:
    """A memory whose creator kept every kind of thing to ``who``, with someone of every role in it and one photo."""
    people = {name: visitor(store, name) for name in ("creator", "co-creator", "moderator", "contributor")}
    memory_id = store.add_memory(people["creator"], "Lake " + uuid4().hex, "unknown", None, None,
                                 LimitsModel(**{kind: who for kind in KINDS}))  # fmt: skip
    for name in ("co-creator", "moderator", "contributor"):
        store.tag_person(people["creator"], memory_id, people[name], None, None)
        if name != "contributor":
            store.set_role(people["creator"], memory_id, people[name], name)
    photo_id = store.add_media(people["creator"], memory_id, "lake.jpg", "image/jpeg", photo)
    return memory_id, people, photo_id


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("who", "allowed"),
    [
        ("everyone", {"creator", "co-creator", "moderator", "contributor"}),
        ("co-creators", {"creator", "co-creator"}),
        ("creator", {"creator"}),
    ],
)
def test_each_kind_of_thing_admits_only_whom_the_creator_chose(store: Store, kind: str, who: str, allowed: set[str]) -> None:
    memory_id, people, photo_id = kept(store, who)
    for name, person_id in people.items():
        if name in allowed:
            add(store, kind, person_id, memory_id, photo_id)()
        else:
            with pytest.raises(NotAllowedError, match="In this memory, only its creator"):
                add(store, kind, person_id, memory_id, photo_id)()


def test_a_memory_is_open_to_everyone_unless_its_creator_says_otherwise(store: Store) -> None:
    creator, friend = visitor(store, "creator"), visitor(store, "friend")
    memory_id = store.add_memory(creator, "Picnic", "unknown", None, None)
    store.tag_person(creator, memory_id, friend, None, None)

    store.add_label(friend, memory_id, "picnic")
    store.tag_person(friend, memory_id, None, "Gus", None)

    memory = store.state(creator).memories[0]
    assert memory.limits == LimitsModel()
    assert {"media": "everyone", "tags": "everyone"}.items() <= memory.limits.model_dump().items()


def test_a_place_worked_out_from_photos_comes_with_the_photos_even_where_places_are_kept_to_the_creator(store: Store) -> None:
    memory_id, people, _ = kept(store, "creator")
    store.edit_memory(people["creator"], memory_id, None, None, None, None, LimitsModel(places="creator"))

    store.add_media(people["contributor"], memory_id, "c.jpg", "image/jpeg", photo)
    store.add_place(people["contributor"], memory_id, "Lakeside", "", 1.0, 2.0, "{}", is_from_photos=True)
    with pytest.raises(NotAllowedError):
        store.add_place(people["contributor"], memory_id, "The jetty", "", None, None, "")

    assert [p.name for p in store.state(people["creator"]).memories[0].places] == ["Lakeside"]


def test_only_the_creator_changes_who_may_add_what_and_what_was_added_before_stays(store: Store) -> None:
    memory_id, people, _ = kept(store, "everyone")
    voice = store.add_voice(people["contributor"], memory_id, "Before the limit")

    with pytest.raises(NotAllowedError, match="Only the memory's creator can change who may add what."):
        store.edit_memory(people["co-creator"], memory_id, None, None, None, None, LimitsModel(voices="creator"))
    store.edit_memory(people["creator"], memory_id, None, None, None, None, LimitsModel(voices="creator"))

    memory = store.state(people["contributor"]).memories[0]
    assert memory.limits.voices == "creator"
    assert voice in {v.id for v in memory.voices}
    store.edit_voice(people["contributor"], voice, "Still mine to edit")
    with pytest.raises(NotAllowedError):
        store.add_voice(people["contributor"], memory_id, "After the limit")


def test_a_limit_the_store_cannot_read_leaves_the_memory_open(store: Store, tmp_path: Path) -> None:
    creator, friend = visitor(store, "creator"), visitor(store, "friend")
    memory_id = store.add_memory(creator, "Odd", "unknown", None, None, LimitsModel(tags="creator"))
    store.tag_person(creator, memory_id, friend, None, None)
    with sqlite3.connect(tmp_path / "data" / "memories.sqlite3") as db:
        db.execute("UPDATE memories SET limits = 'not json' WHERE id = ?", (memory_id,))

    store.tag_person(friend, memory_id, None, "Gus", None)

    assert store.state(creator).memories[0].limits == LimitsModel()


def test_a_friends_first_visit_says_who_brought_them_in_until_they_say_what_to_be_called(store: Store) -> None:
    ada = visitor(store, "Ada")
    memory_id = store.add_memory(ada, "Game night", "unknown", None, None)
    email = f"zed-{uuid4().hex}@example.com"
    zed = store.add_person(ada, "Zed Okafor", email)
    store.tag_person(ada, memory_id, zed, None, None)

    arrived = store.person_for(RequestIdentity(owner=False, user_id="u-" + uuid4().hex, email=email))
    first = store.state(arrived)

    assert arrived == zed
    assert first.welcome is not None
    assert (first.welcome.invited_by, first.welcome.memory_title) == (ada, "Game night")
    assert ada in {p.id for p in first.people}
    store.welcome_me(zed, "zed#42")
    after = store.state(zed)
    assert after.welcome is None
    assert {p.id: p.name for p in after.people}[zed] == "zed#42"
    assert {p.id: (p.name, p.has_joined) for p in store.state(ada).people}[zed] == ("zed#42", True)


def test_someone_who_came_on_their_own_is_welcomed_without_an_inviter_and_the_owner_never_is(store: Store) -> None:
    newcomer = store.person_for(RequestIdentity(owner=False, user_id="u-" + uuid4().hex, email="new@example.com"))
    owner = store.person_for(RequestIdentity(owner=True))

    welcome = store.state(newcomer).welcome
    assert welcome is not None
    assert (welcome.invited_by, welcome.memory_title) == (None, None)
    assert store.state(owner).welcome is None


def test_friends_who_joined_before_the_welcome_existed_are_not_welcomed_again(tmp_path: Path) -> None:
    data = tmp_path / "data"
    earlier = Store(data)
    joined = earlier.person_for(RequestIdentity(owner=False, user_id="u-joined", email="joined@example.com"))
    invited = earlier.add_person(joined, "Not yet", "not-yet@example.com")
    with sqlite3.connect(data / "memories.sqlite3") as db:
        db.execute("ALTER TABLE people DROP COLUMN welcomed_at")

    store = Store(data)

    assert store.state(joined).welcome is None
    arrived = store.person_for(RequestIdentity(owner=False, user_id="u-later", email="not-yet@example.com"))
    assert arrived == invited
    assert store.state(invited).welcome is not None


def as_visitor() -> dict[str, str]:
    user_id = "u-" + uuid4().hex
    return {"X-Imbue-Identity": json.dumps({"owner": False, "user_id": user_id, "email": f"{user_id}@example.com"})}


def test_the_routes_start_a_memory_with_limits_refuse_what_is_kept_and_finish_a_first_visit() -> None:
    client = app.test_client()
    creator, friend = as_visitor(), as_visitor()
    assert client.get("/api/state", headers=creator).get_json()["welcome"] is not None
    welcomed = client.post("/api/me/welcome", json={"name": "ada_l"}, headers=creator)
    assert welcomed.status_code == 200, welcomed.data
    assert welcomed.get_json()["welcome"] is None
    friend_id = client.get("/api/state", headers=friend).get_json()["me"]

    made = client.post("/api/memories", json={"title": "Quiz " + uuid4().hex, "limits": {"tags": "creator", "stickers": "co-creators"}},
                       headers=creator)  # fmt: skip
    assert made.status_code == 200, made.data
    memory_id = made.get_json()["made"]
    memory = next(m for m in made.get_json()["memories"] if m["id"] == memory_id)
    assert memory["limits"] == {"media": "everyone", "memos": "everyone", "voices": "everyone", "stickers": "co-creators",
                                "places": "everyone", "tags": "creator"}  # fmt: skip
    assert client.post(f"/api/memories/{memory_id}/people", json={"person_id": friend_id}, headers=creator).status_code == 200

    refused = client.post(f"/api/memories/{memory_id}/people", json={"name": "Quinn"}, headers=friend)
    bad = client.post("/api/memories", json={"title": "Odd", "limits": {"tags": "nobody"}}, headers=creator)
    not_creator = client.patch(f"/api/memories/{memory_id}", json={"limits": {}}, headers=friend)

    assert refused.status_code == 403
    assert refused.get_json() == {"detail": "In this memory, only its creator can tag friends."}
    assert bad.status_code == 400
    assert not_creator.status_code == 403
    assert client.patch(f"/api/memories/{memory_id}", json={"limits": {}}, headers=creator).status_code == 200
    assert client.post(f"/api/memories/{memory_id}/people", json={"name": "Quinn"}, headers=friend).status_code == 200
