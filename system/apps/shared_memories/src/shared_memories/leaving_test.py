"""Leaving a memory, and leaving Memolens: what stays and what goes with the person, files on disk included, and who
a memory passes to when the person who kept it leaves.

Everything runs against a real store in a scratch folder, as several made-up people.
"""

import sqlite3
from pathlib import Path
from uuid import uuid4

import pytest
from workspace_layout.identity import RequestIdentity

from shared_memories.sharing_rules_test import ids_shown, memory_as, party, picture, sound, visitor
from shared_memories.store import NotAllowedError, NotFoundError, Store


@pytest.fixture
def data(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def store(data: Path) -> Store:
    return Store(data)


def memory_ids(store: Store, person_id: str) -> set[str]:
    return {m.id for m in store.state(person_id).memories}


def is_removed(data: Path, memory_id: str) -> bool:
    with sqlite3.connect(data / "memories.sqlite3") as db:
        return db.execute("SELECT deleted_at FROM memories WHERE id = ?", (memory_id,)).fetchone()[0] is not None


# ---- leaving one memory -------------------------------------------------------------------------------


def test_leaving_a_memory_and_keeping_what_you_added_leaves_it_there_with_your_name(store: Store, data: Path) -> None:
    memory_id, people = party(store)
    leaver = people["contributor"]
    voice_id = store.add_voice(leaver, memory_id, "Mine")
    photo_id = store.add_media(leaver, memory_id, "mine.jpg", "image/jpeg", picture())

    store.leave_memory(leaver, memory_id, is_taking_contributions=False)

    memory = memory_as(store, people["creator"], memory_id)
    assert leaver not in {t.person for t in memory.people}
    assert {v.id: v.by for v in memory.voices}[voice_id] == leaver
    assert {x.id: x.by for x in memory.media}[photo_id] == leaver
    assert (data / "files" / photo_id).is_dir()
    assert memory_id not in memory_ids(store, leaver)
    with pytest.raises(NotFoundError):
        store.add_voice(leaver, memory_id, "Back in?")


def test_leaving_a_memory_and_taking_what_you_added_erases_it_files_and_all(store: Store, data: Path) -> None:
    memory_id, people = party(store)
    leaver, other = people["moderator"], people["contributor"]
    their_photo = store.add_media(leaver, memory_id, "leaver.jpg", "image/jpeg", picture())
    sticker_on_their_photo = store.add_sticker(other, their_photo, "*", 100, 100, 80)
    their_memo = store.add_memo(leaver, memory_id, "m.m4a", "audio/mp4", 2.0, [0.5], sound)
    their_voice = store.add_voice(leaver, memory_id, "How I remember it")
    removed_voice = store.add_voice(leaver, memory_id, "Something I took back")
    store.set_removed(leaver, "voice", removed_voice, True)
    their_place = store.add_place(leaver, memory_id, "Pier", "", 34.0, -118.5, "{}")
    their_label = store.add_label(leaver, memory_id, "sunset")
    other_photo = store.add_media(other, memory_id, "other.jpg", "image/jpeg", picture())
    their_sticker = store.add_sticker(leaver, other_photo, "+", 120, 120, 80)
    other_voice = store.add_voice(other, memory_id, "And how I do")
    # What they added to another memory stays: they leave only this one.
    elsewhere = store.add_memory(people["creator"], "Elsewhere", "day", "2026-10-01", None)
    store.tag_person(people["creator"], elsewhere, leaver, None, None)
    voice_elsewhere = store.add_voice(leaver, elsewhere, "Still mine")

    store.leave_memory(leaver, memory_id, is_taking_contributions=True)

    memory = memory_as(store, people["creator"], memory_id)
    assert ids_shown(memory, "media") == {other_photo}
    assert ids_shown(memory, "sticker") == set()
    assert ids_shown(memory, "memo") == set()
    assert ids_shown(memory, "voice") == {other_voice}
    assert ids_shown(memory, "place") == set()
    assert ids_shown(memory, "label") == set()
    for gone in (data / "files" / their_photo, data / "derived" / their_photo, data / "files" / their_memo):
        assert not gone.exists()
    assert (data / "files" / other_photo).is_dir()
    # Erased, not marked removed: there is nothing left to put back.
    for kind, item in (("media", their_photo), ("voice", their_voice), ("voice", removed_voice),
                       ("sticker", sticker_on_their_photo), ("sticker", their_sticker), ("place", their_place),
                       ("label", their_label), ("memo", their_memo)):  # fmt: skip
        with pytest.raises(NotFoundError, match="That is not here"):
            store.set_removed(people["creator"], kind, item, False)
    assert voice_elsewhere in ids_shown(memory_as(store, people["creator"], elsewhere), "voice")


def test_taking_your_photos_re_dates_a_memory_whose_days_came_from_them(store: Store) -> None:
    memory_id, people = party(store)
    store.edit_memory(people["creator"], memory_id, None, "unknown", None, None)
    store.add_media(people["contributor"], memory_id, "first.jpg", "image/jpeg", picture("2026-07-01"))
    store.add_media(people["creator"], memory_id, "last.jpg", "image/jpeg", picture("2026-07-04"))
    before = memory_as(store, people["creator"], memory_id)
    assert (before.day, before.end_day, before.when_from_photos) == ("2026-07-01", "2026-07-04", True)

    store.leave_memory(people["contributor"], memory_id, is_taking_contributions=True)

    after = memory_as(store, people["creator"], memory_id)
    assert (after.day, after.end_day) == ("2026-07-04", None)


def test_the_creator_cannot_leave_a_memory_they_keep(store: Store) -> None:
    memory_id, people = party(store)

    with pytest.raises(NotAllowedError, match="leaving Memolens hands it on"):
        store.leave_memory(people["creator"], memory_id, is_taking_contributions=True)

    assert memory_id in memory_ids(store, people["creator"])


def test_a_co_creator_may_leave_and_the_memory_goes_on_without_them(store: Store) -> None:
    memory_id, people = party(store)

    store.leave_memory(people["co-creator"], memory_id, is_taking_contributions=False)

    assert memory_id not in memory_ids(store, people["co-creator"])
    assert memory_as(store, people["creator"], memory_id).keeper == people["creator"]


# ---- leaving Memolens ---------------------------------------------------------------------------------


def test_the_workspaces_owner_cannot_leave_memolens(store: Store) -> None:
    owner = store.person_for(RequestIdentity(owner=True))
    memory_id = store.add_memory(owner, "Owner's", "day", "2026-11-01", None)

    with pytest.raises(NotAllowedError, match="you can't leave it"):
        store.leave_memolens(owner, is_taking_contributions=False)

    assert memory_id in memory_ids(store, owner)


def test_each_memory_the_leaver_kept_passes_to_a_co_creator_then_a_moderator_then_whoever_was_tagged_first(
    store: Store, data: Path
) -> None:
    leaver = visitor(store, "leaver")
    first, second, moderator, co_creator = (visitor(store, name) for name in ("first", "second", "mod", "co"))

    def memory_with(*tagged: tuple[str, str]) -> str:
        memory_id = store.add_memory(leaver, "Memory " + uuid4().hex, "day", "2026-11-01", None)
        for person, role in tagged:
            store.tag_person(leaver, memory_id, person, None, None)
            store.set_role(leaver, memory_id, person, role)
        return memory_id

    to_co_creator = memory_with((first, "contributor"), (moderator, "moderator"), (co_creator, "co-creator"))
    to_moderator = memory_with((first, "contributor"), (moderator, "moderator"))
    to_first_tagged = memory_with((first, "contributor"), (second, "contributor"))
    with_nobody_else = memory_with()

    store.leave_memolens(leaver, is_taking_contributions=False)

    assert memory_as(store, co_creator, to_co_creator).keeper == co_creator
    assert memory_as(store, moderator, to_moderator).keeper == moderator
    handed = memory_as(store, first, to_first_tagged)
    assert (handed.keeper, handed.created_by) == (first, leaver)
    assert is_removed(data, with_nobody_else)
    assert memory_ids(store, leaver) == set()


def test_whoever_a_memory_passes_to_runs_it_as_its_creator(store: Store) -> None:
    leaver, heir, other = visitor(store, "leaver"), visitor(store, "heir"), visitor(store, "other")
    memory_id = store.add_memory(leaver, "Handed on", "day", "2026-11-01", None)
    store.tag_person(leaver, memory_id, heir, None, None)
    store.tag_person(leaver, memory_id, other, None, None)
    heir_voice = store.add_voice(heir, memory_id, "The heir's")
    with pytest.raises(NotAllowedError):
        store.edit_memory(heir, memory_id, "Not yet theirs", None, None, None)

    store.leave_memolens(leaver, is_taking_contributions=False)

    store.edit_memory(heir, memory_id, "Renamed by the heir", None, None, None)
    store.set_role(heir, memory_id, other, "co-creator")
    assert memory_as(store, other, memory_id).title == "Renamed by the heir"
    # A co-creator may not take away what the creator, now the heir, added.
    with pytest.raises(NotAllowedError):
        store.set_removed(other, "voice", heir_voice, True)
    store.set_removed(heir, "memory", memory_id, True)
    assert memory_id not in memory_ids(store, other)


def test_leaving_memolens_and_keeping_what_you_added_leaves_it_and_marks_you_as_left(store: Store, data: Path) -> None:
    memory_id, people = party(store)
    leaver = people["contributor"]
    store.set_my_photo(leaver, "me.jpg", picture())
    voice_id = store.add_voice(leaver, memory_id, "Mine")

    store.leave_memolens(leaver, is_taking_contributions=False)

    memory = memory_as(store, people["moderator"], memory_id)
    assert leaver not in {t.person for t in memory.people}
    assert {v.id: v.by for v in memory.voices}[voice_id] == leaver
    # Someone who only sees the memory still sees who wrote it, and that they left.
    known = {p.id: p for p in store.state(people["moderator"]).people}
    assert known[leaver].has_left
    assert known[leaver].photo is not None
    assert store.person_photo(leaver).is_file()


def test_leaving_memolens_and_taking_everything_erases_it_from_every_memory(store: Store, data: Path) -> None:
    memory_id, people = party(store)
    leaver = people["co-creator"]
    store.set_my_photo(leaver, "me.jpg", picture())
    photo_id = store.add_media(leaver, memory_id, "mine.jpg", "image/jpeg", picture())
    store.add_voice(leaver, memory_id, "Mine")
    # A memory they left earlier, keeping what they added there, loses it too.
    earlier = store.add_memory(people["creator"], "Earlier", "day", "2026-10-01", None)
    store.tag_person(people["creator"], earlier, leaver, None, None)
    earlier_label = store.add_label(leaver, earlier, "kept until now")
    store.leave_memory(leaver, earlier, is_taking_contributions=False)
    # And one they kept themselves passes on without what they added.
    theirs = store.add_memory(leaver, "Theirs", "day", "2026-09-01", None)
    store.tag_person(leaver, theirs, people["contributor"], None, None)
    their_voice = store.add_voice(leaver, theirs, "From the start")
    friend_voice = store.add_voice(people["contributor"], theirs, "From a friend")

    store.leave_memolens(leaver, is_taking_contributions=True)

    memory = memory_as(store, people["creator"], memory_id)
    assert all(x.by != leaver for x in [*memory.media, *memory.voices])
    assert earlier_label not in ids_shown(memory_as(store, people["creator"], earlier), "label")
    handed = memory_as(store, people["contributor"], theirs)
    assert handed.keeper == people["contributor"]
    assert ids_shown(handed, "voice") == {friend_voice} and their_voice not in ids_shown(handed, "voice")
    assert not (data / "files" / photo_id).exists()
    assert not (data / "files" / leaver).exists()
    with pytest.raises(NotFoundError, match="no photo"):
        store.person_photo(leaver)
    # The memory they started still names them, as having left, with no photo.
    known = {p.id: p for p in store.state(people["contributor"]).people}
    assert known[leaver].has_left and known[leaver].photo is None


def test_someone_who_left_memolens_is_back_once_they_change_something_not_while_a_page_of_theirs_only_looks(
    store: Store,
) -> None:
    memory_id, people = party(store)
    identity = RequestIdentity(owner=False, user_id="u-" + uuid4().hex, email=f"back-{uuid4().hex}@example.com")
    leaver = store.person_for(identity, is_change=True)
    store.tag_person(people["creator"], memory_id, leaver, None, None)
    # What they wrote keeps them named in the memory once they are out of it.
    store.add_voice(leaver, memory_id, "Before I go")
    store.leave_memolens(leaver, is_taking_contributions=False)

    def has_left() -> bool:
        return {p.id: p for p in store.state(people["creator"]).people}[leaver].has_left

    assert store.person_for(identity) == leaver
    assert has_left()

    assert store.person_for(identity, is_change=True) == leaver
    assert not has_left()
    assert memory_ids(store, leaver) == set()
