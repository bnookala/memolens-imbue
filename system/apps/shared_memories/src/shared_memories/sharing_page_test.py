"""The sharing rules as each person sees them on the page: the role picker the creator opens from a person's chip,
Remove only where the rules allow it, the two ways of leaving, the menu on your face (You, and the Friends panel with
its invite step), the home's filter, what a creator lets friends add, and a friend's first visit, on a wide screen and
on a phone.

The real app serves the real page on a spare port, over the test run's scratch store (``conftest.py``); each person
is a made-up friend arriving with the header a share's proxy stamps.
"""

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Final
from uuid import uuid4

import pytest
from PIL import Image
from playwright.sync_api import Browser, BrowserContext, Page, ViewportSize, expect, sync_playwright
from werkzeug.serving import make_server
from workspace_layout.identity import RequestIdentity

from shared_memories.runner import DATA_DIR, app
from shared_memories.store import Store

# The workspace's browser, Fortress (a Chromium fork), which Playwright cannot find by itself; this suite is its own
# pytest root, which the repo root's conftest and its browser do not reach. The flags keep it small: the workspace
# runs close to its memory cap.
FORTRESS_CHROMIUM_PATH: Final = Path("/opt/fortress/tilion-fortress/tilion")
BROWSER_ARGS: Final = ["--renderer-process-limit=1", "--js-flags=--max-old-space-size=320"]
WIDE: Final = ViewportSize(width=1280, height=900)
PHONE: Final = ViewportSize(width=393, height=852)


class Friend:
    """A made-up person with an account, and the header their requests carry."""

    def __init__(self, store: Store, name: str) -> None:
        user_id = "u-" + uuid4().hex
        email = f"{name.lower()}-{uuid4().hex}@example.com"
        self.id = store.person_for(RequestIdentity(owner=False, user_id=user_id, email=email))
        # Past their first visit, so no welcome stands in the way.
        store.welcome_me(self.id, name)
        self.headers = {"X-Imbue-Identity": json.dumps({"owner": False, "user_id": user_id, "email": email})}


class Gathering:
    """A memory with a creator, a co-creator, a moderator and two contributors, each of whom wrote how they remember it."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.creator, self.co_creator, self.moderator, self.contributor, self.other = (
            Friend(store, name) for name in ("Ada", "Ben", "Cleo", "Dev", "Eli")
        )
        self.title = "Lake weekend " + uuid4().hex[:8]
        self.memory_id = store.add_memory(self.creator.id, self.title, "day", "2026-08-15", None)
        for friend, role in ((self.co_creator, "co-creator"), (self.moderator, "moderator"),
                             (self.contributor, "contributor"), (self.other, "contributor")):  # fmt: skip
            store.tag_person(self.creator.id, self.memory_id, friend.id, None, None)
            store.set_role(self.creator.id, self.memory_id, friend.id, role)
        self.voices = {
            friend.id: store.add_voice(friend.id, self.memory_id, "How " + friend.id + " remembers it")
            for friend in (self.creator, self.co_creator, self.moderator, self.contributor, self.other)
        }

    def roles(self) -> dict[str, str]:
        memory = next(m for m in self.store.state(self.creator.id).memories if m.id == self.memory_id)
        return {t.person: t.role for t in memory.people}


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(executable_path=str(FORTRESS_CHROMIUM_PATH), args=BROWSER_ARGS)
        try:
            yield launched
        finally:
            launched.close()


@pytest.fixture(scope="module")
def app_url() -> Iterator[str]:
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=10)


@pytest.fixture
def gathering() -> Gathering:
    return Gathering(Store(DATA_DIR))


def open_as(browser: Browser, app_url: str, headers: dict[str, str], is_phone: bool = False) -> tuple[BrowserContext, Page, list[str]]:
    if is_phone:
        context = browser.new_context(viewport=PHONE, has_touch=True, is_mobile=True, extra_http_headers=headers)
    else:
        context = browser.new_context(viewport=WIDE, extra_http_headers=headers)
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(app_url + "/")
    page.wait_for_selector("#me-button .face", state="attached")
    return context, page, errors


def a_photo(path: Path) -> None:
    Image.new("RGB", (64, 48), (90, 140, 200)).save(path, "JPEG")


def open_memory(page: Page, memory_id: str) -> None:
    page.locator("#memory-" + memory_id).first.click()
    page.wait_for_selector(".c-rail, .titleline")


@pytest.mark.browser
def test_the_creator_picks_a_role_from_a_persons_chip_and_everyone_sees_it(
    browser: Browser, app_url: str, gathering: Gathering
) -> None:
    context, page, errors = open_as(browser, app_url, gathering.creator.headers)
    try:
        open_memory(page, gathering.memory_id)
        rail = page.locator(".c-rail")
        expect(rail.locator(".chip .role", has_text="co-creator")).to_have_count(1)
        expect(rail.locator(".chip .role", has_text="moderator")).to_have_count(1)
        # A menu on each of the four others, none on the creator's own chip, and no leaving for the creator.
        expect(rail.locator("[data-person]")).to_have_count(4)
        expect(rail.get_by_text("Leave this memory")).to_have_count(0)

        rail.locator(f'[data-person="{gathering.contributor.id}"]').click()
        dialog = page.locator("#dialog")
        expect(dialog.locator("h2")).to_have_text("Dev in this memory")
        expect(dialog.locator('[data-do="set-role"]')).to_have_count(3)
        expect(dialog.locator('[data-role="contributor"]')).to_contain_text("(now)")
        dialog.locator('[data-role="moderator"]').click()

        expect(page.locator("#toast")).to_contain_text("Dev is now a moderator")
        expect(rail.locator(".chip .role", has_text="moderator")).to_have_count(2)
        assert gathering.roles()[gathering.contributor.id] == "moderator"
        assert errors == []
    finally:
        context.close()


@pytest.mark.browser
def test_remove_shows_only_on_what_each_role_may_take_away(browser: Browser, app_url: str, gathering: Gathering) -> None:
    removable = {
        gathering.contributor: set(),
        gathering.moderator: {gathering.voices[gathering.contributor.id], gathering.voices[gathering.other.id]},
        gathering.co_creator: {gathering.voices[f.id] for f in (gathering.moderator, gathering.contributor, gathering.other)},
    }
    for friend, expected in removable.items():
        context, page, errors = open_as(browser, app_url, friend.headers)
        try:
            open_memory(page, gathering.memory_id)
            page.wait_for_selector(".c-section")
            shown = {
                link.get_attribute("data-remove", timeout=1000)
                for link in page.locator(".c-body [data-remove^='voice:']").all()
            }
            assert shown == {"voice:" + voice_id for voice_id in expected}, friend.id
            # Renaming is the creator's and the co-creators' alone.
            expect(page.locator(".c-hero [data-dialog=edit-memory]")).to_have_count(1 if friend is gathering.co_creator else 0)
            assert errors == []
        finally:
            context.close()


@pytest.mark.browser
def test_a_contributor_leaves_a_memory_taking_what_they_added(browser: Browser, app_url: str, gathering: Gathering) -> None:
    context, page, errors = open_as(browser, app_url, gathering.contributor.headers)
    try:
        open_memory(page, gathering.memory_id)
        page.locator(".c-rail").get_by_text("Leave this memory").click()
        dialog = page.locator("#dialog")
        expect(dialog).to_contain_text("You added 1 written account.")
        expect(dialog.locator('[data-do="leave-memory"]')).to_have_count(2)
        dialog.locator('[data-do="leave-memory"][data-take="1"]').click()

        expect(page.locator("#toast")).to_contain_text("You left, and took what you added")
        expect(page.locator("#memory-" + gathering.memory_id)).to_have_count(0)
        memory = next(m for m in gathering.store.state(gathering.creator.id).memories if m.id == gathering.memory_id)
        assert gathering.contributor.id not in {t.person for t in memory.people}
        assert gathering.voices[gathering.contributor.id] not in {v.id for v in memory.voices}
        assert errors == []
    finally:
        context.close()


@pytest.mark.browser
def test_on_a_phone_a_friend_leaves_memolens_keeping_what_they_added_and_the_owner_is_not_offered_it(
    browser: Browser, app_url: str, gathering: Gathering
) -> None:
    context, page, errors = open_as(browser, app_url, gathering.moderator.headers, is_phone=True)
    try:
        page.locator("#me-button").tap()
        page.locator('#face-menu [data-dialog="you"]').tap()
        page.locator('#dialog [data-dialog="leave-app"]').tap()
        dialog = page.locator("#dialog")
        expect(dialog.locator("h2")).to_have_text("Leave Memolens?")
        expect(dialog.locator('[data-do="leave-app"]')).to_have_count(2)
        assert page.evaluate("document.documentElement.scrollWidth") <= PHONE["width"]
        dialog.locator('[data-do="leave-app"][data-take="0"]').tap()

        expect(page.locator("#toast")).to_contain_text("You left Memolens")
        expect(page.locator("#memory-" + gathering.memory_id)).to_have_count(0)
        known = {p.id: p for p in gathering.store.state(gathering.creator.id).people}
        assert known[gathering.moderator.id].has_left
        memory = next(m for m in gathering.store.state(gathering.creator.id).memories if m.id == gathering.memory_id)
        assert gathering.voices[gathering.moderator.id] in {v.id for v in memory.voices}
        assert errors == []
    finally:
        context.close()

    context, page, errors = open_as(browser, app_url, {}, is_phone=True)
    try:
        page.locator("#me-button").tap()
        page.locator('#face-menu [data-dialog="you"]').tap()
        expect(page.locator("#dialog h2")).to_have_text("You")
        expect(page.locator('#dialog [data-dialog="leave-app"]')).to_have_count(0)
        assert errors == []
    finally:
        context.close()


def friend_rows(page: Page) -> list[str]:
    return [row.inner_text().replace("\n", " | ") for row in page.locator("#dialog .friend-row").all()]


def open_from_face(page: Page, choice: str) -> None:
    """Open You or Friends from the menu on your face."""
    page.locator("#me-button").click()
    expect(page.locator("#face-menu")).to_be_visible()
    page.locator(f'#face-menu [data-dialog="{choice}"]').click()


@pytest.mark.browser
def test_friends_come_first_pending_ones_say_so_a_name_saves_as_you_go_and_a_friend_shows_your_memories_together(
    browser: Browser, app_url: str, gathering: Gathering
) -> None:
    store = gathering.store
    picnic = "Picnic " + uuid4().hex[:8]
    picnic_id = store.add_memory(gathering.creator.id, picnic, "day", "2026-09-01", None)
    store.tag_person(gathering.creator.id, picnic_id, gathering.co_creator.id, None, None)
    newcomer = store.add_person(gathering.creator.id, "Gus", f"gus-{uuid4().hex}@example.com")
    store.tag_person(gathering.creator.id, picnic_id, newcomer, None, None)
    # Holds Ben's name in its title, but not Ben: a tap on Ben must not show it.
    benches_id = store.add_memory(gathering.creator.id, "Benches by the lake " + uuid4().hex[:8], "day", "2026-08-01", None)
    context, page, errors = open_as(browser, app_url, gathering.creator.headers)
    try:
        page.locator("#me-button").click()
        menu = page.locator("#face-menu")
        expect(menu.locator(".choice")).to_have_count(2)
        expect(menu).to_contain_text("Name, photo, settings")
        expect(menu).to_contain_text("1 pending")
        menu.locator('[data-dialog="friends"]').click()
        dialog = page.locator("#dialog")
        expect(dialog.locator("h2")).to_have_text("Friends")
        rows = friend_rows(page)
        # Most memories together first; someone who has not opened Memolens yet is Pending.
        assert rows[0].endswith("Ben | 2 memories together"), rows
        assert any(row.endswith("Cleo | 1 memory together") for row in rows), rows
        assert any(row.endswith("Gus (Pending) | 1 memory together") for row in rows), rows
        dialog.locator("#fr-find").fill("cle")
        assert [row.split(" | ")[-2] for row in friend_rows(page)] == ["Cleo"]
        dialog.locator("#fr-find").fill("")
        page.keyboard.press("Escape")

        # You: one name or nickname, saved on Enter, with no Save button; Done closes.
        open_from_face(page, "you")
        expect(dialog.locator("h2")).to_have_text("You")
        expect(dialog.locator('[data-do="pick-face"]')).to_have_count(1)
        expect(dialog).to_contain_text("nickname")
        dialog.locator("#me-name").fill("ada_l")
        dialog.locator("#me-name").press("Enter")
        expect(page.locator("#toast")).to_contain_text("Name saved")
        assert {p.id: p.name for p in store.state(gathering.creator.id).people}[gathering.creator.id] == "ada_l"
        dialog.locator('[data-do="done-me"]').click()
        expect(page.locator("#app")).not_to_have_class("dialog-open")
        page.locator("#me-button").click()
        expect(page.locator("#face-menu")).to_contain_text("ada_l")
        page.keyboard.press("Escape")

        # A name typed and then closed with Escape, never confirmed, is kept too.
        open_from_face(page, "you")
        dialog.locator("#me-name").fill("Ada Lovelace")
        page.keyboard.press("Escape")
        expect(page.locator("#app")).not_to_have_class("dialog-open")
        for _ in range(50):
            if {p.id: p.name for p in store.state(gathering.creator.id).people}[gathering.creator.id] == "Ada Lovelace":
                break
            page.wait_for_timeout(100)
        assert {p.id: p.name for p in store.state(gathering.creator.id).people}[gathering.creator.id] == "Ada Lovelace"

        # A friend's row shows the memories you share with them.
        open_from_face(page, "friends")
        dialog.locator(".friend-row", has_text="Ben").click()
        expect(page.locator("#app")).not_to_have_class("dialog-open")
        expect(page.locator("#search-box")).to_have_value("Ben")
        expect(page.locator("#memory-" + picnic_id).first).to_be_visible()
        expect(page.locator("#memory-" + gathering.memory_id).first).to_be_visible()
        expect(page.locator("#memory-" + benches_id)).to_have_count(0)
        # Typing in the search box is an ordinary search again, which finds the title.
        page.locator("#search-box").fill("Ben")
        expect(page.locator("#memory-" + benches_id).first).to_be_visible()
        assert errors == []
    finally:
        context.close()


@pytest.mark.browser
def test_on_a_phone_inviting_from_inside_a_memory_also_tags_the_friend_into_it(
    browser: Browser, app_url: str, gathering: Gathering
) -> None:
    context, page, errors = open_as(browser, app_url, gathering.contributor.headers, is_phone=True)
    try:
        open_memory(page, gathering.memory_id)
        page.locator("#me-button").tap()
        page.locator('#face-menu [data-dialog="friends"]').tap()
        dialog = page.locator("#dialog")
        dialog.locator('[data-dialog="invite"]').tap()
        expect(dialog.locator("h2")).to_have_text("Invite a friend")
        expect(dialog.locator(".invite-tag")).to_contain_text(gathering.title)
        expect(dialog).not_to_contain_text("press Share")
        assert page.evaluate("document.documentElement.scrollWidth") <= PHONE["width"]
        dialog.locator("#iv-name").fill("Fay")
        dialog.locator("#iv-email").fill(f"fay-{uuid4().hex}@example.com")
        dialog.locator('[data-do="invite"]').tap()

        expect(page.locator("#toast")).to_contain_text("Fay invited and tagged")
        expect(dialog.locator("h2")).to_have_text("Friends")
        assert any(row.endswith("Fay (Pending) | 1 memory together") for row in friend_rows(page))
        memory = next(m for m in gathering.store.state(gathering.creator.id).memories if m.id == gathering.memory_id)
        fay = {p.name: p.id for p in gathering.store.state(gathering.creator.id).people}["Fay"]
        assert any(t.person == fay and t.by == gathering.contributor.id for t in memory.people)
        assert errors == []
    finally:
        context.close()


@pytest.mark.browser
def test_the_home_title_filters_to_your_memories_or_ones_shared_with_you_and_remembers_the_choice(
    browser: Browser, app_url: str, gathering: Gathering
) -> None:
    store = gathering.store
    theirs = "Ben's barbecue " + uuid4().hex[:8]
    theirs_id = store.add_memory(gathering.co_creator.id, theirs, "day", "2026-07-04", None)
    store.tag_person(gathering.co_creator.id, theirs_id, gathering.creator.id, None, None)
    context, page, errors = open_as(browser, app_url, gathering.creator.headers)
    try:
        expect(page.locator(".show-title")).to_have_text("All memories")
        expect(page.locator("#memory-" + theirs_id)).to_have_count(1)
        page.locator(".show-pick").click()
        page.locator('.show-menu [data-show="mine"]').click()
        expect(page.locator(".show-title")).to_have_text("My memories")
        expect(page.locator("#memory-" + gathering.memory_id)).to_have_count(1)
        expect(page.locator("#memory-" + theirs_id)).to_have_count(0)

        page.reload()
        expect(page.locator(".show-title")).to_have_text("My memories")
        page.locator(".show-pick").click()
        page.locator('.show-menu [data-show="shared"]').click()
        expect(page.locator("#memory-" + theirs_id)).to_have_count(1)
        expect(page.locator("#memory-" + gathering.memory_id)).to_have_count(0)
        # A search looks through every memory, whatever the filter.
        page.locator("#search-box").fill(gathering.title)
        expect(page.locator("#memory-" + gathering.memory_id)).to_have_count(1)
        page.locator("#search-box").fill("")
        page.locator(".show-pick").click()
        page.locator('.show-menu [data-show="all"]').click()
        expect(page.locator("#memory-" + gathering.memory_id)).to_have_count(1)
        assert errors == []
    finally:
        context.close()


@pytest.mark.browser
def test_a_creator_keeps_tagging_and_stickers_back_when_starting_a_memory_and_friends_are_not_offered_them(
    browser: Browser, app_url: str, gathering: Gathering
) -> None:
    store = gathering.store
    title = "Quiz night " + uuid4().hex[:8]
    context, page, errors = open_as(browser, app_url, gathering.creator.headers)
    try:
        page.locator("#plus").click()
        page.locator('#menu [data-dialog="new-memory"]').click()
        dialog = page.locator("#dialog")
        expect(dialog.locator("#limits-summary")).to_have_text("Everyone can add everything")
        expect(dialog.locator("#limits")).to_be_hidden()
        dialog.locator(".limits-row").click()
        dialog.locator('[data-limit="tags"]').select_option("creator")
        dialog.locator('[data-limit="stickers"]').select_option("co-creators")
        expect(dialog.locator("#limits-summary")).to_have_text("Stickers: co-creators; Tagging friends: just me")
        dialog.locator("#nm-title").fill(title)
        dialog.locator('[data-do="create-memory"]').click()
        expect(page.locator("#app")).not_to_have_class("dialog-open")
        made = next(m for m in store.state(gathering.creator.id).memories if m.title == title)
        assert (made.limits.tags, made.limits.stickers, made.limits.media) == ("creator", "co-creators", "everyone")
        assert errors == []
    finally:
        context.close()
    store.tag_person(gathering.creator.id, made.id, gathering.contributor.id, None, None)
    store.add_media(gathering.creator.id, made.id, "q.jpg", "image/jpeg", a_photo)

    context, page, errors = open_as(browser, app_url, gathering.contributor.headers, is_phone=True)
    try:
        open_memory(page, made.id)
        expect(page.locator('[data-dialog="tag"]')).to_have_count(0)
        expect(page.locator("[data-tray]")).to_have_count(0)
        page.locator("#plus").tap()
        menu = page.locator("#menu")
        expect(menu).to_contain_text("Photos or videos")
        expect(menu).not_to_contain_text("Friend")
        expect(menu).not_to_contain_text("Sticker")
        assert errors == []
    finally:
        context.close()


@pytest.mark.browser
def test_a_friends_first_visit_says_who_invited_them_and_takes_a_nickname(browser: Browser, app_url: str, gathering: Gathering) -> None:
    store = gathering.store
    user_id = "u-" + uuid4().hex
    email = f"zed-{uuid4().hex}@example.com"
    zed = store.add_person(gathering.creator.id, "Zed Okafor", email)
    store.tag_person(gathering.creator.id, gathering.memory_id, zed, None, None)
    headers = {"X-Imbue-Identity": json.dumps({"owner": False, "user_id": user_id, "email": email})}
    context = browser.new_context(viewport=PHONE, has_touch=True, is_mobile=True, extra_http_headers=headers)
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto(app_url + "/")
        dialog = page.locator("#dialog")
        expect(dialog.locator("h2")).to_have_text("Welcome to Memolens")
        expect(dialog).to_contain_text("Ada invited you to “" + gathering.title + "”.")
        expect(dialog.locator("#wl-name")).to_have_value("Zed Okafor")
        dialog.locator("#wl-name").fill("zed#42")
        dialog.locator('[data-do="welcome-done"]').tap()
        expect(page.locator("#toast")).to_contain_text("Welcome, zed#42")
        assert store.state(zed).welcome is None
        assert {p.id: p.name for p in store.state(gathering.creator.id).people}[zed] == "zed#42"

        page.reload()
        page.wait_for_selector("#me-button .face", state="attached")
        page.wait_for_timeout(300)
        expect(page.locator("#app")).not_to_have_class("dialog-open")
        assert errors == []
    finally:
        context.close()
