---
title: "Memolens"
description: "Friends build shared memories together: photos, videos, voice memos, stickers, places, and each person's own account of what happened."
thumbnail: "template.svg"
version: v1
format: v2
---

# Memolens

This file is the manifest for the **Memolens** template (slug:
`memolens`). It is the one document a future agent reads to understand,
present, and adapt this template. If you are an agent in a workspace that was
created from this template, this file is your script: read all of it, then
follow "How to adapt it" below.

## What it is

Friends build shared memories together: photos, videos, voice memos, stickers, places, and each person's own account of what happened.

Memolens is a place where friends build shared memories together. A memory is a
page for one moment (a beach day, a birthday dinner, a summer abroad): everyone
who was there adds their own photos and videos, a voice memo, a few words on how
they remember it, stickers on the photos, places and labels, and the memory
shows who added what. Memories sit on a timeline and a calendar; a person sees a
memory exactly when they are tagged in it. It runs as one app in the owner's
Imbue Studio workspace, so the photos stay in that workspace, and friends reach
it through the workspace's own sharing, signed in with their Imbue account. It
has a phone layout (under 700 px wide) and a wide layout, where a memory opens
as a full page with a Story view and a Scrapbook view.

## How it works

The snapshot includes these paths (each is a repo-root-relative path copied
from the original agent onto a clean default-workspace-template base):

- `system/apps/shared_memories`
- `system/supervisord.conf.d/shared-memories.conf`

- `system/apps/shared_memories` -- the app: a Flask server (`runner.py`: the
  page at `/`, everything it shows from `/api/state`, every change through the
  routes listed at `/api/schema`), its data layer (`store.py`: one SQLite file
  plus the uploaded files, and the rules for who sees and changes what), place
  search (`places.py`, through Photon over OpenStreetMap, no key), photo dates
  and places read from the photos themselves (`photo_meta.py`), and the page
  itself (`assets/`: one HTML page, its script and stylesheet). Its `README.md`
  describes the rules in full; its `LICENSE` is MIT for this code; its
  `screenshots/` are the README's pictures, taken from made-up data.
- `system/supervisord.conf.d/shared-memories.conf` -- the supervisord program
  `shared-memories`, which syncs the app's own venv (`uv sync --locked`),
  registers it with `system/scripts/forward_port.py` (manifest
  `system/apps/shared_memories/app.toml`, `http://localhost:8081`) and runs the
  server on port 8081 (`SHARED_MEMORIES_PORT` overrides it).

At runtime the workspace's proxy serves the app at its own origin
(`http://shared-memories.<workspace-host>/`) and stamps every request with the
`X-Imbue-Identity` header; Memolens takes who is asking from it (the
workspace's owner is one person; a visitor is known by their account and takes
over the entry a friend made for their email the first time they arrive). Data
lives under `data/.apps/shared-memories/` (`SHARED_MEMORIES_DATA_DIR`):
`memories.sqlite3`, `files/<id>/` (each upload exactly as it arrived) and
`derived/<id>/` (smaller copies of photos, rebuilt on demand). Nothing a person
removes is erased; it is marked removed and can be put back, except when someone
leaving a memory chooses to take what they added. The app stops a minute after
its last window closes and starts again on the next request.

## Recipe

This template is version `v1`. It is not a fork of the
workspace it came from -- it is DERIVED from it by a recipe: include these
paths, leave these out, apply these published-version rules. An update re-runs
the recipe against the current workspace and publishes the result as the next
version, so anything excluded stays excluded even though it still exists in the
source workspace.

The recipe is machine-read, so it lives in the sibling
[`template.toml`](template.toml) -- its `[recipe]` table -- along with
the structured requirements and the environment this template needs
installed. That file is authoritative for all of it; this one holds the prose.

## Requirements

Everything the adopting agent must deal with before this template is really
theirs. Two kinds of entry, handled at different times:

- **Activation** -- what must be SET UP before anything runs, in the
  machine-readable `requires_` forms below. The adopting agent acts on these
  ITSELF, first, before asking anything.
- **Adaptation** -- what must be DECIDED or REWIRED, in prose. Worked through
  interactively with the user, after activation.


No activation requirements: Memolens calls no outside account, needs no secret
and calls no LLM. Its one outside call, place search, goes to a free public
service (Photon over OpenStreetMap) that needs no key.

- Friends reach Memolens only through the workspace's own sharing: it has no
  sign-in of its own and knows people by their Imbue account. Until the owner
  shares the app with someone in Imbue Studio and sends them its link, the
  owner is its only user. Resolution: tell the user how to share it (in Imbue
  Studio, share the Memolens app with each friend's email), and that tagging a
  friend by the same email in a memory, or inviting them from Friends, joins
  them to that entry on their first visit.
- The publisher's memories, photos and friends were left out: a new copy starts
  empty. Resolution: nothing to restore; the owner's first visit makes them its
  first person, and the + button starts a memory.

## Environment

What this template needs INSTALLED, beyond what the template already has.
Declared in `template.toml`'s `[environment]` table; an adopting agent
converges it at ITS OWN pinned apt snapshot timestamp, so package versions come
out consistent with the rest of that agent's environment rather than frozen to
whatever this publisher happened to have.

Nothing extra -- runs on the stock workspace environment.

## How to adapt it

Instructions for the NEXT agent -- the one adapting this template into a
new agent. This is the `use-template` skill's template path; in short:

1. Read this entire file first, especially "Requirements" below. It holds two
   kinds of entry and they are handled at different times: the machine-readable
   `requires_` lines are ACTIVATION (set them up before anything runs), and
   the prose bullets are ADAPTATION (decide or rewire them afterwards).
2. Present the template to the user in plain, non-technical language: what
   it is, what it does, and what it needs from them (name the activation
   requirements).
3. Ask whether they want to use the same connectors (e.g. their own Slack).
   If YES: ACTIVATE FIRST -- initiate every `requires_permission` line NOW
   via a latchkey permission request (see the `connect-external-service` skill; the request
   opens the approval/login flow in the Imbue Studio app), wire up any
   `requires_secret` values, start the services, and get the app showing
   THE USER'S OWN DATA. Done for a data-backed app means the user can open it
   and see their own data -- NOT that a service starts or an endpoint returns
   200. Then tell them it is live and to take a look.
4. Only AFTER that (or immediately, if they chose different connectors -- the
   swap is then the first adaptation) ask: "How do you want to adapt it?"
5. Work through each requirement interactively, one at a time. Translate each
   into plain language, ask for a decision only when you genuinely need one,
   and resolve the obvious ones yourself.
6. When done, append a dated entry to "Adaptation history" below (never
   rewrite earlier entries) and commit.

## Publication history

This template's changelog: what each published version changed. The PUBLISHER
appends one entry per version (newest last); earlier entries are never rewritten.
This is distinct from "Adaptation history" below, which is the ADOPTERS' log.

### v1 (2026-11-30) -- first published: the Memolens app (timeline and calendar, memory pages with photos, videos, voice memos, written accounts, stickers, places and labels; friends, roles and who-may-add limits; phone and wide layouts)

## Adaptation history

Each agent that adapts this template appends one dated entry below. Earlier
entries are never rewritten.
