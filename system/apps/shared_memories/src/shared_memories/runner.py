"""Friends build shared memories together: photos, videos, voice memos and each person's own account of what happened..

Services run from /home/user/workspace (the repo root). Conventions:

- Persistent state (anything written and read across runs -- cursors,
  caches, snapshots, user records): read and write it under ``DATA_DIR``
  (defined below), never a hardcoded ``data/.apps/shared-memories/`` at the
  call site. ``DATA_DIR`` defaults to ``data/.apps/shared-memories/`` but
  honors the ``SHARED_MEMORIES_DATA_DIR`` env var, so an editing agent can point a
  throwaway instance at a *copy* of the data instead of the live store
  (see the update-app skill). Do NOT use ``Path(__file__)``-based
  paths for state -- the bug to avoid is one process writing to
  ``/home/user/workspace/data/.apps/...`` while another reads from
  ``/home/user/workspace/system/apps/<pkg>/data/...``.
- Static assets shipped alongside this file (templates, default
  configs, bundled JSON): ``Path(__file__).parent / "assets/..."`` is
  fine and is the right pattern.
- Listen port: bind ``PORT`` (defined below), which defaults to this
  app's assigned port but honors the ``SHARED_MEMORIES_PORT`` env var, so
  an editing agent can boot a throwaway instance on a *spare* port
  alongside the live one (see the update-app skill). Never hardcode
  the port at the ``run_simple`` call.

This is a synchronous Flask app served by the threaded Werkzeug server.
The app owns its own browser origin (the forwarder routes
``http://shared-memories.<workspace-host>/`` straight to this port), so it serves
at ``/`` and root-absolute URLs, cookies, and service workers all work
unmodified -- nothing rewrites anything. Use ``flask_sock`` if you need
WebSockets.
"""

import base64
import hashlib
import json
import os
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from app_schema.api_schema import (
    DEFAULT_API_SCHEMA_PATH,
    RouteModels,
    RouteTable,
    SchemalessRoute,
    register_api_schema_route,
)
from app_schema.request_guard import install_request_guard
from app_schema.routes import error_response, model_response, parse_request_body
from flask import Flask, Response, abort, request, send_file
from imbue.imbue_common.frozen_model import FrozenModel
from imbue.imbue_common.logging import setup_logging
from loguru import logger
from pydantic import Field
from werkzeug.datastructures import FileStorage
from werkzeug.serving import run_simple
from workspace_layout.identity import IDENTITY_HEADER, parse_identity_header

from shared_memories.models import (
    EditMemoryRequest,
    ItemRequest,
    LeaveRequest,
    MoveStickerRequest,
    NewLabelRequest,
    NewMemoryRequest,
    NewPersonRequest,
    NewPlaceRequest,
    NewStickerRequest,
    PlaceResultsModel,
    RenameMeRequest,
    RoleRequest,
    StateModel,
    TagPersonRequest,
    TextRequest,
    UploadRequest,
)
from shared_memories.places import PlaceSearchError, search_places, town_at
from shared_memories.store import BadRequestError, MemoriesError, NotAllowedError, NotFoundError, Store

# Persistent state for this app lives under DATA_DIR. It defaults to
# ``data/.apps/shared-memories/`` but is overridable via the ``SHARED_MEMORIES_DATA_DIR`` env var
# so a throwaway instance can run against a *copy* of the data while editing --
# see the update-app skill. Always read/write state through DATA_DIR;
# never hardcode ``data/.apps/shared-memories/`` at a call site, or the override is
# bypassed. A writing call site should ``DATA_DIR.mkdir(parents=True,
# exist_ok=True)`` before writing.
DATA_DIR = Path(os.environ.get("SHARED_MEMORIES_DATA_DIR", "data/.apps/shared-memories"))

# Listen port. Defaults to this app's assigned port but is overridable via
# the ``SHARED_MEMORIES_PORT`` env var so an editing agent can boot a throwaway
# instance on a spare port next to the live one (see the update-app skill).
# Never hardcode the port at the ``run_simple`` call, or the override is bypassed.
PORT = int(os.environ.get("SHARED_MEMORIES_PORT", "8081"))

# The browser-side modules the workspace shell builds and every app serves from
# its own origin: the app contract (how a page talks to the shell framing it) and
# the element context menu (the right-click menu whose last rows hand the
# clicked element to a chat). A module import is a fetch without cookies, which
# the forwarder refuses across origins, so they are served here rather than from
# the shell. Relative to the repo root the service runs from, like DATA_DIR.
SHELL_STATIC_MODULES_DIR = Path("system/apps/system_interface/imbue/system_interface/static/_static")
# Static files shipped with the app: its one page, its script and its stylesheet.
ASSETS_DIR = Path(__file__).parent / "assets"
APP_FILES = {"app.js": "text/javascript", "app.css": "text/css"}
# The most one request may carry: a handful of phone videos.
MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024
HTTP_BAD_REQUEST = 400
HTTP_FORBIDDEN = 403
HTTP_NOT_FOUND = 404
HTTP_BAD_GATEWAY = 502
SHELL_STATIC_MODULE_NAMES = ('app_contract.js', 'context_menu.js')

# The script every page serves (keep it on every page): it connects the page to
# the shell, reports where the page is on the handshake so the shell can reopen
# this app's window at the same place, and installs the element context menu.
# A page visited outside the shell runs it harmlessly: nothing arrives, and the
# menu's Explain and Modify rows grey out.
SHELL_PAGE_SCRIPT_BODY = """
  import { connectToShell } from "/_static/app_contract.js";
  import { installElementContextMenu } from "/_static/context_menu.js";
  let handshake = null;
  const connection = connectToShell({
    onHandshake: (received) => {
      handshake = received;
      connection.location(location.pathname + location.search, document.title);
    },
  });
  installElementContextMenu({ connection, handshake: () => handshake });
"""
SHELL_PAGE_SCRIPT = f'<script type="module">{SHELL_PAGE_SCRIPT_BODY}</script>'


def inline_script_source(body: str) -> str:
    """The Content-Security-Policy source admitting one inline <script> whose body is exactly ``body``."""
    return "'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'"


# Every HTML page is served under this policy (the app is reachable from the
# internet once the workspace is shared): scripts only from this origin plus the
# inline blocks listed here by hash, fetches, sockets and images only from this
# origin, inline styles, frames of any http(s) page, no plugins. Anything else a
# page pulls in (a CDN script, Google Fonts, an image hosted elsewhere, a
# third-party API called from the browser) is blocked until its origin is added
# to the matching directive; a new inline <script> needs its
# ``inline_script_source`` added.
# The browser posts every block to ``/_csp-report`` below, which logs it on
# stderr (the supervisor log), so a blocked resource is never silent; the
# ``'report-sample'`` makes the browser include where a blocked inline script
# is and how it starts, since the report otherwise names it only as "inline".
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    f"script-src 'self' 'report-sample' {inline_script_source(SHELL_PAGE_SCRIPT_BODY)}; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; frame-src http: https:; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; "
    "report-uri /_csp-report"
)
BROWSER_EXTENSION_SCHEMES = ("chrome-extension:", "moz-extension:", "safari-web-extension:")


class HealthResponse(FrozenModel):
    """What the health probe answers."""

    status: str = Field(description="Always 'ok'")


# What every route exchanges, which the app's API document publishes and every parse and answer
# is checked against (build-app skill, "The app describes its own API"): a route that reads or
# answers JSON names its pydantic models here and uses ``parse_request_body`` and
# ``model_response``; a page, a file or a stream is declared schemaless with the reason.
_STATE = RouteModels(response_model=StateModel)


def _changes(request_model: type[FrozenModel] | None) -> RouteModels:
    """A route that changes something and answers everything the person can now see."""
    return RouteModels(request_model=request_model, response_model=StateModel)


_UPLOAD = RouteModels(request_model=UploadRequest, response_model=StateModel, is_body_parsed_by_view=True)

ROUTE_TABLE: RouteTable = {
    ("GET", "/"): SchemalessRoute(reason="the app's page"),
    ("GET", "/app/{name}"): SchemalessRoute(reason="the page's script or stylesheet"),
    ("GET", "/_static/{basename}"): SchemalessRoute(reason="a browser-side module the shell builds"),
    ("GET", "/health"): RouteModels(response_model=HealthResponse),
    ("POST", "/_csp-report"): SchemalessRoute(reason="the browser's report of what the page's policy blocked"),
    ("GET", "/api/state"): _STATE,
    ("PATCH", "/api/me"): _changes(RenameMeRequest),
    ("POST", "/api/me/photo"): _UPLOAD,
    ("DELETE", "/api/me/photo"): _STATE,
    ("POST", "/api/me/leave"): _changes(LeaveRequest),
    ("POST", "/api/me/welcome"): _changes(RenameMeRequest),
    ("POST", "/api/people"): _changes(NewPersonRequest),
    ("POST", "/api/memories"): _changes(NewMemoryRequest),
    ("PATCH", "/api/memories/{memory_id}"): _changes(EditMemoryRequest),
    ("POST", "/api/memories/{memory_id}/days-from-photos"): _STATE,
    ("POST", "/api/memories/{memory_id}/places-from-photos"): _STATE,
    ("POST", "/api/memories/{memory_id}/people"): _changes(TagPersonRequest),
    ("DELETE", "/api/memories/{memory_id}/people/{person_id}"): _STATE,
    ("POST", "/api/memories/{memory_id}/roles"): _changes(RoleRequest),
    ("POST", "/api/memories/{memory_id}/leave"): _changes(LeaveRequest),
    ("POST", "/api/memories/{memory_id}/media"): _UPLOAD,
    ("POST", "/api/memories/{memory_id}/memos"): _UPLOAD,
    ("POST", "/api/memories/{memory_id}/voices"): _changes(TextRequest),
    ("PATCH", "/api/voices/{voice_id}"): _changes(TextRequest),
    ("POST", "/api/memories/{memory_id}/places"): _changes(NewPlaceRequest),
    ("POST", "/api/memories/{memory_id}/labels"): _changes(NewLabelRequest),
    ("POST", "/api/media/{media_id}/stickers"): _changes(NewStickerRequest),
    ("PATCH", "/api/stickers/{sticker_id}"): _changes(MoveStickerRequest),
    ("POST", "/api/remove"): _changes(ItemRequest),
    ("POST", "/api/restore"): _changes(ItemRequest),
    ("GET", "/api/places/search"): RouteModels(response_model=PlaceResultsModel),
    ("GET", "/files/media/{media_id}/{variant}"): SchemalessRoute(reason="a photo or video, or a smaller copy of a photo"),
    ("GET", "/files/memo/{memo_id}"): SchemalessRoute(reason="a voice memo's recording"),
    ("GET", "/files/person/{person_id}/photo"): SchemalessRoute(reason="a person's photo of themselves"),
}

app = Flask("shared_memories", static_folder=None)
# Ahead of every route: a page of another site may not call this app, and a request no proxy vouched for is
# admitted from this machine alone.
install_request_guard(app, exempt_rules=frozenset())
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
# The app describes its own API: an OpenAPI document of every route below, served at the
# manifest's api_schema_path.
register_api_schema_route(
    app, DEFAULT_API_SCHEMA_PATH, title='Memolens', description="Friends build shared memories together: photos, videos, voice memos and each person's own account of what happened.", route_table=ROUTE_TABLE
)


@app.after_request
def add_content_security_policy(response: Response) -> Response:
    if response.mimetype == "text/html":
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
    return response


@lru_cache(maxsize=1)
def _store() -> Store:
    """The app's data, opened on first use (so importing this module touches nothing on disk)."""
    return Store(DATA_DIR)


def _me() -> str:
    """The id of the person this request comes from."""
    identity = parse_identity_header(request.headers.get(IDENTITY_HEADER))
    if identity.agent_id:
        raise NotAllowedError("Memolens is for people; a visiting agent has no memories here.")
    return _store().person_for(identity, is_change=request.method not in ("GET", "HEAD"))


def _state(person_id: str, made: str | None = None) -> Response:
    return model_response(_store().state(person_id, made))


@app.errorhandler(MemoriesError)
def refuse(error: MemoriesError) -> Response:
    if isinstance(error, NotFoundError):
        return error_response(str(error), HTTP_NOT_FOUND)
    if isinstance(error, NotAllowedError):
        return error_response(str(error), HTTP_FORBIDDEN)
    if isinstance(error, BadRequestError):
        return error_response(str(error), HTTP_BAD_REQUEST)
    return error_response(str(error), HTTP_BAD_REQUEST)


@app.route("/")
def index() -> Response:
    """The app's page."""
    page = (ASSETS_DIR / "app.html").read_text(encoding="utf-8")
    return Response(page.replace("<!--SHELL_PAGE_SCRIPT-->", SHELL_PAGE_SCRIPT), mimetype="text/html")


@app.route("/app/<name>")
def app_file(name: str) -> Response:
    """The page's script or stylesheet."""
    # The app's own files and nothing else, so this route can never read outside the assets directory.
    if name not in APP_FILES:
        abort(404)
    return send_file(ASSETS_DIR / name, mimetype=APP_FILES[name])


@app.route("/api/state")
def state() -> Response:
    """Everything the person asking can see: the memories they are in and the people they know here."""
    return _state(_me())


@app.route("/api/me", methods=["PATCH"])
def rename_me() -> Response:
    """Change what the person asking is called."""
    body = parse_request_body(RenameMeRequest)
    person_id = _me()
    _store().rename_me(person_id, body.name)
    return _state(person_id)


@app.route("/api/me/welcome", methods=["POST"])
def welcome_me() -> Response:
    """Finish a friend's first visit with what everyone should call them: a name, a nickname or a handle."""
    body = parse_request_body(RenameMeRequest)
    person_id = _me()
    _store().welcome_me(person_id, body.name)
    return _state(person_id)


@app.route("/api/me/photo", methods=["POST"])
def set_my_photo() -> Response:
    """Set the photo the person asking shows of themselves, sent as the one 'files' part of a multipart form."""
    person_id = _me()
    uploads = [upload for upload in request.files.getlist("files") if upload.filename]
    if len(uploads) != 1:
        raise BadRequestError("Send one photo.")
    _store().set_my_photo(person_id, uploads[0].filename or "", _saver(uploads[0]))
    return _state(person_id)


@app.route("/api/me/photo", methods=["DELETE"])
def remove_my_photo() -> Response:
    """Go back to showing an initial instead of a photo."""
    person_id = _me()
    _store().remove_my_photo(person_id)
    return _state(person_id)


@app.route("/api/people", methods=["POST"])
def add_person() -> Response:
    """Add a friend who has not opened the app yet, so they can be tagged."""
    body = parse_request_body(NewPersonRequest)
    person_id = _me()
    made = _store().add_person(person_id, body.name, body.email)
    return _state(person_id, made)


@app.route("/api/memories", methods=["POST"])
def add_memory() -> Response:
    """Start a memory."""
    body = parse_request_body(NewMemoryRequest)
    person_id = _me()
    made = _store().add_memory(person_id, body.title, body.precision, body.day, body.end_day, body.limits)
    return _state(person_id, made)


@app.route("/api/memories/<memory_id>", methods=["PATCH"])
def edit_memory(memory_id: str) -> Response:
    """Change a memory's title or the day it happened, or (its creator) who may add what to it."""
    body = parse_request_body(EditMemoryRequest)
    person_id = _me()
    _store().edit_memory(person_id, memory_id, body.title, body.precision, body.day, body.end_day, body.limits)
    return _state(person_id)


# The most towns one request looks up from photos; each lookup asks the place search over the network.
MAX_TOWNS_PER_REQUEST = 4


def _add_places_from_photos(person_id: str, memory_id: str) -> int:
    """Add the towns a memory's photos were taken in that none of its places covers yet; answers how many.
    The place search being down is no reason to fail what the person asked for, so that only stops the adding."""
    added = 0
    spots = _store().unplaced_spots(person_id, memory_id)
    for lat, lon in spots[:MAX_TOWNS_PER_REQUEST]:
        try:
            town = town_at(lat, lon)
        except PlaceSearchError:
            return added
        if town is not None:
            _store().add_place(person_id, memory_id, town.name, town.detail, town.lat, town.lon, town.raw, True)
            added += 1
    if len(spots) <= MAX_TOWNS_PER_REQUEST:
        _store().mark_places_checked(memory_id)
    return added


@app.route("/api/memories/<memory_id>/days-from-photos", methods=["POST"])
def use_photo_days(memory_id: str) -> Response:
    """Set when a memory happened from when its photos and videos were taken."""
    person_id = _me()
    _store().use_photo_days(person_id, memory_id)
    return _state(person_id)


@app.route("/api/memories/<memory_id>/places-from-photos", methods=["POST"])
def use_photo_places(memory_id: str) -> Response:
    """Add the towns a memory's photos were taken in."""
    person_id = _me()
    _add_places_from_photos(person_id, memory_id)
    return _state(person_id)


@app.route("/api/memories/<memory_id>/people", methods=["POST"])
def tag_person(memory_id: str) -> Response:
    """Tag someone as having been there, which lets them see the memory."""
    body = parse_request_body(TagPersonRequest)
    person_id = _me()
    _store().tag_person(person_id, memory_id, body.person_id, body.name, body.email)
    return _state(person_id)


@app.route("/api/memories/<memory_id>/people/<person_id>", methods=["DELETE"])
def untag_person(memory_id: str, person_id: str) -> Response:
    """Take someone out of a memory, after which they no longer see it."""
    me = _me()
    _store().untag_person(me, memory_id, person_id)
    return _state(me)


@app.route("/api/memories/<memory_id>/roles", methods=["POST"])
def set_role(memory_id: str) -> Response:
    """Make someone in a memory a co-creator, a moderator, or a contributor again (its creator or a co-creator)."""
    body = parse_request_body(RoleRequest)
    me = _me()
    _store().set_role(me, memory_id, body.person_id, body.role)
    return _state(me)


@app.route("/api/memories/<memory_id>/leave", methods=["POST"])
def leave_memory(memory_id: str) -> Response:
    """Leave a memory, keeping what you added there or taking it with you, erased."""
    body = parse_request_body(LeaveRequest)
    me = _me()
    _store().leave_memory(me, memory_id, body.is_taking_contributions)
    return _state(me)


@app.route("/api/me/leave", methods=["POST"])
def leave_memolens() -> Response:
    """Leave Memolens: out of every memory, the ones you keep handed on, and what you added kept or erased."""
    body = parse_request_body(LeaveRequest)
    me = _me()
    _store().leave_memolens(me, body.is_taking_contributions)
    return _state(me)


def _saver(upload: FileStorage) -> Callable[[Path], None]:
    def save(path: Path) -> None:
        upload.save(path)

    return save


@app.route("/api/memories/<memory_id>/media", methods=["POST"])
def add_media(memory_id: str) -> Response:
    """Add photos and videos to a memory, sent as the 'files' parts of a multipart form."""
    person_id = _me()
    uploads = [upload for upload in request.files.getlist("files") if upload.filename]
    if not uploads:
        raise BadRequestError("Choose at least one photo or video.")
    made = None
    for upload in uploads:
        made = _store().add_media(person_id, memory_id, upload.filename or "", upload.mimetype or "", _saver(upload))
    _add_places_from_photos(person_id, memory_id)
    return _state(person_id, made)


@app.route("/api/memories/<memory_id>/memos", methods=["POST"])
def add_memo(memory_id: str) -> Response:
    """Add a voice memo to a memory: one 'files' part, with its 'duration' and its 'peaks'."""
    person_id = _me()
    uploads = [upload for upload in request.files.getlist("files") if upload.filename]
    if len(uploads) != 1:
        raise BadRequestError("Send one recording.")
    upload = uploads[0]
    try:
        duration = float(request.form.get("duration", "0") or 0)
        peaks = json.loads(request.form.get("peaks", "[]") or "[]")
    except ValueError as e:
        raise BadRequestError("The recording's length and shape could not be read.") from e
    if not isinstance(peaks, list) or not all(isinstance(p, int | float) for p in peaks):
        raise BadRequestError("The recording's shape must be a list of numbers.")
    made = _store().add_memo(
        person_id, memory_id, upload.filename or "", upload.mimetype or "", duration, peaks, _saver(upload)
    )
    return _state(person_id, made)


@app.route("/api/memories/<memory_id>/voices", methods=["POST"])
def add_voice(memory_id: str) -> Response:
    """Add the person's own account of a memory."""
    body = parse_request_body(TextRequest)
    person_id = _me()
    made = _store().add_voice(person_id, memory_id, body.text)
    return _state(person_id, made)


@app.route("/api/voices/<voice_id>", methods=["PATCH"])
def edit_voice(voice_id: str) -> Response:
    """Change an account the person wrote."""
    body = parse_request_body(TextRequest)
    person_id = _me()
    _store().edit_voice(person_id, voice_id, body.text)
    return _state(person_id)


@app.route("/api/memories/<memory_id>/places", methods=["POST"])
def add_place(memory_id: str) -> Response:
    """Add a place a memory happened at."""
    body = parse_request_body(NewPlaceRequest)
    person_id = _me()
    made = _store().add_place(person_id, memory_id, body.name, body.detail, body.lat, body.lon, body.raw)
    return _state(person_id, made)


@app.route("/api/memories/<memory_id>/labels", methods=["POST"])
def add_label(memory_id: str) -> Response:
    """Add a label to a memory."""
    body = parse_request_body(NewLabelRequest)
    person_id = _me()
    made = _store().add_label(person_id, memory_id, body.name)
    return _state(person_id, made)


@app.route("/api/media/<media_id>/stickers", methods=["POST"])
def add_sticker(media_id: str) -> Response:
    """Put a sticker on a photo."""
    body = parse_request_body(NewStickerRequest)
    person_id = _me()
    made = _store().add_sticker(person_id, media_id, body.value, body.x, body.y, body.size)
    return _state(person_id, made)


@app.route("/api/stickers/<sticker_id>", methods=["PATCH"])
def move_sticker(sticker_id: str) -> Response:
    """Move or resize a sticker."""
    body = parse_request_body(MoveStickerRequest)
    person_id = _me()
    _store().move_sticker(person_id, sticker_id, body.x, body.y, body.size)
    return _state(person_id)


@app.route("/api/remove", methods=["POST"])
def remove_item() -> Response:
    """Remove one thing from a memory, or a whole memory. Nothing is erased, so it can be put back."""
    body = parse_request_body(ItemRequest)
    person_id = _me()
    _store().set_removed(person_id, body.kind, body.id, True)
    return _state(person_id)


@app.route("/api/restore", methods=["POST"])
def restore_item() -> Response:
    """Put back something that was removed."""
    body = parse_request_body(ItemRequest)
    person_id = _me()
    _store().set_removed(person_id, body.kind, body.id, False)
    return _state(person_id)


@app.route("/api/places/search")
def find_places() -> Response:
    """Look a place up by name; the 'q' query parameter is what to search for."""
    _me()
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return model_response(PlaceResultsModel(places=[]))
    try:
        return model_response(PlaceResultsModel(places=search_places(query)))
    except PlaceSearchError as e:
        return error_response(str(e), HTTP_BAD_GATEWAY)


@app.route("/files/media/<media_id>/<variant>")
def media_file(media_id: str, variant: str) -> Response:
    """A photo or video as it was added ('original'), or a photo's smaller copy ('display', 'thumb')."""
    path, mime, name = _store().media_file(_me(), media_id, variant)
    if not path.is_file():
        abort(404)
    response = send_file(
        path, mimetype=mime, conditional=True, download_name=name, as_attachment=request.args.get("download") == "1"
    )
    response.headers["Cache-Control"] = "private, max-age=86400"
    return response


@app.route("/files/person/<person_id>/photo")
def person_photo(person_id: str) -> Response:
    """A person's photo of themselves."""
    _me()
    response = send_file(_store().person_photo(person_id), mimetype="image/jpeg", conditional=True)
    response.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    return response


@app.route("/files/memo/<memo_id>")
def memo_file(memo_id: str) -> Response:
    """A voice memo's recording."""
    path, mime = _store().memo_file(_me(), memo_id)
    if not path.is_file():
        abort(404)
    response = send_file(path, mimetype=mime, conditional=True)
    response.headers["Cache-Control"] = "private, max-age=86400"
    return response


@app.route("/_csp-report", methods=["POST"])
def content_security_policy_report() -> Response:
    """Where the browser reports what the page's security policy blocked."""
    body = request.get_json(force=True, silent=True)
    report = body.get("csp-report") if isinstance(body, dict) else None
    if not isinstance(report, dict):
        return Response(status=204)
    blocked, page, source, directive, line, sample = (
        str(report.get(key, ""))[:500]
        for key in ("blocked-uri", "document-uri", "source-file", "effective-directive", "line-number", "script-sample")
    )
    # A block caused by a browser extension is the policy doing its job and is not logged.
    if blocked.startswith(BROWSER_EXTENSION_SCHEMES) or source.startswith(BROWSER_EXTENSION_SCHEMES):
        return Response(status=204)
    # An inline script or style is reported as "inline": say where it is and how it starts instead.
    where = f" at {source}:{line}" if source and line else ""
    starting = f" starting {sample!r}" if sample else ""
    remedy = (
        "add its inline_script_source to CONTENT_SECURITY_POLICY if the page needs it"
        if blocked == "inline"
        else "add its origin to CONTENT_SECURITY_POLICY if the page needs it"
    )
    logger.error(
        "Content-Security-Policy blocked {!r} on {!r} ({}){}{}; {}", blocked, page, directive, where, starting, remedy
    )
    return Response(status=204)


@app.route("/_static/<basename>")
def shell_module(basename: str) -> Response:
    """One of the two browser-side modules the workspace shell builds and every app serves from its own origin."""
    # The two shell-built modules and nothing else: a name that is not one of
    # them is a 404, so this route can never read outside that directory.
    if basename not in SHELL_STATIC_MODULE_NAMES:
        abort(404)
    module_path = SHELL_STATIC_MODULES_DIR / basename
    if not module_path.is_file():
        abort(404)
    # Flask resolves a relative path against the app's own directory, not the cwd.
    return send_file(module_path.absolute(), mimetype="text/javascript")


@app.route("/health")
def health() -> Response:
    """Whether the app is up."""
    return model_response(HealthResponse(status="ok"))


def main() -> None:
    setup_logging()
    run_simple(
        "127.0.0.1", PORT, app, threaded=True, use_reloader=False, use_debugger=False
    )


if __name__ == "__main__":
    main()
