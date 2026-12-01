<p align="center">
  <img alt="Memolens" src="template.svg" width="480">
</p>

# Memolens

<p align="center">
  <a href="https://studio.imbue.com/open?git_url=https://github.com/bnookala/memolens-imbue"><img alt="Open in Imbue Studio" height="64" src="https://img.shields.io/badge/Open%20in%20Imbue%20Studio-D8D1C0?style=for-the-badge"></a>
</p>

Didn't work? Create a Studio workspace and paste this to your agent:
` /use-template https://github.com/bnookala/memolens-imbue`

## Why you care

A shared album holds pictures; a memory is more than that. Memolens keeps the
whole of one: everyone who was there adds their own photos and videos, a voice
memo, a few words on how they remember it, stickers, places and labels, and it
all lands on one timeline you share with them. It runs in your own Imbue Studio
workspace, so your photos stay with you.

## How to use it

Open **Memolens** from your workspace. It fits a phone and a big screen.

- **Start a memory** with the **+** button: a name, when it happened (a day,
  several days, a month, a year, or "from my photos"), and who may add each
  kind of thing (everyone, co-creators, or just you).
- **Add to it**: photos and videos (kept exactly as they arrived, downloadable),
  voice memos, how you remember it in your own words, stickers on photos,
  places (searched on OpenStreetMap, or read from your photos) and labels. Every
  piece shows who added it.
- **Tag who was there.** A memory is seen only by the people tagged in it, and
  each of them can add to it. The creator and co-creators can make a friend a
  co-creator or a moderator; a tap on a person shows what each role may do.
- **Browse** on the timeline or the calendar, filter to all memories, yours, or
  those shared with you, and search people, memories, labels and places.
- **Bring friends in.** Memolens has no passwords of its own: it knows people by
  their Imbue account. Share the app with a friend's email in Imbue Studio and
  send them its link. Tag them (or invite them from **Friends**, under your face
  at the top right) with the same email, and their first visit asks what
  everyone should call them. Until then they show as *Name (Pending)*.

| The timeline | A memory |
| --- | --- |
| ![The timeline on a big screen: Game night, Felix's birthday dinner and a three-day beach trip, each with its photo, a quote and who was there](system/apps/shared_memories/screenshots/wide-timeline.png) | ![A memory on a big screen: Santa Monica beach day with its Story view, how you remember it, who was there with their roles, the place and labels](system/apps/shared_memories/screenshots/wide-memory.png) |

| A memory on a phone | The calendar on a phone |
| --- | --- |
| <img alt="A memory on a phone: the big photo, a strip of everyone's photos with stickers, who was there and the place" src="system/apps/shared_memories/screenshots/phone-memory.png" width="320"> | <img alt="The calendar on a phone: November with each day's photo on its date, and the month's memories listed below" src="system/apps/shared_memories/screenshots/phone-calendar.png" width="320"> |

The people, places and pictures above are made up.

Everything is kept in your workspace (`data/.apps/shared-memories/`). Nothing
anyone removes is erased, so it can be put back; the one exception is someone
leaving who chooses to take what they added with them.

## Ideas for making it yours

- **Make-your-own stickers**: cut a person or a thing out of a photo and keep it
  in the sticker tray beside the emoji.
- **"On this day"**: a morning note with the memories from this date in past
  years, run as a workspace routine.
- **Accept or decline**: let a friend say yes or no to a memory they are tagged
  into, rather than seeing it at once.
- **A name per memory**: a handle at a public event, your real name with close
  friends.
- **A history of removals**: who removed or put back what, and when.

## Licence

Memolens's own code -- `system/apps/shared_memories/` and
`system/supervisord.conf.d/shared-memories.conf` -- is under the MIT licence
(`system/apps/shared_memories/LICENSE`). Everything else in this repository is
the Imbue workspace it runs in, under its own terms. Place search results are
OpenStreetMap data (Open Database License), looked up through komoot's free
Photon service.

## What this is

This repository is a published **Imbue Studio template**: a clean, bootable
snapshot of what an agent built, ready to adapt into your own. It is NOT the
generic workspace template -- it is this specific project.

[`template.md`](template.md) is the full manifest -- what it is, how it
works, what it needs to run, and what to adapt -- with the
machine-readable half (recipe, requirements, and the environment it needs
installed) in [`template.toml`](template.toml).
