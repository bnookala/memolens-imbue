"""Who may do what in a memory: the roles (creator, co-creator, moderator, contributor), what each may take away
from others, who renames a memory and chooses roles, and who may move a sticker.

Everything runs against a real store in a scratch folder, as several made-up people.
"""

import sqlite3
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image
from workspace_layout.identity import RequestIdentity

from shared_memories.models import MemoryModel
from shared_memories.store import SCHEMA, BadRequestError, NotAllowedError, NotFoundError, Store

# The people of a memory, by what they are in it. Two of each role but the creator, so a rule between two people of
# the same role can be checked.
ROLE_OF_NAME: dict[str, str] = {
    "creator": "creator",
    "co-creator": "co-creator",
    "co-creator-2": "co-creator",
    "moderator": "moderator",
    "moderator-2": "moderator",
    "contributor": "contributor",
    "contributor-2": "contributor",
}


def visitor(store: Store, name: str) -> str:
    """Someone who signed in to the shared app, with an account of their own."""
    person = store.person_for(
        RequestIdentity(owner=False, user_id="u-" + uuid4().hex, email=f"{name}-{uuid4().hex}@example.com")
    )
    store.rename_me(person, name)
    return person


def picture(day: str | None = None) -> Callable[[Path], None]:
    """Saves a small photo, which says it was taken on ``day`` (YYYY-MM-DD) when one is given."""

    def save(path: Path) -> None:
        exif = Image.Exif()
        if day is not None:
            exif[306] = day.replace("-", ":") + " 10:00:00"
        Image.new("RGB", (64, 48), (200, 120, 80)).save(path, "JPEG", exif=exif)

    return save


def sound(path: Path) -> None:
    path.write_bytes(b"not really a recording, but kept as it arrived")


def party(store: Store) -> tuple[str, dict[str, str]]:
    """A memory with someone of every role in it; answers the memory and each person's id by name."""
    people = {name: visitor(store, name) for name in ROLE_OF_NAME}
    memory_id = store.add_memory(people["creator"], "Beach day " + uuid4().hex, "day", "2026-11-14", None)
    for name, person in people.items():
        if name != "creator":
            store.tag_person(people["creator"], memory_id, person, None, None)
            if ROLE_OF_NAME[name] != "contributor":
                store.set_role(people["creator"], memory_id, person, ROLE_OF_NAME[name])
    return memory_id, people


def memory_as(store: Store, person_id: str, memory_id: str) -> MemoryModel:
    found = [m for m in store.state(person_id).memories if m.id == memory_id]
    assert found, "the memory does not show for this person"
    return found[0]


def add_one(store: Store, kind: str, person_id: str, memory_id: str, photo_id: str) -> str:
    """Has the person add one thing of this kind to the memory (a sticker goes on ``photo_id``)."""
    if kind == "media":
        return store.add_media(person_id, memory_id, "p.jpg", "image/jpeg", picture())
    if kind == "memo":
        return store.add_memo(person_id, memory_id, "m.m4a", "audio/mp4", 2.5, [0.1, 0.9], sound)
    if kind == "voice":
        return store.add_voice(person_id, memory_id, "How I remember it " + uuid4().hex)
    if kind == "place":
        return store.add_place(person_id, memory_id, "Pier " + uuid4().hex, "", 34.0, -118.5, "{}")
    if kind == "label":
        return store.add_label(person_id, memory_id, "label " + uuid4().hex)
    assert kind == "sticker"
    return store.add_sticker(person_id, photo_id, "*", 100, 100, 80)


def ids_shown(memory: MemoryModel, kind: str) -> set[str]:
    if kind == "sticker":
        return {s.id for x in memory.media for s in x.stickers}
    listed = {"media": memory.media, "memo": memory.memos, "voice": memory.voices, "place": memory.places,
              "label": memory.labels}[kind]  # fmt: skip
    return {x.id for x in listed}


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "data")


# ---- taking away what others added ------------------------------------------------------------

# Every pair of roles: may the first remove what the second added? Anyone their own; the creator anything; a
# co-creator anything but the creator's; a moderator what moderators and contributors added; a contributor nothing of
# anyone else's.
REMOVAL_RULES: list[tuple[str, str, bool]] = [
    ("creator", "creator", True),
    ("creator", "co-creator", True),
    ("creator", "moderator", True),
    ("creator", "contributor", True),
    ("co-creator", "creator", False),
    ("co-creator", "co-creator", True),
    ("co-creator", "co-creator-2", True),
    ("co-creator", "moderator", True),
    ("co-creator", "contributor", True),
    ("moderator", "creator", False),
    ("moderator", "co-creator", False),
    ("moderator", "moderator", True),
    ("moderator", "moderator-2", True),
    ("moderator", "contributor", True),
    ("contributor", "creator", False),
    ("contributor", "co-creator", False),
    ("contributor", "moderator", False),
    ("contributor", "contributor", True),
    ("contributor", "contributor-2", False),
]


@pytest.mark.parametrize(("actor", "owner", "is_allowed"), REMOVAL_RULES)
def test_who_may_remove_an_account_someone_wrote_follows_their_roles(
    store: Store, actor: str, owner: str, is_allowed: bool
) -> None:
    memory_id, people = party(store)
    voice_id = store.add_voice(people[owner], memory_id, "How I remember it")

    if is_allowed:
        store.set_removed(people[actor], "voice", voice_id, True)
        assert voice_id not in ids_shown(memory_as(store, people["creator"], memory_id), "voice")
        # Putting it back follows the same rule.
        store.set_removed(people[actor], "voice", voice_id, False)
        assert voice_id in ids_shown(memory_as(store, people["creator"], memory_id), "voice")
    else:
        with pytest.raises(NotAllowedError, match="Only whoever added that"):
            store.set_removed(people[actor], "voice", voice_id, True)
        assert voice_id in ids_shown(memory_as(store, people["creator"], memory_id), "voice")


@pytest.mark.parametrize("kind", ["media", "memo", "voice", "place", "label", "sticker"])
def test_every_kind_of_thing_follows_the_removal_rules(store: Store, kind: str) -> None:
    memory_id, people = party(store)
    photo_id = store.add_media(people["creator"], memory_id, "base.jpg", "image/jpeg", picture())
    by_contributor = add_one(store, kind, people["contributor"], memory_id, photo_id)
    by_moderator = add_one(store, kind, people["moderator"], memory_id, photo_id)

    # A contributor may not take away a moderator's, nor another contributor's.
    for actor, item in ((people["contributor"], by_moderator), (people["contributor-2"], by_contributor)):
        with pytest.raises(NotAllowedError):
            store.set_removed(actor, kind, item, True)
    # A moderator may take away a contributor's.
    store.set_removed(people["moderator"], kind, by_contributor, True)

    shown = ids_shown(memory_as(store, people["creator"], memory_id), kind)
    assert by_contributor not in shown
    assert by_moderator in shown


def test_a_photos_adder_may_not_remove_a_sticker_someone_else_put_on_it(store: Store) -> None:
    memory_id, people = party(store)
    photo_id = store.add_media(people["contributor"], memory_id, "mine.jpg", "image/jpeg", picture())
    sticker_id = store.add_sticker(people["contributor-2"], photo_id, "*", 100, 100, 80)

    with pytest.raises(NotAllowedError):
        store.set_removed(people["contributor"], "sticker", sticker_id, True)
    store.set_removed(people["contributor-2"], "sticker", sticker_id, True)

    assert sticker_id not in ids_shown(memory_as(store, people["creator"], memory_id), "sticker")


def test_only_the_creator_removes_and_puts_back_the_whole_memory(store: Store) -> None:
    memory_id, people = party(store)

    for name in ("co-creator", "moderator", "contributor"):
        with pytest.raises(NotAllowedError, match="Only the memory's creator can remove the whole memory"):
            store.set_removed(people[name], "memory", memory_id, True)
    store.set_removed(people["creator"], "memory", memory_id, True)
    assert all(m.id != memory_id for m in store.state(people["co-creator"]).memories)

    with pytest.raises(NotAllowedError):
        store.set_removed(people["co-creator"], "memory", memory_id, False)
    store.set_removed(people["creator"], "memory", memory_id, False)
    assert any(m.id == memory_id for m in store.state(people["co-creator"]).memories)


def test_someone_no_longer_in_the_memory_counts_as_a_contributor(store: Store) -> None:
    memory_id, people = party(store)
    voice_id = store.add_voice(people["co-creator"], memory_id, "I was here")
    with pytest.raises(NotAllowedError):
        store.set_removed(people["moderator"], "voice", voice_id, True)

    store.leave_memory(people["co-creator"], memory_id, is_taking_contributions=False)

    store.set_removed(people["moderator"], "voice", voice_id, True)
    assert voice_id not in ids_shown(memory_as(store, people["creator"], memory_id), "voice")


# ---- taking people out ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("actor", "target", "is_allowed"),
    [(actor, target, is_allowed) for actor, target, is_allowed in REMOVAL_RULES
     if target != "creator" and actor != target],
)  # fmt: skip
def test_who_may_take_someone_else_out_of_a_memory_follows_their_roles(
    store: Store, actor: str, target: str, is_allowed: bool
) -> None:
    memory_id, people = party(store)

    if is_allowed:
        store.untag_person(people[actor], memory_id, people[target])
        assert people[target] not in {t.person for t in memory_as(store, people["creator"], memory_id).people}
        assert all(m.id != memory_id for m in store.state(people[target]).memories)
    else:
        with pytest.raises(NotAllowedError, match="take someone else out"):
            store.untag_person(people[actor], memory_id, people[target])
        assert people[target] in {t.person for t in memory_as(store, people["creator"], memory_id).people}


def test_a_contributor_may_not_take_out_someone_they_tagged_themselves(store: Store) -> None:
    memory_id, people = party(store)
    friend = visitor(store, "friend")
    store.tag_person(people["contributor"], memory_id, friend, None, None)

    with pytest.raises(NotAllowedError):
        store.untag_person(people["contributor"], memory_id, friend)


def test_the_creator_stays_in_the_memory_whoever_tries_to_take_them_out(store: Store) -> None:
    memory_id, people = party(store)

    for name in ("co-creator", "moderator", "contributor"):
        with pytest.raises(NotAllowedError, match="The memory's creator stays in it"):
            store.untag_person(people[name], memory_id, people["creator"])
    with pytest.raises(NotAllowedError, match="The creator stays in a memory"):
        store.untag_person(people["creator"], memory_id, people["creator"])

    assert people["creator"] in {t.person for t in memory_as(store, people["co-creator"], memory_id).people}


def test_taking_yourself_out_leaves_the_memory_and_keeps_what_you_added(store: Store) -> None:
    memory_id, people = party(store)
    voice_id = store.add_voice(people["contributor"], memory_id, "Mine")

    store.untag_person(people["contributor"], memory_id, people["contributor"])

    memory = memory_as(store, people["creator"], memory_id)
    assert people["contributor"] not in {t.person for t in memory.people}
    assert voice_id in ids_shown(memory, "voice")


# ---- running the memory: renaming, re-dating, roles -------------------------------------------------------


@pytest.mark.parametrize(("name", "is_allowed"), [("creator", True), ("co-creator", True), ("moderator", False),
                                                  ("contributor", False)])  # fmt: skip
def test_only_the_creator_and_co_creators_rename_and_re_date_a_memory(store: Store, name: str, is_allowed: bool) -> None:
    memory_id, people = party(store)
    store.add_media(people["contributor"], memory_id, "dated.jpg", "image/jpeg", picture("2026-07-04"))

    if is_allowed:
        store.edit_memory(people[name], memory_id, "Renamed by " + name, "month", "2026-08-20", None)
        memory = memory_as(store, people["contributor"], memory_id)
        assert (memory.title, memory.day, memory.precision) == ("Renamed by " + name, "2026-08-01", "month")
        store.use_photo_days(people[name], memory_id)
        assert memory_as(store, people["contributor"], memory_id).day == "2026-07-04"
    else:
        with pytest.raises(NotAllowedError, match="Only the memory's creator or a co-creator can rename or re-date"):
            store.edit_memory(people[name], memory_id, "Renamed by " + name, None, None, None)
        with pytest.raises(NotAllowedError, match="re-date it"):
            store.use_photo_days(people[name], memory_id)
        memory = memory_as(store, people["contributor"], memory_id)
        assert memory.title.startswith("Beach day ")
        assert (memory.day, memory.precision) == ("2026-11-14", "day")


@pytest.mark.parametrize(("name", "is_allowed"), [("creator", True), ("co-creator", True), ("moderator", False),
                                                  ("contributor", False)])  # fmt: skip
def test_only_the_creator_and_co_creators_choose_roles(store: Store, name: str, is_allowed: bool) -> None:
    memory_id, people = party(store)

    if is_allowed:
        store.set_role(people[name], memory_id, people["contributor-2"], "moderator")
    else:
        with pytest.raises(NotAllowedError, match="choose co-creators and moderators"):
            store.set_role(people[name], memory_id, people["contributor-2"], "moderator")

    roles = {t.person: t.role for t in memory_as(store, people["creator"], memory_id).people}
    assert roles[people["contributor-2"]] == ("moderator" if is_allowed else "contributor")


def test_a_role_change_shows_for_everyone_in_the_memory_and_takes_effect(store: Store) -> None:
    memory_id, people = party(store)
    voice_id = store.add_voice(people["contributor-2"], memory_id, "Theirs")
    with pytest.raises(NotAllowedError):
        store.set_removed(people["contributor"], "voice", voice_id, True)

    store.set_role(people["co-creator"], memory_id, people["contributor"], "moderator")

    roles = {t.person: t.role for t in memory_as(store, people["contributor-2"], memory_id).people}
    assert roles[people["contributor"]] == "moderator"
    store.set_removed(people["contributor"], "voice", voice_id, True)
    # Made a contributor again, they lose it.
    store.set_role(people["creator"], memory_id, people["contributor"], "contributor")
    with pytest.raises(NotAllowedError):
        store.set_removed(people["contributor"], "voice", voice_id, False)


def test_the_creators_own_place_is_not_changed_by_a_role(store: Store) -> None:
    memory_id, people = party(store)

    with pytest.raises(NotAllowedError, match="stays its creator"):
        store.set_role(people["co-creator"], memory_id, people["creator"], "contributor")
    assert memory_as(store, people["co-creator"], memory_id).keeper == people["creator"]


def test_a_role_must_be_one_of_the_three_and_the_person_must_be_in_the_memory(store: Store) -> None:
    memory_id, people = party(store)
    outsider = visitor(store, "outsider")

    with pytest.raises(BadRequestError):
        store.set_role(people["creator"], memory_id, people["contributor"], "creator")
    with pytest.raises(NotFoundError, match="not in this memory"):
        store.set_role(people["creator"], memory_id, outsider, "moderator")
    with pytest.raises(NotFoundError):
        store.set_role(outsider, memory_id, people["contributor"], "moderator")


def test_a_memory_shows_who_runs_it_and_everyones_role(store: Store) -> None:
    memory_id, people = party(store)

    memory = memory_as(store, people["contributor"], memory_id)

    assert memory.keeper == people["creator"] == memory.created_by
    roles = {t.person: t.role for t in memory.people}
    assert set(roles) == set(people.values())
    assert {name: roles[people[name]] for name in ROLE_OF_NAME if name != "creator"} == {
        name: role for name, role in ROLE_OF_NAME.items() if name != "creator"
    }


# ---- stickers --------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["creator", "co-creator", "moderator", "contributor"])
def test_only_whoever_placed_a_sticker_moves_or_resizes_it(store: Store, name: str) -> None:
    memory_id, people = party(store)
    photo_id = store.add_media(people[name], memory_id, "photo.jpg", "image/jpeg", picture())
    sticker_id = store.add_sticker(people["contributor-2"], photo_id, "*", 100, 100, 80)

    with pytest.raises(NotAllowedError, match="Only whoever placed a sticker can move it"):
        store.move_sticker(people[name], sticker_id, 300, 300, 200)
    store.move_sticker(people["contributor-2"], sticker_id, 310, 320, 120)

    sticker = next(s for x in memory_as(store, people["creator"], memory_id).media for s in x.stickers)
    assert (sticker.x, sticker.y, sticker.size) == (310, 320, 120)


# ---- an older store --------------------------------------------------------------------------------


def test_a_store_from_before_roles_reads_its_creator_as_the_keeper_and_everyone_else_as_contributors(
    tmp_path: Path,
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    with sqlite3.connect(data / "memories.sqlite3") as db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO people (id, name, is_owner, color, created_at, joined_at, user_id) VALUES "
                   "('p1', 'Ana', 0, '#000', '2026-01-01', '2026-01-01', 'u-ana'), "
                   "('p2', 'Ben', 0, '#000', '2026-01-02', '2026-01-02', 'u-ben')")  # fmt: skip
        db.execute("INSERT INTO memories (id, title, day, created_by, created_at) "
                   "VALUES ('m1', 'Old one', '2025-05-05', 'p1', '2026-01-03')")  # fmt: skip
        db.execute("INSERT INTO memory_people (memory_id, person_id, added_by, added_at) VALUES "
                   "('m1', 'p1', 'p1', '2026-01-03'), ('m1', 'p2', 'p1', '2026-01-03')")  # fmt: skip

    store = Store(data)

    memory = memory_as(store, "p2", "m1")
    assert memory.keeper == "p1"
    assert {t.person: t.role for t in memory.people} == {"p1": "contributor", "p2": "contributor"}
    assert not any(p.has_left for p in store.state("p2").people)
    with pytest.raises(NotAllowedError):
        store.edit_memory("p2", "m1", "Mine now", None, None, None)
    store.edit_memory("p1", "m1", "Still the creator's", None, None, None)
    assert memory_as(store, "p2", "m1").title == "Still the creator's"
