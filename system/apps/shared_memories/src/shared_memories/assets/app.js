// Memolens: friends build memories together. One page, two layouts: a phone
// layout on a narrow screen, and on a wide one a timeline whose memories open as a
// full page with two views, Story and Scrapbook. Everything shown comes from the
// app's own API (/api/state) and every change is sent back through it.
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const app = $("app");
  const view = $("view");
  const searchBox = $("search-box");
  const menu = $("menu");
  const toast = $("toast");
  const lightbox = $("lightbox");
  const dialog = $("dialog");
  const wideScreen = window.matchMedia("(min-width: 700px)");
  const EMOJI = ["😍", "😂", "😎", "🥹", "❤️", "🔥", "⭐", "🎉", "👀", "🙌", "🐢", "🐦", "🌊", "☀️", "🍟", "🎂"];
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  // A picture's own space, which its stickers are placed in: always this wide.
  const PICTURE_WIDTH = 1000;

  let S = null; // everything the person can see, as the server last answered it
  let query = "";
  // A friend picked in Your friends: the home list shows exactly the memories you share with them.
  let onlyWith = null;
  let who = "all";
  let toastTimer = null;
  let editor = null; // the sticker editor on the picture being worked on, if any
  let zoomId = null; // the id of the photo or video shown enlarged
  let trayOpen = false;
  let heroIndex = 0;
  let lastMemoryId = "";
  let foundPlaces = [];
  let placeTimer = null;
  let recording = null;
  let playingId = null;
  let whenKind = "unknown";
  let homeView = "timeline"; // which home the back button returns to: the timeline or the calendar
  // Which memories the timeline and calendar show: all of them, the ones you created ("mine"), or the ones a friend
  // started that you are in ("shared"). Kept on this device.
  const SHOW_WORDS = { all: "All memories", mine: "My memories", shared: "Shared with me" };
  let show = "all";
  try { const kept = localStorage.getItem("memolens.show"); if (kept && SHOW_WORDS[kept]) show = kept; } catch (e) { show = "all"; }
  const player = new Audio();

  // ---- talking to the server ---------------------------------------------
  function esc(text) {
    return String(text == null ? "" : text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  async function api(method, path, body) {
    const options = { method: method, headers: {} };
    if (body instanceof FormData) options.body = body;
    else if (body !== undefined) { options.headers["Content-Type"] = "application/json"; options.body = JSON.stringify(body); }
    let answer;
    try { answer = await fetch(path, options); } catch (e) { throw new Error("Could not reach Memolens. Check your connection and try again."); }
    let data = null;
    try { data = await answer.json(); } catch (e) { data = null; }
    if (!answer.ok) throw new Error((data && data.detail) || (answer.status === 413 ? "That is too large to add in one go." : "That did not work (" + answer.status + ")."));
    return data;
  }
  // Make a change, then redraw whatever is on screen from the server's answer.
  async function change(method, path, body, message, undo) {
    try { S = await api(method, path, body); } catch (e) { say(e.message); return null; }
    afterChange();
    if (message) say(message, undo);
    return S;
  }
  function afterChange() {
    if (app.classList.contains("zoomed")) {
      if (editor) editor.refresh();
      drawZoomBar(editor ? editor.selected() : null);
    } else {
      renderKeepingScroll();
    }
  }

  // ---- small helpers --------------------------------------------------------
  function person(id) {
    return S.people.find((p) => p.id === id) || { id: id, name: "Someone", color: "#9a8f80", is_me: false, has_joined: false };
  }
  function nameOf(id, lower) {
    const p = person(id);
    return p.is_me ? (lower ? "you" : "You") : p.name;
  }
  function face(id, extra) {
    const p = person(id);
    const initial = (p.name || "?").trim().charAt(0).toUpperCase() || "?";
    const look = p.photo
      ? ' has-photo" style="background-image:url(/files/person/' + p.id + "/photo?v=" + encodeURIComponent(p.photo) + ")"
      : '" style="background:' + p.color;
    return '<span class="face ' + (extra || "") + look + '" title="' + esc(p.is_me ? "You" : p.name) + '">' + (p.photo ? "" : esc(initial)) + "</span>";
  }
  function faces(memory, extra) {
    return '<span class="faces">' + memory.people.map((t) => face(t.person, extra)).join("") + "</span>";
  }
  function dayParts(day) {
    const parts = day.split("-").map(Number);
    return { year: parts[0], month: MONTHS[parts[1] - 1] || "", date: parts[2] };
  }
  // When a memory happened, as exactly as it is known: a day, several days, a month, a year, or not yet.
  function whenText(m) {
    if (m.precision === "unknown") return "Date not set";
    return spanText(m.day, m.end_day, m.precision);
  }
  function spanText(day, endDay, precision) {
    const a = dayParts(day);
    const short = (d) => d.month.slice(0, 3) + " " + d.date;
    if (precision === "year") return String(a.year);
    if (precision === "month") return a.month + " " + a.year;
    if (!endDay || endDay === day) return short(a) + ", " + a.year;
    const b = dayParts(endDay);
    if (a.year !== b.year) return short(a) + ", " + a.year + " \u2013 " + short(b) + ", " + b.year;
    if (a.month !== b.month) return short(a) + " \u2013 " + short(b) + ", " + a.year;
    return short(a) + " \u2013 " + b.date + ", " + a.year;
  }
  function utcOf(day) {
    const parts = day.split("-").map(Number);
    return Date.UTC(parts[0], parts[1] - 1, parts[2]);
  }
  function daysLong(m) {
    return m.precision === "day" && m.end_day ? Math.round((utcOf(m.end_day) - utcOf(m.day)) / 86400000) + 1 : 1;
  }
  function tripTag(m) {
    const n = daysLong(m);
    return n > 1 ? ' <span class="tag">' + n + " days</span>" : "";
  }
  function today() {
    const now = new Date();
    return now.getFullYear() + "-" + String(now.getMonth() + 1).padStart(2, "0") + "-" + String(now.getDate()).padStart(2, "0");
  }
  function clock(seconds) {
    const total = Math.max(0, Math.round(seconds));
    return Math.floor(total / 60) + ":" + String(total % 60).padStart(2, "0");
  }
  function placeLine(memory) {
    if (!memory.places.length) return "No place added";
    return esc(memory.places[0].name) + (memory.places.length > 1 ? " +" + (memory.places.length - 1) + " more" : "");
  }
  function counts(memory) {
    const parts = [];
    const plural = (n, one, many) => n + " " + (n === 1 ? one : many);
    if (memory.media.length) parts.push(plural(memory.media.length, "photo or video", "photos and videos"));
    if (memory.memos.length) parts.push(plural(memory.memos.length, "voice memo", "voice memos"));
    if (memory.voices.length) parts.push(plural(memory.voices.length, "account", "accounts"));
    return parts.join(" &middot; ") || "Nothing added yet";
  }
  // What someone is in a memory, and what that lets the person asking take away (the server checks the same):
  // anyone their own; the creator anything; a co-creator anything but the creator's; a moderator what moderators
  // and contributors added.
  const RANK = { creator: 3, "co-creator": 2, moderator: 1, contributor: 0 };
  const ROLE_WORDS = { creator: "creator", "co-creator": "co-creator", moderator: "moderator", contributor: "" };
  function roleOf(id, memory) {
    if (id === memory.keeper) return "creator";
    const t = memory.people.find((x) => x.person === id);
    return t && t.role in RANK ? t.role : "contributor";
  }
  function isLead(memory) {
    return RANK[roleOf(S.me, memory)] >= RANK["co-creator"];
  }
  // What the memory's creator lets each person add: every kind of thing is open to everyone in it unless the creator
  // kept it to the co-creators or to themselves (the server checks the same).
  const ADD_KINDS = [["media", "Photos and videos"], ["memos", "Voice memos"], ["voices", "Their own words"], ["stickers", "Stickers"], ["places", "Places and labels"], ["tags", "Tagging friends"]];
  const WHO_WORDS = { everyone: "Everyone", "co-creators": "Co-creators", creator: "Just me" };
  function limitOf(m, kind) {
    const who = m && m.limits ? m.limits[kind] : null;
    return who && WHO_WORDS[who] ? who : "everyone";
  }
  function mayAdd(m, kind) {
    const who = limitOf(m, kind);
    const rank = RANK[roleOf(S.me, m)];
    return who === "everyone" || rank === RANK.creator || (who === "co-creators" && rank >= RANK["co-creator"]);
  }
  function mayTakeAway(ownerId, memory) {
    if (ownerId === S.me) return true;
    const a = RANK[roleOf(S.me, memory)];
    const b = RANK[roleOf(ownerId, memory)];
    return a === RANK.creator || (a === RANK["co-creator"] && b < RANK.creator) || (a === RANK.moderator && b < RANK["co-creator"]);
  }
  function mine(item, memory) {
    return mayTakeAway(item.by, memory);
  }
  // What a person added to a memory, in words ("2 photos and videos and 1 voice memo").
  function addedBy(m, id) {
    const parts = [];
    const add = (count, one, many) => { if (count) parts.push(count + " " + (count === 1 ? one : many)); };
    add(m.media.filter((x) => x.by === id).length, "photo or video", "photos and videos");
    add(m.memos.filter((x) => x.by === id).length, "voice memo", "voice memos");
    add(m.voices.filter((x) => x.by === id).length, "written account", "written accounts");
    add(m.places.filter((x) => x.by === id).length + m.labels.filter((x) => x.by === id).length, "place or label", "places and labels");
    add(m.media.reduce((n, x) => n + x.stickers.filter((s) => s.by === id).length, 0), "sticker", "stickers");
    return parts.length > 1 ? parts.slice(0, -1).join(", ") + " and " + parts[parts.length - 1] : parts[0] || "";
  }
  function route() {
    const parts = location.hash.replace(/^#\/?/, "").split("/");
    if (parts[0] === "cal") return { id: "", mode: "story", home: "calendar" };
    return parts[0] === "m" ? { id: parts[1] || "", mode: parts[2] === "board" ? "board" : "story", home: homeView } : { id: "", mode: "story", home: "timeline" };
  }
  function current() {
    const id = route().id;
    return (id && S.memories.find((m) => m.id === id)) || null;
  }
  function findMedia(id) {
    for (const memory of S.memories) {
      const item = memory.media.find((x) => x.id === id);
      if (item) return { item: item, memory: memory };
    }
    return null;
  }
  function matches(memory, q) {
    const hay = [memory.title]
      .concat(memory.people.map((t) => person(t.person).name))
      .concat(memory.labels.map((l) => l.name))
      .concat(memory.places.map((l) => l.name + " " + l.detail))
      .concat(memory.voices.map((v) => v.text))
      .join(" ").toLowerCase();
    return hay.includes(q);
  }
  // The memories the home's filter lets through; a search or a friend's memories look through all of them.
  function shown() {
    return show === "all" ? S.memories : S.memories.filter((m) => (m.keeper === S.me) === (show === "mine"));
  }
  function filtered() {
    if (onlyWith) return S.memories.filter((m) => m.people.some((t) => t.person === onlyWith));
    const q = query.trim().toLowerCase();
    return q ? S.memories.filter((m) => matches(m, q)) : shown();
  }
  function go(id, mode) {
    const target = id ? "#/m/" + id + (mode === "board" ? "/board" : "") : homeView === "calendar" ? "#/cal" : "#/";
    if (location.hash === target) render(); else location.hash = target;
  }
  function say(message, undo, sticky) {
    toast.innerHTML = "<span>" + esc(message) + "</span>" + (undo ? '<button data-undo="' + undo.kind + ":" + undo.id + '">Undo</button>' : "");
    toast.classList.add("on");
    clearTimeout(toastTimer);
    if (!sticky) toastTimer = setTimeout(() => toast.classList.remove("on"), undo ? 7000 : 2600);
  }

  // ---- pictures and stickers -------------------------------------------------
  function playIcon(size, color) {
    return '<svg width="' + size + '" height="' + size + '" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z" fill="' + color + '"/></svg>';
  }
  function stickerMarkup(s, selected) {
    const r = Math.round(s.size * 0.78);
    const ring = selected
      ? '<circle r="' + r + '" fill="rgba(255,255,255,.2)" stroke="#3a1d1d" stroke-opacity=".45" stroke-width="10"/>'
        + '<circle r="' + r + '" fill="none" stroke="#fff" stroke-width="6" stroke-dasharray="16 14"/>'
      : "";
    return '<g class="stk" data-stk="' + s.id + '" transform="translate(' + s.x + " " + s.y + ')">' + ring
      + '<text text-anchor="middle" dominant-baseline="central" font-size="' + s.size + '">' + esc(s.value) + "</text></g>";
  }
  function pictureHeight(item) {
    return Math.max(1, Math.round((PICTURE_WIDTH * item.height) / Math.max(1, item.width)));
  }
  // One photo with its stickers, or a video. fit "slice" fills the box and crops; "meet" shows all of it.
  function picture(item, fit, selectedId, variant) {
    if (item.kind === "video") {
      return '<video class="scene" src="/files/media/' + item.id + '/original#t=0.1" preload="metadata" muted playsinline></video>';
    }
    const h = pictureHeight(item);
    return '<svg class="scene" viewBox="0 0 ' + PICTURE_WIDTH + " " + h + '" preserveAspectRatio="xMidYMid ' + (fit || "slice") + '" role="img" aria-label="' + esc(item.name) + '">'
      + '<image href="/files/media/' + item.id + "/" + (variant || "thumb") + '" width="' + PICTURE_WIDTH + '" height="' + h + '" preserveAspectRatio="xMidYMid slice"/>'
      + item.stickers.map((s) => stickerMarkup(s, s.id === selectedId)).join("") + "</svg>";
  }
  function badge(item) {
    return item.kind === "video" ? '<div class="playbadge"><span>' + playIcon(28, "#fff") + "</span></div>" : "";
  }
  function tray() {
    return '<div class="tray"><div class="tray-grid">'
      + EMOJI.map((e) => '<button class="tray-item" data-emoji="' + e + '">' + e + "</button>").join("") + "</div>"
      + '<p class="tray-note">Coming later: make your own stickers by cutting a person or thing out of your photos.</p></div>';
  }
  // Makes the photo inside `host` one whose stickers can be picked, dragged, resized and
  // removed, each change saved as it happens. `host` is redrawn whenever something changes.
  // opts.fit, opts.variant: how the photo is drawn; opts.onSelect(sticker or null); opts.onChange().
  function editStickers(host, mediaId, opts) {
    let selected = null;
    let drag = null;
    let pinch = null;
    let hidden = false;
    let wheelTimer = null;
    const fingers = new Map();
    host.classList.add("sticker-host");
    const found = () => findMedia(mediaId);
    const get = () => { const f = found(); return (f && f.item.stickers.find((s) => s.id === selected)) || null; };
    const draw = () => {
      const f = found();
      if (!f) return;
      host.innerHTML = picture(f.item, opts.fit, selected, opts.variant || "display");
      host.classList.toggle("no-stickers", hidden);
      // While a sticker is picked, fingers on the picture move and size it rather than scroll or zoom the page.
      host.classList.toggle("editing", !!selected);
    };
    const spread = () => {
      const pts = Array.from(fingers.values());
      return pts.length < 2 ? 0 : Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
    };
    // Show a sticker at a new size without redrawing the picture, which would end the gesture.
    const showSize = (s) => {
      const el = host.querySelector('[data-stk="' + s.id + '"]');
      if (!el) return;
      const text = el.querySelector("text");
      if (text) text.setAttribute("font-size", s.size);
      el.querySelectorAll("circle").forEach((ring) => ring.setAttribute("r", Math.round(s.size * 0.78)));
    };
    const sized = (v) => Math.max(50, Math.min(600, Math.round(v)));
    // Holding the pointer keeps a drag going past the picture's edge; a browser that refuses is no reason to stop.
    const hold = (id) => { try { host.setPointerCapture(id); } catch (e) { /* the gesture works without it */ } };
    const picked = () => { if (opts.onSelect) opts.onSelect(get()); };
    const changed = () => { if (opts.onChange) opts.onChange(); };
    const canMove = (s) => s.by === S.me;
    const clamp = (v, max) => Math.max(40, Math.min(max - 40, Math.round(v)));
    function point(evt) {
      const svg = host.querySelector("svg.scene");
      const pt = svg.createSVGPoint();
      pt.x = evt.clientX;
      pt.y = evt.clientY;
      return pt.matrixTransform(svg.getScreenCTM().inverse());
    }
    async function save(s) {
      try { S = await api("PATCH", "/api/stickers/" + s.id, { x: s.x, y: s.y, size: s.size }); } catch (e) { say(e.message); }
      draw();
      changed();
    }
    host.addEventListener("pointerdown", (evt) => {
      fingers.set(evt.pointerId, { x: evt.clientX, y: evt.clientY });
      const held = get();
      if (fingers.size === 2 && held && canMove(held)) {
        // A second finger: stop moving the sticker and start sizing it by how far apart the two are.
        evt.preventDefault();
        drag = null;
        pinch = { s: held, from: spread() || 1, size: held.size };
        hold(evt.pointerId);
        return;
      }
      const g = evt.target.closest ? evt.target.closest(".stk") : null;
      if (!g) {
        if (selected) { selected = null; draw(); picked(); }
        return;
      }
      evt.preventDefault();
      selected = g.getAttribute("data-stk");
      draw();
      picked();
      const s = get();
      if (!s || !canMove(s)) return;
      const p = point(evt);
      drag = { s: s, dx: s.x - p.x, dy: s.y - p.y, el: host.querySelector('[data-stk="' + s.id + '"]'), moved: false };
      hold(evt.pointerId);
    });
    host.addEventListener("pointermove", (evt) => {
      if (fingers.has(evt.pointerId)) fingers.set(evt.pointerId, { x: evt.clientX, y: evt.clientY });
      if (pinch) {
        if (fingers.size >= 2) { pinch.s.size = sized((pinch.size * spread()) / pinch.from); showSize(pinch.s); }
        return;
      }
      if (!drag) return;
      const f = found();
      const p = point(evt);
      drag.s.x = clamp(p.x + drag.dx, PICTURE_WIDTH);
      drag.s.y = clamp(p.y + drag.dy, f ? pictureHeight(f.item) : PICTURE_WIDTH);
      drag.moved = true;
      drag.el.setAttribute("transform", "translate(" + drag.s.x + " " + drag.s.y + ")");
    });
    const drop = (evt) => {
      fingers.delete(evt.pointerId);
      if (pinch) {
        if (fingers.size < 2) { const s = pinch.s; pinch = null; save(s); }
        return;
      }
      const was = drag;
      drag = null;
      if (was && was.moved) save(was.s);
    };
    // A trackpad pinch arrives as a wheel turn with Ctrl held.
    host.addEventListener("wheel", (evt) => {
      const s = get();
      if (!s || !evt.ctrlKey || !canMove(s)) return;
      evt.preventDefault();
      s.size = sized(s.size * (1 - evt.deltaY * 0.01));
      showSize(s);
      clearTimeout(wheelTimer);
      wheelTimer = setTimeout(() => save(s), 400);
    }, { passive: false });
    host.addEventListener("pointerup", drop);
    host.addEventListener("pointercancel", drop);
    draw();
    return {
      async add(value) {
        const f = found();
        if (!f) return;
        try {
          S = await api("POST", "/api/media/" + mediaId + "/stickers", { value: value, x: PICTURE_WIDTH / 2, y: Math.round(pictureHeight(f.item) / 2), size: 150 });
        } catch (e) { say(e.message); return; }
        selected = S.made;
        hidden = false;
        draw();
        picked();
        changed();
      },
      async remove() {
        const id = selected;
        if (!id) return;
        try { S = await api("POST", "/api/remove", { kind: "sticker", id: id }); } catch (e) { say(e.message); return; }
        selected = null;
        draw();
        picked();
        changed();
        say("Sticker removed", { kind: "sticker", id: id });
      },
      resize(step) {
        const s = get();
        if (!s) return;
        s.size = Math.max(50, Math.min(600, s.size + step * 30));
        draw();
        save(s);
      },
      toggleHidden() { hidden = !hidden; selected = null; draw(); picked(); return hidden; },
      isHidden: () => hidden,
      selected: get,
      refresh: draw,
    };
  }
  function stickerControls(selected, item, tiny) {
    const found = findMedia(item.id);
    const canResize = selected.by === S.me;
    const canRemove = found ? mayTakeAway(selected.by, found.memory) : canResize;
    const cls = "chip plain" + (tiny ? " tiny" : "");
    return face(selected.by, "small") + "<span>Sticker by " + esc(nameOf(selected.by, true)) + '</span><span class="gap lb-gap"></span>'
      + (canResize ? '<button class="' + cls + '" data-stk-size="-1">Smaller</button><button class="' + cls + '" data-stk-size="1">Bigger</button>' : "")
      + (canRemove ? '<button class="' + cls + '" data-stk-remove>Remove</button>' : "");
  }

  // ---- pieces both layouts reuse -----------------------------------------------
  function cover(memory, cls) {
    const c = "cover " + (cls || "");
    if (memory.media.length) return '<div class="' + c + '">' + picture(memory.media[0]) + badge(memory.media[0]) + "</div>";
    if (memory.memos.length) return '<div class="' + c + ' sound"><span class="roundplay">' + playIcon(20, "#fff") + "</span>" + wave(memory.memos[0].peaks, 3, 26) + "</div>";
    if (memory.voices.length) return '<div class="' + c + ' words">&ldquo;' + esc(memory.voices[0].text.slice(0, 160)) + "&rdquo;</div>";
    return '<div class="' + c + ' blank">Nothing added yet</div>';
  }
  function wave(peaks, seed, count) {
    let bars = "";
    for (let i = 0; i < count; i++) {
      let h;
      if (peaks && peaks.length) h = 12 + peaks[Math.floor((i * peaks.length) / count)] * 88;
      else h = Math.min(100, 18 + Math.abs(Math.sin((i + 1) * (seed + 1.7)) * 70) + (i % 5 === 0 ? 12 : 0));
      bars += '<i style="height:' + Math.round(h) + '%"></i>';
    }
    return '<div class="wave">' + bars + "</div>";
  }
  function chip(inner, searchText, removeAttr, mark, label) {
    return '<span class="chip"><button class="inner" data-search="' + esc(searchText) + '">' + inner + "</button>"
      + (removeAttr ? '<button class="x-small" ' + removeAttr + ' aria-label="' + esc(label || "Remove") + '">' + (mark || "&times;") + "</button>" : "") + "</span>";
  }
  function facts(m) {
    const lead = isLead(m);
    const people = m.people.map((t) => {
      const role = roleOf(t.person, m);
      const inner = face(t.person, "small") + esc(nameOf(t.person)) + pendingMark(t.person) + (ROLE_WORDS[role] ? ' <span class="role">' + ROLE_WORDS[role] + "</span>" : "");
      // The creator and co-creators open anyone else's chip to change what they are, or to take them out.
      if (lead && t.person !== m.keeper && t.person !== S.me) return chip(inner, person(t.person).name, 'data-person="' + t.person + '"', "&hellip;", "Change what " + person(t.person).name + " can do");
      const can = t.person !== m.keeper && t.person !== S.me && mayTakeAway(t.person, m);
      return chip(inner, person(t.person).name, can ? 'data-untag="' + t.person + '"' : "");
    }).join("");
    const leave = m.keeper !== S.me ? '<div class="leave-row"><button class="link" data-dialog="leave">Leave this memory</button></div>' : "";
    const places = m.places.map((l) => chip(face(l.by, "small") + esc(l.name), l.name, mine(l, m) ? 'data-remove="place:' + l.id + '"' : "")).join("");
    const labels = m.labels.map((l) => chip(face(l.by, "small") + esc(l.name), l.name, mine(l, m) ? 'data-remove="label:' + l.id + '"' : "")).join("");
    const mapped = m.places.filter((l) => l.lat != null && l.lon != null);
    const addPlaces = mayAdd(m, "places");
    const none = '<span class="muted">None yet</span>';
    return '<h3 class="cap">Who was there</h3><div class="row">' + people + (mayAdd(m, "tags") ? '<button class="chip ghost" data-dialog="tag">+ Tag a friend</button>' : "") + "</div>" + leave
      + '<h3 class="cap">Places</h3><div class="row">' + (places || (addPlaces ? "" : none)) + (addPlaces ? '<button class="chip ghost" data-dialog="place">+ Add a place</button>' : "") + "</div>"
      + (mapped.length ? '<ul class="places-list">' + mapped.map((l) => "<li>" + esc(l.name) + (l.detail ? ' <span class="muted">' + esc(l.detail) + "</span>" : "")
        + ' <a class="muted" target="_blank" rel="noopener" href="https://maps.apple.com/?ll=' + l.lat + "," + l.lon + "&q=" + encodeURIComponent(l.name) + '">Map</a></li>').join("") + "</ul>" : "")
      + '<h3 class="cap">Labels</h3><div class="row">' + (labels || (addPlaces ? "" : none)) + (addPlaces ? '<button class="chip ghost" data-dialog="label">+ Add a label</button>' : "") + "</div>";
  }
  function memoRow(memo, m, extraClass) {
    return '<div class="memo ' + (extraClass || "") + '" data-memo="' + memo.id + '" data-duration="' + memo.duration + '" data-by="' + memo.by + '">'
      + '<button class="play" data-play="' + memo.id + '" aria-label="Play or pause"><span class="go">' + playIcon(20, "#fff") + "</span>"
      + '<svg class="pause" width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5h4v14H7zM13 5h4v14h-4z" fill="#fff"/></svg></button>'
      + wave(memo.peaks, 1, extraClass ? 30 : 44) + '<span class="muted">' + clock(memo.duration) + "</span>" + face(memo.by, "small" + (extraClass ? " corner" : ""))
      + (mine(memo, m) ? '<button class="mini-x" data-remove="memo:' + memo.id + '" aria-label="Remove this voice memo">&times;</button>' : "") + "</div>";
  }
  function memos(m) {
    const may = mayAdd(m, "memos");
    if (!m.memos.length && !may) return "";
    return '<h3 class="cap">Voice memos</h3>' + m.memos.map((x) => memoRow(x, m)).join("")
      + (may ? '<button class="chip ghost" data-dialog="memo">+ Record a voice memo</button>' : "");
  }
  function textHtml(text) {
    return esc(text).replace(/\n/g, "<br>");
  }
  function voiceHtml(v, m) {
    return '<div class="voice">' + face(v.by) + '<div class="said"><div class="who">' + esc(nameOf(v.by))
      + (v.by === S.me ? "" : " <span>remembers</span>")
      + (v.by === S.me ? '<button class="link" data-dialog="voice" data-id="' + v.id + '">Edit</button>'
        : mine(v, m) ? '<button class="link" data-remove="voice:' + v.id + '">Remove</button>' : "")
      + "</div><p>" + textHtml(v.text) + "</p></div></div>";
  }
  function compose() {
    return '<div class="compose"><textarea id="my-voice" placeholder="Add how you remember it"></textarea><div class="bar"><button class="primary" id="add-voice">Add to memory</button></div></div>';
  }
  function voices(m) {
    const may = mayAdd(m, "voices");
    if (!m.voices.length && !may) return "";
    return '<h3 class="cap">How everyone remembers it</h3>' + m.voices.map((v) => voiceHtml(v, m)).join("") + (may ? compose() : "");
  }
  function log(m, open) {
    const rows = [];
    m.people.forEach((t) => { if (t.person !== t.by) rows.push([t.by, "tagged " + esc(nameOf(t.person, true))]); });
    m.media.forEach((x) => rows.push([x.by, "added a " + x.kind]));
    m.memos.forEach((x) => rows.push([x.by, "recorded a voice memo"]));
    m.voices.forEach((v) => rows.push([v.by, "wrote how they remember it"]));
    m.labels.forEach((l) => rows.push([l.by, "added the label &ldquo;" + esc(l.name) + "&rdquo;"]));
    m.places.forEach((l) => rows.push([l.by, "added the place " + esc(l.name)]));
    m.media.forEach((x) => x.stickers.forEach((s) => rows.push([s.by, "put a " + esc(s.value) + " sticker on " + (x.by === s.by ? (s.by === S.me ? "your own" : "their own") : x.by === S.me ? "your" : esc(person(x.by).name) + "'s") + " photo"])));
    return '<details class="log"' + (open ? " open" : "") + "><summary>Who added what</summary><ul>"
      + '<li>' + face(m.created_by, "small") + "<span><b>" + esc(nameOf(m.created_by)) + "</b> started this memory</span></li>"
      + (m.keeper !== m.created_by ? "<li>" + face(m.keeper, "small") + "<span><b>" + esc(nameOf(m.keeper)) + "</b> took it over as its creator</span></li>" : "")
      + rows.map((r) => "<li>" + face(r[0], "small") + "<span><b>" + esc(nameOf(r[0])) + "</b> " + r[1] + "</span></li>").join("") + "</ul></details>";
  }
  function nudges(m) {
    let html = "";
    const photosSay = m.photo_day ? spanText(m.photo_day, m.photo_end_day, "day") : "";
    if (isLead(m) && photosSay && !m.when_from_photos && (m.precision !== "day" || photosSay !== whenText(m))) {
      html += '<div class="nudge"><span>Your photos were taken <b>' + photosSay + '</b>.</span><button class="chip plain tiny" data-do="days-from-photos">Use those days</button></div>';
    }
    if (m.unplaced_photos > 0) {
      html += '<div class="nudge"><span>Some photos were taken somewhere not listed here.</span><button class="chip plain tiny" data-do="places-from-photos">Add places from photos</button></div>';
    }
    return html;
  }
  // A memory's page wears a wash of its first photo's colour.
  function tintStyle(m) {
    const lead = m.media.find((x) => x.tint);
    return lead ? ' style="--tint:' + lead.tint + '"' : "";
  }
  function adders(m) {
    const buttons = (mayAdd(m, "media") ? '<button class="chip ghost" data-do="pick-media">+ Photos or videos</button>' : "")
      + (mayAdd(m, "memos") ? '<button class="chip ghost" data-dialog="memo">+ Voice memo</button>' : "");
    return buttons ? '<div class="adders">' + buttons + "</div>" : "";
  }
  function emptyText() {
    if (onlyWith) return '<p class="empty">No memories with ' + esc(person(onlyWith).name) + " yet.</p>";
    if (!query.trim()) {
      return show === "mine"
        ? '<p class="empty">No memories of your own yet. The ones you start show here.</p>'
        : '<p class="empty">Nobody has shared a memory with you yet. The ones friends tag you in show here.</p>';
    }
    return '<p class="empty">Nothing matches &ldquo;' + esc(query) + "&rdquo;. Try a friend's name, a place or a label.</p>";
  }
  function welcome() {
    return '<div class="welcome"><h1>No memories yet</h1><p>Start one for something you did together. Add photos, a voice memo, or just a few words, then tag the friends who were there so they can add their side.</p>'
      + '<button class="primary" data-dialog="new-memory">Start your first memory</button></div>';
  }
  function contributors(m) {
    const order = [];
    const add = (p) => { if (!order.includes(p)) order.push(p); };
    m.voices.forEach((v) => add(v.by));
    m.media.forEach((x) => add(x.by));
    m.memos.forEach((x) => add(x.by));
    return order;
  }

  // ---- phone layout ----------------------------------------------------------------
  function feedItem(m) {
    return '<button class="feed-item" data-open="' + m.id + '" id="memory-' + m.id + '">' + cover(m)
      + '<div class="feed-title">' + esc(m.title) + "</div>"
      + '<div class="feed-meta"><span class="muted">' + whenText(m) + tripTag(m) + " &middot; " + placeLine(m) + "</span>" + faces(m) + "</div></button>";
  }
  function homePhoneBody() {
    if (onlyWith) {
      const shared = filtered();
      return shared.length ? '<h3 class="cap">Memories with ' + esc(person(onlyWith).name) + "</h3>" + shared.map(feedItem).join("") : emptyText();
    }
    const q = query.trim().toLowerCase();
    if (!q) { const list = shown(); return list.length ? list.map(feedItem).join("") : emptyText(); }
    const uniq = (list) => Array.from(new Set(list));
    const people = S.people.filter((p) => !p.is_me && p.name.toLowerCase().includes(q));
    const labels = uniq(S.memories.flatMap((m) => m.labels.map((l) => l.name))).filter((n) => n.includes(q));
    const places = uniq(S.memories.flatMap((m) => m.places.map((l) => l.name))).filter((n) => n.toLowerCase().includes(q));
    const found = filtered();
    let html = "";
    const plain = (n) => '<button class="chip plain" data-search="' + esc(n) + '">' + esc(n) + "</button>";
    if (people.length) html += '<h3 class="cap">People</h3><div class="row">' + people.map((p) => '<button class="chip" data-search="' + esc(p.name) + '">' + face(p.id, "small") + esc(p.name) + pendingMark(p.id) + "</button>").join("") + "</div>";
    if (labels.length) html += '<h3 class="cap">Labels</h3><div class="row">' + labels.map(plain).join("") + "</div>";
    if (places.length) html += '<h3 class="cap">Places</h3><div class="row">' + places.map(plain).join("") + "</div>";
    if (found.length) html += '<h3 class="cap">Memories</h3>' + found.map(feedItem).join("");
    return html || emptyText();
  }
  function homePhone() {
    return '<div class="pad"><div class="homehead">' + homeTitle() + homeSwitch("timeline") + '</div><div id="list-region">' + homePhoneBody() + "</div></div>";
  }
  function stripHtml(m) {
    return m.media.map((x, i) =>
      '<button class="thumb' + (i === heroIndex ? " on" : "") + '" data-media="' + i + '">' + picture(x)
      + (x.kind === "video" ? '<span class="mini-play">' + playIcon(12, "#fff") + "</span>" : "") + face(x.by, "small") + "</button>").join("")
      + (mayAdd(m, "media") ? '<button class="thumb add" data-do="pick-media" aria-label="Add photos or videos">+</button>' : "");
  }
  function memoryPhone(m) {
    let html = '<div class="pad tinted"' + tintStyle(m) + '><div class="titleline"><div><h1>' + esc(m.title) + '</h1><p class="muted">' + whenText(m) + tripTag(m) + "</p></div>"
      + (isLead(m) ? '<button class="link" data-dialog="edit-memory">Edit</button>' : "") + "</div>";
    if (m.media.length) {
      html += '<div class="hero" id="hero"><div class="cover" id="hero-pic"></div></div><div class="byline" id="byline"></div>'
        + '<div class="strip" id="strip">' + stripHtml(m) + "</div>";
    } else if (mayAdd(m, "media")) {
      html += '<div class="adders"><button class="chip ghost" data-do="pick-media">+ Photos or videos</button></div>';
    }
    return html + nudges(m) + facts(m) + memos(m) + voices(m) + log(m) + "</div>";
  }
  // The line under the big picture: who added it, or the controls for the sticker picked on it.
  function drawByline(selected) {
    const m = current();
    const line = $("byline");
    if (!m || !line) return;
    const item = m.media[heroIndex];
    if (selected) { line.innerHTML = stickerControls(selected, item, true); return; }
    line.innerHTML = face(item.by, "small") + "<span>" + (item.kind === "video" ? "Video" : "Photo") + " added by " + esc(nameOf(item.by, true)) + '</span><span class="gap"></span>'
      + (item.kind === "photo" && mayAdd(m, "stickers") ? '<button class="chip plain tiny" data-tray>+ Sticker</button>' : "")
      + '<button class="chip plain tiny" data-dialog="photo">More</button>';
  }
  function mountHero(m, index) {
    heroIndex = index;
    const item = m.media[index];
    const host = $("hero-pic");
    if (item.kind === "video") {
      editor = null;
      host.innerHTML = '<video class="scene" src="/files/media/' + item.id + '/original" controls playsinline preload="metadata"></video>';
    } else {
      editor = editStickers(host, item.id, {
        onSelect: drawByline,
        onChange: () => { const strip = $("strip"); const now = current(); if (strip && now) strip.innerHTML = stripHtml(now); },
      });
    }
    drawByline(null);
  }

  // The home's title is its filter: a tap drops down all memories, the ones you created, or the ones shared with you.
  const SHOW_HINTS = { all: "", mine: "Ones you created", shared: "Ones friends started, with you in them" };
  function homeTitle() {
    return '<div class="show-wrap"><button class="show-pick" data-do="show-menu" aria-haspopup="true" aria-expanded="false"><span class="show-title">'
      + SHOW_WORDS[show] + '</span><span class="caret" aria-hidden="true">&#9662;</span></button><div class="show-menu" role="menu">'
      + Object.keys(SHOW_WORDS).map((k) => '<button role="menuitemradio" aria-checked="' + (k === show) + '" data-do="show" data-show="' + k + '" class="' + (k === show ? "on" : "") + '"><span>'
        + (k === "mine" ? "Mine" : SHOW_WORDS[k]) + (SHOW_HINTS[k] ? "<small>" + SHOW_HINTS[k] + "</small>" : "") + "</span></button>").join("") + "</div></div>";
  }
  function closeShowMenu() {
    document.querySelectorAll(".show-wrap.open").forEach((w) => { w.classList.remove("open"); w.querySelector(".show-pick").setAttribute("aria-expanded", "false"); });
  }

  // ---- the calendar: every memory on the days it happened, a trip running across its days ----
  function homeSwitch(view) {
    return '<div class="seg small"><button data-home-view="timeline" class="' + (view === "timeline" ? "on" : "") + '">Timeline</button>'
      + '<button data-home-view="calendar" class="' + (view === "calendar" ? "on" : "") + '">Calendar</button></div>';
  }
  function eachDay(start, end, visit) {
    const stop = utcOf(end);
    let guard = 0;
    for (let t = utcOf(start); t <= stop && guard < 400; t += 86400000, guard += 1) visit(new Date(t).toISOString().slice(0, 10));
  }
  // The picture a memory shows on one day: one taken that day if there is one, else its first.
  function dayPicture(m, iso) {
    const photos = m.media.filter((x) => x.kind === "photo");
    return photos.find((x) => x.taken_day === iso) || photos[0] || null;
  }
  function calendarMonth(key, info) {
    const year = Number(key.slice(0, 4));
    const month = Number(key.slice(5, 7));
    const first = new Date(Date.UTC(year, month - 1, 1)).getUTCDay();
    const count = new Date(Date.UTC(year, month, 0)).getUTCDate();
    let cells = ["S", "M", "T", "W", "T", "F", "S"].map((d) => '<span class="cal-dow">' + d + "</span>").join("");
    for (let i = 0; i < first; i++) cells += "<span></span>";
    for (let d = 1; d <= count; d++) {
      const iso = key + "-" + String(d).padStart(2, "0");
      const here = info.days.get(iso) || [];
      if (!here.length) { cells += '<span class="cal-day">' + d + "</span>"; continue; }
      const m = here.slice().sort((x, y) => daysLong(y) - daysLong(x))[0];
      const pic = dayPicture(m, iso);
      const end = m.end_day || m.day;
      const cls = "cal-day has" + (iso === m.day ? " start" : "") + (iso === end ? " end" : "") + (pic ? " pic" : "");
      const look = pic ? "background-image:url(/files/media/" + pic.id + "/thumb)" : "background:" + person(m.created_by).color + "55";
      cells += "<button class=\"" + cls + "\" style=\"" + look + "\" " + (here.length > 1 ? 'data-do="day" data-day="' + iso + '"' : 'data-open="' + m.id + '"')
        + ' title="' + esc(here.map((x) => x.title).join(", ")) + '"><b>' + d + "</b>" + (here.length > 1 ? "<i>" + here.length + "</i>" : "") + "</button>";
    }
    const rows = Array.from(info.list).map((m) => '<li><button data-open="' + m.id + '"><span>' + esc(m.title) + '</span><span class="muted">' + whenText(m) + tripTag(m) + "</span></button></li>").join("")
      + info.rough.map((m) => '<li><button data-open="' + m.id + '"><span>' + esc(m.title) + '</span><span class="muted">Sometime this month</span></button></li>').join("");
    return '<section class="cal-month' + (rows ? "" : " quiet") + '"><h3>' + MONTHS[month - 1] + '</h3><div class="cal-grid">' + cells + '</div><ul class="cal-list">' + rows + "</ul></section>";
  }
  function calendar() {
    const items = filtered();
    if (!items.length) return emptyText();
    const months = new Map();
    const years = new Map();
    const undated = [];
    const monthOf = (key) => { if (!months.has(key)) months.set(key, { days: new Map(), list: new Set(), rough: [] }); return months.get(key); };
    items.forEach((m) => {
      if (m.precision === "unknown") { undated.push(m); return; }
      if (m.precision === "year") { const y = m.day.slice(0, 4); years.set(y, (years.get(y) || []).concat([m])); return; }
      if (m.precision === "month") { monthOf(m.day.slice(0, 7)).rough.push(m); return; }
      eachDay(m.day, m.end_day || m.day, (iso) => {
        const info = monthOf(iso.slice(0, 7));
        info.days.set(iso, (info.days.get(iso) || []).concat([m]));
        info.list.add(m);
      });
    });
    const chips = (list) => list.map((m) => '<button class="chip plain" data-open="' + m.id + '">' + esc(m.title) + "</button>").join("");
    let html = undated.length ? '<h2 class="cal-year">Date not set</h2><div class="row cal-loose">' + chips(undated) + "</div>" : "";
    const allYears = Array.from(new Set(Array.from(months.keys()).map((k) => k.slice(0, 4)).concat(Array.from(years.keys())))).sort().reverse();
    allYears.forEach((y) => {
      html += '<h2 class="cal-year">' + y + "</h2>";
      if (years.has(y)) html += '<div class="row cal-loose"><span class="muted">Sometime this year</span>' + chips(years.get(y)) + "</div>";
      // On a wide screen a year is laid out whole, January first, reading across and then down like a wall
      // calendar. On a phone only the months with something in them are shown, newest first.
      const keys = wideScreen.matches
        ? MONTHS.map((_, i) => y + "-" + String(i + 1).padStart(2, "0"))
        : Array.from(months.keys()).filter((k) => k.startsWith(y)).sort().reverse();
      html += '<div class="cal-months">' + keys.map((k) => calendarMonth(k, monthOf(k))).join("") + "</div>";
    });
    return html;
  }
  function dayDialog(iso) {
    const here = shown().filter((m) => m.precision === "day" && m.day <= iso && (m.end_day || m.day) >= iso);
    openDialog("<h2>" + spanText(iso, null, "day") + "</h2>" + here.map((m) => '<button class="result" data-open="' + m.id + '">' + esc(m.title) + "<small>" + whenText(m) + " &middot; " + counts(m) + "</small></button>").join(""));
  }
  function homeCalendar() {
    return '<div class="cal-home"><div class="homehead">' + homeTitle() + homeSwitch("calendar") + '</div><div id="list-region">' + calendar() + "</div></div>";
  }

  // ---- wide layout: the timeline ---------------------------------------------------
  function timeline() {
    const items = filtered();
    if (!items.length) return emptyText();
    let html = "";
    let last = "";
    items.forEach((m) => {
      const d = dayParts(m.day);
      const key = m.precision === "unknown" ? "Date not set" : m.precision === "year" ? "Sometime in " + d.year : d.month + " " + d.year;
      if (key !== last) { html += '<h3 class="cap c-month">' + key + "</h3>"; last = key; }
      let excerpt = "";
      if (m.media.length && m.voices.length) excerpt = "&ldquo;" + esc(m.voices[0].text.slice(0, 200)) + "&rdquo; &mdash; " + esc(nameOf(m.voices[0].by));
      else if (!m.voices.length && !m.media.length && m.memos.length) excerpt = "A voice memo from " + esc(nameOf(m.memos[0].by, true));
      html += '<button class="c-entry" data-open="' + m.id + '" id="memory-' + m.id + '"><span class="c-date">' + (m.precision === "day" ? d.month.slice(0, 3) + " " + d.date : m.precision === "month" ? d.month.slice(0, 3) : m.precision === "year" ? d.year : "") + "</span>"
        + '<span class="c-card">' + cover(m) + '<span><span class="c-title">' + esc(m.title) + tripTag(m) + "</span>"
        + '<span class="c-excerpt">' + excerpt + "</span>"
        + '<span class="c-meta"><span class="muted">' + placeLine(m) + " &middot; " + counts(m) + "</span>" + faces(m, "small") + "</span></span></span></button>";
    });
    return html;
  }
  function homeWide() {
    return '<div class="c-home"><div class="homehead">' + homeTitle() + homeSwitch("timeline") + '</div><div id="list-region">' + timeline() + "</div></div>";
  }

  // ---- wide layout: a memory, as a story or a scrapbook -----------------------------
  // Story: one section per friend, holding their words, their pictures, their voice memos.
  function section(m, p) {
    const texts = m.voices.filter((v) => v.by === p);
    const photos = m.media.map((x, i) => [x, i]).filter((pair) => pair[0].by === p);
    const memoList = m.memos.filter((x) => x.by === p);
    const isMe = p === S.me;
    const title = texts.length ? (isMe ? "How you remember it" : "How " + esc(person(p).name) + " remembers it") : (isMe ? "From you" : "From " + esc(person(p).name));
    return '<section class="c-section" id="section-' + p + '"><div class="c-by">' + face(p) + "<span>" + title + "</span></div>"
      + texts.map((v) => '<p class="c-text">' + textHtml(v.text) + (isMe ? '<button class="link" data-dialog="voice" data-id="' + v.id + '">Edit</button>'
        : mine(v, m) ? '<button class="link" data-remove="voice:' + v.id + '">Remove</button>' : "") + "</p>").join("")
      + (photos.length ? '<div class="c-photos' + (photos.length === 1 ? " one" : "") + '">' + photos.map((pair) =>
        '<button class="c-photo" data-zoom="' + pair[0].id + '" aria-label="Enlarge">' + picture(pair[0]) + badge(pair[0]) + "</button>").join("") + "</div>" : "")
      + memoList.map((x) => memoRow(x, m)).join("") + "</section>";
  }
  function storyBody(m, nav) {
    return '<div class="c-body"><div>' + nudges(m) + adders(m) + contributors(m).map((p) => section(m, p)).join("")
      + (mayAdd(m, "voices") ? '<h3 class="cap">Add how you remember it</h3>' + compose() : "") + nav + '</div><aside class="c-rail">' + facts(m) + log(m, true) + "</aside></div>";
  }
  // Scrapbook: every piece of the memory as a tile on one board.
  function tiles(m) {
    const photos = m.media.map((x, i) => '<button class="tile photo' + (i === 0 ? " w2 h2" : x.height > x.width * 1.15 ? " h2" : i % 4 === 3 ? " w2" : "")
      + '" data-by="' + x.by + '" data-zoom="' + x.id + '" aria-label="Enlarge">' + picture(x) + badge(x) + face(x.by, "small corner") + "</button>");
    const notes = m.voices.map((v) => "<" + (v.by === S.me ? 'button data-dialog="voice" data-id="' + v.id + '"' : "div") + ' class="tile note w2' + (v.text.length > 170 ? " h2" : "")
      + '" data-by="' + v.by + '" style="background:' + person(v.by).color + '24"><span>&ldquo;' + textHtml(v.text) + "&rdquo;</span><footer>" + face(v.by, "small") + esc(nameOf(v.by))
      + (v.by !== S.me && mine(v, m) ? '<button class="mini-x" data-remove="voice:' + v.id + '" aria-label="Remove this account">&times;</button>' : "") + "</footer></" + (v.by === S.me ? "button" : "div") + ">");
    const sounds = m.memos.map((x) => memoRow(x, m, "tile w2"));
    const factsTile = '<div class="tile facts w2 h2" data-by="">' + facts(m) + "</div>";
    const tileButtons = (mayAdd(m, "media") ? '<button class="chip ghost tiny" data-do="pick-media">+ Photos or videos</button>' : "")
      + (mayAdd(m, "memos") ? '<button class="chip ghost tiny" data-dialog="memo">+ Voice memo</button>' : "");
    const writes = mayAdd(m, "voices");
    const addTile = writes || tileButtons
      ? '<div class="tile add w2" data-by="">' + (writes ? '<textarea id="my-voice" placeholder="Add how you remember it"></textarea>' : "") + '<div class="bar">'
        + '<span class="row">' + tileButtons + "</span>" + (writes ? '<button class="primary" id="add-voice">Add to memory</button>' : "") + "</div></div>"
      : "";
    const take = (list) => (list.length ? list.shift() : "");
    return take(photos) + take(notes) + factsTile + take(photos) + take(notes) + take(sounds) + take(photos)
      + take(notes) + take(photos) + take(sounds) + photos.join("") + notes.join("") + sounds.join("") + addTile;
  }
  function memoryWide(m, mode) {
    const index = S.memories.indexOf(m);
    const newer = S.memories[index - 1];
    const earlier = S.memories[index + 1];
    const nav = '<div class="c-nav">' + (earlier ? '<button data-open="' + earlier.id + '"><span class="muted">&larr; Earlier</span><b>' + esc(earlier.title) + "</b></button>" : "<span></span>")
      + (newer ? '<button data-open="' + newer.id + '" style="text-align:right"><span class="muted">Newer &rarr;</span><b>' + esc(newer.title) + "</b></button>" : "<span></span>") + "</div>";
    const seg = '<div class="seg"><button data-mode="story" class="' + (mode === "story" ? "on" : "") + '">Story</button><button data-mode="board" class="' + (mode === "board" ? "on" : "") + '">Scrapbook</button></div>';
    const right = mode === "board"
      ? '<div class="d-who"><span class="muted">Show pieces from</span><button class="chip plain on" data-who="all">Everyone</button>'
        + contributors(m).map((p) => '<button class="chip" data-who="' + p + '">' + face(p, "small") + esc(nameOf(p)) + "</button>").join("") + "</div>"
      : '<span class="muted">' + counts(m) + "</span>";
    const lead = m.media[0];
    return '<article class="tinted"' + tintStyle(m) + '><div class="c-hero' + (lead ? " no-stickers" : " plain") + '">' + (lead ? picture(lead, "slice", null, "display") : "")
      + '<button class="c-back" data-close>&larr; All memories</button><div class="c-hero-text"><h1>' + esc(m.title) + '</h1><div class="sub"><span>' + whenText(m) + " &middot; " + placeLine(m) + "</span>"
      + faces(m) + (isLead(m) ? '<button class="link" data-dialog="edit-memory">Edit</button>' : "") + "</div></div></div>"
      + '<div class="w-bar"><div class="w-bar-in">' + seg + right + "</div></div>"
      + (mode === "board" ? '<div class="w-board">' + nudges(m) + '<div class="d-board">' + tiles(m) + "</div>" + nav + "</div>" : storyBody(m, nav))
      + "</article>";
  }
  function applyWho() {
    view.querySelectorAll(".tile").forEach((tile) => tile.classList.toggle("dim", who !== "all" && tile.dataset.by !== who));
    view.querySelectorAll("[data-who]").forEach((c) => c.classList.toggle("on", c.dataset.who === who));
  }

  // ---- drawing the screen -----------------------------------------------------------
  function render(keep) {
    if (!S) return;
    const wide = wideScreen.matches;
    document.body.className = wide ? "wide" : "phone";
    const r = route();
    const m = current();
    if (r.id && !m) { location.hash = "#/"; return; }
    if ((m ? m.id : "") !== lastMemoryId) { heroIndex = 0; lastMemoryId = m ? m.id : ""; }
    $("back").hidden = !m;
    $("me-button").innerHTML = face(S.me);
    if (!keep) who = "all";
    if (!m) homeView = r.home;
    if (!S.memories.length) view.innerHTML = welcome();
    else if (!m && r.home === "calendar") view.innerHTML = homeCalendar();
    else if (wide) view.innerHTML = m ? memoryWide(m, r.mode) : homeWide();
    else view.innerHTML = m ? memoryPhone(m) : homePhone();
    if (!keep) view.scrollTop = 0;
    closeMenu();
    app.classList.remove("zoomed");
    lightbox.innerHTML = "";
    editor = null;
    zoomId = null;
    if (!wide && m && m.media.length) mountHero(m, Math.min(heroIndex, m.media.length - 1));
    if (wide && m && r.mode === "board") applyWho();
    paintPlayer();
  }
  function renderKeepingScroll() {
    const top = view.scrollTop;
    const box = $("my-voice");
    const draft = box ? box.value : "";
    render(true);
    view.scrollTop = top;
    const again = $("my-voice");
    if (again && draft) again.value = draft;
  }
  function updateList() {
    const region = $("list-region");
    if (!region) return;
    region.innerHTML = route().home === "calendar" ? calendar() : wideScreen.matches ? timeline() : homePhoneBody();
  }
  function search(text, withPerson) {
    query = text;
    onlyWith = withPerson || null;
    if (searchBox.value !== text) searchBox.value = text;
    if (route().id) go(""); else updateList();
  }

  // ---- the add button's menu -----------------------------------------------------------
  function choice(icon, title, hint, attrs) {
    return '<button class="choice" ' + attrs + '><span class="dot">' + icon + "</span><span>" + title + "<small>" + hint + "</small></span></button>";
  }
  const ICON = {
    camera: '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="7" width="18" height="13" rx="3" fill="#3a1d1d"/><circle cx="12" cy="13.5" r="3.6" fill="#f3e3c3"/><rect x="8" y="4" width="8" height="4" rx="1.5" fill="#3a1d1d"/></svg>',
    mic: '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" fill="#3a1d1d"/><path d="M6 11a6 6 0 0012 0M12 17v4" fill="none" stroke="#3a1d1d" stroke-width="2" stroke-linecap="round"/></svg>',
    pen: '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20l1-5L16 4l4 4L9 19z" fill="#3a1d1d"/></svg>',
    smile: '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" fill="#3a1d1d"/><circle cx="9" cy="10" r="1.4" fill="#f3e3c3"/><circle cx="15" cy="10" r="1.4" fill="#f3e3c3"/><path d="M8 14q4 4 8 0" fill="none" stroke="#f3e3c3" stroke-width="1.8" stroke-linecap="round"/></svg>',
    pin: '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 22s7-7.2 7-12.2A7 7 0 005 9.8C5 14.800 12 22 12 22z" fill="#3a1d1d"/><circle cx="12" cy="9.800" r="2.600" fill="#f3e3c3"/></svg>',
    tag: '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 4h8l10 10-7 7L4 11z" fill="#3a1d1d"/><circle cx="8" cy="8.500" r="1.700" fill="#f3e3c3"/></svg>',
    friend: '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="4" fill="#3a1d1d"/><path d="M4 21a8 8 0 0116 0z" fill="#3a1d1d"/></svg>',
    friends: '<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3.6" fill="#3a1d1d"/><circle cx="17" cy="9" r="2.9" fill="#3a1d1d"/><path d="M2 20.5a7 7 0 0114 0z" fill="#3a1d1d"/><path d="M15.2 20.5a6 6 0 00-1.6-4.6A5.4 5.4 0 0122.5 20.5z" fill="#3a1d1d"/></svg>',
    plus: '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v16M4 12h16" stroke="#3a1d1d" stroke-width="3" stroke-linecap="round"/></svg>',
  };
  function openMenu() {
    const m = current();
    let html = "";
    if (m) {
      const firstPhoto = m.media.find((x) => x.kind === "photo");
      const offered = (mayAdd(m, "media") ? choice(ICON.camera, "Photos or videos", "From your library or camera", 'data-do="pick-media"') : "")
        + (mayAdd(m, "memos") ? choice(ICON.mic, "Voice memo", "Record what you remember", 'data-dialog="memo"') : "")
        + (mayAdd(m, "voices") ? choice(ICON.pen, "Your account", "Write how you remember it", 'data-do="write"') : "")
        + (firstPhoto && mayAdd(m, "stickers") ? choice(ICON.smile, "Sticker", "Put one on a photo", 'data-do="sticker"') : "")
        + (mayAdd(m, "places") ? choice(ICON.pin, "Place", "Where it happened", 'data-dialog="place"') + choice(ICON.tag, "Label", "Such as beach trip", 'data-dialog="label"') : "")
        + (mayAdd(m, "tags") ? choice(ICON.friend, "Friend", "Tag someone who was there", 'data-dialog="tag"') : "");
      html += "<h3>Add to &ldquo;" + esc(m.title) + "&rdquo;</h3>"
        + (offered || '<p class="muted menu-note">Only its creator adds to this memory.</p>') + "<hr>";
    }
    html += choice(ICON.plus, "Start a new memory", "Give it a name and a day", 'data-dialog="new-memory"');
    menu.innerHTML = html;
    app.classList.add("menu-open");
  }
  function closeMenu() { app.classList.remove("menu-open"); }

  // ---- a picture enlarged, where stickers go on (wide layout) -----------------------------
  function drawZoomBar(selected) {
    const found = zoomId ? findMedia(zoomId) : null;
    if (!found) { closeZoom(); return; }
    const item = found.item;
    const isPhoto = item.kind === "photo";
    const left = selected
      ? stickerControls(selected, item, false)
      : face(item.by, "small") + "<span>" + (isPhoto ? "Photo" : "Video") + " added by " + esc(nameOf(item.by, true)) + '</span><span class="lb-gap"></span>';
    $("zoom-bar").innerHTML = left
      + (isPhoto && mayAdd(found.memory, "stickers") ? '<button class="chip plain' + (trayOpen ? " on" : "") + '" data-tray>' + (trayOpen ? "Close tray" : "Add a sticker") + "</button>" : "")
      + (selected ? "" : (isPhoto && item.stickers.length ? '<button class="chip plain" data-do="toggle-stickers">' + (editor && editor.isHidden() ? "Show stickers" : "Hide stickers") + "</button>" : "")
        + '<a class="chip plain" href="/files/media/' + item.id + '/original?download=1" download>Original</a>'
        + (mine(item, found.memory) ? '<button class="chip plain" data-remove="media:' + item.id + '">Remove ' + item.kind + "</button>" : ""))
      + '<button class="primary" data-unzoom>Done</button>';
    $("zoom-tray").innerHTML = trayOpen && isPhoto ? tray() : "";
  }
  function openZoom(id, withTray) {
    const found = findMedia(id);
    if (!found) return;
    zoomId = id;
    trayOpen = !!withTray && found.item.kind === "photo";
    lightbox.innerHTML = '<div class="lb-shade" data-unzoom></div><div class="lb-box"><div class="lb-pic" id="zoom-pic"></div>'
      + '<div class="lb-panel"><div class="lb-bar" id="zoom-bar"></div><div id="zoom-tray"></div></div></div>';
    if (found.item.kind === "photo") {
      editor = editStickers($("zoom-pic"), id, { fit: "meet", onSelect: drawZoomBar });
    } else {
      editor = null;
      $("zoom-pic").innerHTML = '<video src="/files/media/' + id + '/original" controls autoplay playsinline></video>';
    }
    app.classList.add("zoomed");
    drawZoomBar(null);
  }
  // Closing redraws the page underneath, so its pictures show the stickers just placed.
  function closeZoom() {
    if (!app.classList.contains("zoomed")) return;
    renderKeepingScroll();
  }

  // ---- dialogs -------------------------------------------------------------------------------
  function openDialog(html) {
    closeMenu();
    closeFaceMenu();
    dialog.innerHTML = '<button class="x" data-dialog-close aria-label="Close">&times;</button>' + html;
    app.classList.add("dialog-open");
    const first = dialog.querySelector("input:not([type=hidden]), textarea");
    if (first && wideScreen.matches) first.focus();
  }
  function closeDialog() {
    if (recording) stopRecording(true);
    if ($("me-name")) saveMyName();
    if ($("wl-name")) finishWelcome();
    app.classList.remove("dialog-open");
    dialog.innerHTML = "";
  }
  // "When?" in the start and edit dialogs. Nobody has to know the exact day: it can come from the photos,
  // be one day, several, or only roughly a month or a year.
  const WHEN_KINDS = [["unknown", "From my photos"], ["day", "One day"], ["range", "Several days"], ["rough", "Roughly"]];
  function whenFields(kind, m) {
    const day = m && m.precision !== "unknown" ? m.day : "";
    const parts = day ? dayParts(day) : null;
    if (kind === "unknown") return '<p class="hint" style="margin:0 0 12px">No need to remember. The days are taken from your photos and videos when you add them.</p>';
    if (kind === "day") return '<label>Day<input type="date" id="wh-day" value="' + day + '"></label>';
    if (kind === "range") {
      const end = (m && m.end_day) || "";
      return '<div class="two"><label>From<input type="date" id="wh-day" value="' + day + '"' + (end ? ' max="' + end + '"' : "") + "></label>"
        + '<label>To<input type="date" id="wh-end" value="' + end + '"' + (day ? ' min="' + day + '"' : "") + "></label></div>"
        + '<p class="hint" id="wh-note" style="margin:-4px 0 10px" hidden></p>';
    }
    const monthNow = m && m.precision === "month" ? Number(m.day.split("-")[1]) : 0;
    return '<div class="two"><label>Month<select id="wh-month"><option value="">Not sure</option>'
      + MONTHS.map((name, i) => '<option value="' + String(i + 1).padStart(2, "0") + '"' + (monthNow === i + 1 ? " selected" : "") + ">" + name + "</option>").join("") + "</select></label>"
      + '<label>Year<input type="text" inputmode="numeric" id="wh-year" maxlength="4" placeholder="' + new Date().getFullYear() + '" value="' + (parts ? parts.year : "") + '"></label></div>';
  }
  function whenForm(m) {
    whenKind = !m || m.precision === "unknown" ? "unknown" : m.precision !== "day" ? "rough" : m.end_day ? "range" : "day";
    return '<div class="cap" style="margin-top:4px">When?</div><div class="seg small" id="when-kind">'
      + WHEN_KINDS.map((k) => '<button data-when="' + k[0] + '" class="' + (k[0] === whenKind ? "on" : "") + '">' + k[1] + "</button>").join("")
      + '</div><div id="when-fields" style="margin-top:12px">' + whenFields(whenKind, m) + "</div>";
  }
  // What the "When?" part says, as the server takes it; null (with the missing box focused) when it is unfinished.
  function readWhen() {
    const value = (id) => { const el = $(id); return el ? el.value.trim() : ""; };
    const need = (id) => { const el = $(id); if (el) el.focus(); return null; };
    if (whenKind === "unknown") return { precision: "unknown" };
    if (whenKind === "day") return value("wh-day") ? { precision: "day", day: value("wh-day") } : need("wh-day");
    if (whenKind === "range") {
      if (!value("wh-day")) return need("wh-day");
      if (!value("wh-end")) return need("wh-end");
      if (value("wh-end") < value("wh-day")) {
        const note = $("wh-note");
        if (note) { note.hidden = false; note.textContent = "The last day cannot be before the first day."; }
        return need("wh-end");
      }
      return { precision: "day", day: value("wh-day"), end_day: value("wh-end") };
    }
    if (!/^(19|20|21)\d\d$/.test(value("wh-year"))) return need("wh-year");
    return value("wh-month")
      ? { precision: "month", day: value("wh-year") + "-" + value("wh-month") + "-01" }
      : { precision: "year", day: value("wh-year") + "-01-01" };
  }
  // Who may add what: set by the memory's creator when starting it, or later from Edit; folded to one line until opened.
  function limitsSummary(get) {
    const kept = ADD_KINDS.filter((k) => get(k[0]) !== "everyone");
    return kept.length ? kept.map((k) => k[1] + ": " + WHO_WORDS[get(k[0])].toLowerCase()).join("; ") : "Everyone can add everything";
  }
  function limitsForm(m) {
    const get = (kind) => limitOf(m, kind);
    return '<div class="cap" style="margin-top:16px">What friends can add</div>'
      + '<button class="limits-row" data-do="limits-open" aria-expanded="false" aria-controls="limits"><span id="limits-summary">' + esc(limitsSummary(get)) + '</span><span class="caret" aria-hidden="true">&#9662;</span></button>'
      + (m ? "" : '<p class="hint" style="margin:6px 0 0">Keep some kinds of things to co-creators or just you. You can change it later in Edit.</p>')
      + '<div class="limits" id="limits" hidden>' + ADD_KINDS.map((k) => "<label>" + k[1] + '<select data-limit="' + k[0] + '">'
        + Object.keys(WHO_WORDS).map((w) => '<option value="' + w + '"' + (get(k[0]) === w ? " selected" : "") + ">" + WHO_WORDS[w] + "</option>").join("") + "</select></label>").join("")
      + '<p class="hint">Everyone means co-creators, moderators and contributors. You can always add anything, and what is already added stays.</p></div>';
  }
  function readLimits() {
    const box = $("limits");
    if (!box) return null;
    const chosen = {};
    box.querySelectorAll("[data-limit]").forEach((el) => { chosen[el.dataset.limit] = el.value; });
    return chosen;
  }
  function newMemoryDialog() {
    openDialog("<h2>Start a memory</h2>"
      + '<label>What was it?<input type="text" id="nm-title" maxlength="120" placeholder="Santa Monica beach day"></label>'
      + whenForm(null)
      + limitsForm(null)
      + '<div class="bar"><button class="primary" data-do="create-memory">Start memory</button></div>'
      + '<p class="hint">You can add photos, voice memos and friends once it is started. Only the people you tag will see it.</p>');
  }
  function editMemoryDialog(m) {
    openDialog("<h2>Edit this memory</h2>"
      + '<label>Title<input type="text" id="em-title" maxlength="120" value="' + esc(m.title) + '"></label>'
      + whenForm(m)
      + (m.photo_day ? '<p class="hint" style="margin:0 0 10px">Your photos were taken ' + spanText(m.photo_day, m.photo_end_day, "day") + ".</p>" : "")
      + (m.keeper === S.me ? limitsForm(m) : "")
      + '<div class="bar">' + (m.keeper === S.me ? '<button class="danger left" data-remove="memory:' + m.id + '">Remove this memory</button>' : "")
      + '<button class="primary" data-do="save-memory">Save</button></div>');
  }
  function tagDialog(m) {
    const inMemory = m.people.map((t) => t.person);
    const known = S.people.filter((p) => !inMemory.includes(p.id));
    openDialog("<h2>Who else was there?</h2>"
      + (known.length ? '<div class="row" style="margin-bottom:16px">' + known.map((p) => '<button class="chip" data-do="tag" data-id="' + p.id + '">' + face(p.id, "small") + esc(p.name) + pendingMark(p.id) + "</button>").join("") + "</div>" : "")
      + '<label>Someone new<input type="text" id="tg-name" maxlength="60" placeholder="Their name"></label>'
      + '<label>Their email (optional)<input type="email" id="tg-email" maxlength="200" placeholder="name@example.com"></label>'
      + '<div class="bar"><button class="primary" data-do="tag-new">Tag them</button></div>'
      + '<p class="hint">Tagging someone lets them see this memory and add to it. Their email is how the app recognises them when they sign in.</p>');
  }
  function placeDialog() {
    foundPlaces = [];
    openDialog("<h2>Where did it happen?</h2>"
      + '<label>Search for a place<input type="search" id="pl-q" placeholder="Santa Monica Pier" autocomplete="off"></label>'
      + '<div class="results" id="pl-results"></div>'
      + '<p class="hint">You can add several places to one memory. Place search by OpenStreetMap.</p>');
  }
  async function runPlaceSearch() {
    const input = $("pl-q");
    const box = $("pl-results");
    if (!input || !box) return;
    const q = input.value.trim();
    if (q.length < 2) { box.innerHTML = ""; return; }
    const asWritten = '<button class="result" data-do="place-typed">Use &ldquo;' + esc(q) + '&rdquo; as written<small>Without a spot on the map</small></button>';
    box.innerHTML = '<p class="muted">Searching&hellip;</p>';
    try {
      const data = await api("GET", "/api/places/search?q=" + encodeURIComponent(q));
      if (!$("pl-q") || $("pl-q").value.trim() !== q) return;
      foundPlaces = data.places;
      box.innerHTML = foundPlaces.map((p, i) => '<button class="result" data-do="pick-place" data-index="' + i + '">' + esc(p.name) + "<small>" + esc(p.detail) + "</small></button>").join("")
        + (foundPlaces.length ? "" : '<p class="muted">No place found by that name.</p>') + asWritten;
    } catch (e) {
      box.innerHTML = '<p class="muted">' + esc(e.message) + "</p>" + asWritten;
    }
  }
  function labelDialog(m) {
    const have = m.labels.map((l) => l.name);
    const others = Array.from(new Set(S.memories.flatMap((x) => x.labels.map((l) => l.name)))).filter((n) => !have.includes(n));
    openDialog("<h2>Add a label</h2>"
      + '<label>Label<input type="text" id="lb-name" maxlength="60" placeholder="beach trip"></label>'
      + (others.length ? '<div class="row" style="margin-bottom:14px">' + others.map((n) => '<button class="chip plain" data-do="label" data-name="' + esc(n) + '">' + esc(n) + "</button>").join("") + "</div>" : "")
      + '<div class="bar"><button class="primary" data-do="label-new">Add label</button></div>');
  }
  function voiceDialog(m, id) {
    const v = m.voices.find((x) => x.id === id);
    if (!v) return;
    openDialog("<h2>How you remember it</h2>"
      + '<textarea id="ev-text" maxlength="20000">' + esc(v.text) + "</textarea>"
      + '<div class="bar"><button class="danger left" data-remove="voice:' + v.id + '">Remove</button><button class="primary" data-do="save-voice" data-id="' + v.id + '">Save</button></div>');
  }
  function memoDialog() {
    openDialog("<h2>Voice memo</h2>"
      + '<div class="rec" id="rec-state"><span class="dot"></span><span id="rec-text">Record what you remember, in your own voice.</span></div>'
      + '<div class="bar"><button class="chip plain left" data-do="pick-audio">Choose a recording instead</button><button class="primary" id="rec-button" data-do="record">Record</button></div>');
  }
  function photoDialog(m) {
    const item = m.media[heroIndex];
    if (!item) return;
    openDialog("<h2>This " + item.kind + "</h2>"
      + '<p class="muted" style="margin-bottom:14px">' + esc(item.name) + " &middot; added by " + esc(nameOf(item.by, true)) + "</p>"
      + '<div class="row"><a class="chip plain" href="/files/media/' + item.id + '/original?download=1" download>Download the original</a>'
      + (item.kind === "photo" && item.stickers.length ? '<button class="chip plain" data-do="toggle-stickers">' + (editor && editor.isHidden() ? "Show stickers" : "Hide stickers") + "</button>" : "")
      + (mine(item, m) ? '<button class="chip plain" data-remove="media:' + item.id + '">Remove this ' + item.kind + "</button>" : "") + "</div>");
  }
  // ---- your face's menu: you (your name, photo and settings), and your friends ---------------------------
  function friendsOf() {
    return S.people.filter((p) => !p.is_me);
  }
  // Someone tagged or invited who has not opened Memolens yet, wherever people are listed.
  function pendingMark(id) {
    const p = person(id);
    return !p.is_me && !p.has_joined && !p.has_left ? ' <span class="pending">(Pending)</span>' : "";
  }
  function openFaceMenu() {
    const friends = friendsOf();
    const pending = friends.filter((p) => !p.has_joined && !p.has_left).length;
    const count = friends.length
      ? friends.length + (friends.length === 1 ? " friend" : " friends") + (pending ? ", " + pending + " pending" : "")
      : "Invite the people you share memories with";
    $("face-menu").innerHTML = '<button class="choice" role="menuitem" data-dialog="you">' + face(S.me, "mid") + "<span>" + esc(person(S.me).name) + "<small>Name, photo, settings</small></span></button>"
      + '<button class="choice" role="menuitem" data-dialog="friends"><span class="dot">' + ICON.friends + "</span><span>Friends<small>" + count + "</small></span></button>";
    app.classList.add("face-open");
    $("me-button").setAttribute("aria-expanded", "true");
  }
  function closeFaceMenu() {
    app.classList.remove("face-open");
    $("me-button").setAttribute("aria-expanded", "false");
  }
  // You: your photo, and the one name everyone sees, where a nickname or a handle does as well as a real name.
  // The name is saved as you go.
  let faceFrom = "you";
  function youDialog() {
    const me = person(S.me);
    openDialog("<h2>You</h2>"
      + '<div class="me-edit you">' + face(S.me, "big") + '<div class="row">'
      + '<button class="chip plain" data-do="pick-face">' + (me.photo ? "Change your photo" : "Add a photo of yourself") + "</button>"
      + (me.photo ? '<button class="link" data-do="remove-face">Remove it</button>' : "") + "</div></div>"
      + '<label>Name or nickname<input type="text" id="me-name" maxlength="60" value="' + esc(me.name) + '">'
      + '<span class="under">What everyone sees, everywhere in Memolens. A nickname or a handle, like your Discord name, is fine.</span></label>'
      + '<div class="bar"><button class="primary" data-do="done-me">Done</button></div>'
      + (S.is_owner ? "" : '<div class="quiet-row"><button class="link" data-dialog="leave-app">Leave Memolens</button></div>'));
  }
  // Friends: everyone you share memories with, most memories together first, with a box to find one by name;
  // a tap on a friend shows the memories you share.
  function togetherCount(id) {
    return S.memories.filter((m) => m.people.some((t) => t.person === id)).length;
  }
  function friendNote(p) {
    if (p.has_left) return "Has left Memolens";
    const n = togetherCount(p.id);
    if (n) return n + (n === 1 ? " memory" : " memories") + " together";
    return p.has_joined ? "No memories together yet" : "Invited, no memories yet";
  }
  function friendRows(find) {
    const q = (find || "").trim().toLowerCase();
    const friends = friendsOf().map((p, i) => ({ p: p, n: togetherCount(p.id), i: i }))
      .sort((a, b) => b.n - a.n || a.i - b.i).map((x) => x.p)
      .filter((p) => !q || p.name.toLowerCase().includes(q));
    if (!friends.length) {
      return '<p class="muted fr-none">' + (q ? "Nobody called &ldquo;" + esc(find.trim()) + "&rdquo; yet." : "No friends here yet. Invite the people you share memories with.") + "</p>";
    }
    return friends.map((p) => '<button class="friend-row" data-do="friend" data-id="' + p.id + '">' + face(p.id, "mid")
      + "<span>" + esc(p.name) + pendingMark(p.id) + "<small>" + friendNote(p) + "</small></span></button>").join("");
  }
  function friendsDialog() {
    openDialog("<h2>Friends</h2>"
      + (friendsOf().length > 1 ? '<div class="fr-find"><input type="search" id="fr-find" placeholder="Find a friend" autocomplete="off" aria-label="Find a friend"></div>' : "")
      + '<div id="fr-list">' + friendRows("") + "</div>"
      + '<div class="invite-row"><button class="primary" data-dialog="invite">+ Invite a friend</button><small>They see the memories you tag them in.</small></div>');
  }
  // Inviting is its own short step: a name or nickname, an email, and from inside a memory (where the person
  // asking may tag friends), a tag into it as well.
  function inviteDialog() {
    const m = current();
    const tagsToo = m && mayAdd(m, "tags");
    openDialog("<h2>Invite a friend</h2>"
      + '<label>Name or nickname<input type="text" id="iv-name" maxlength="60" placeholder="Their name or handle"></label>'
      + '<label>Email<input type="email" id="iv-email" maxlength="200" placeholder="name@example.com"><span class="under">How Memolens knows them when they sign in</span></label>'
      + (tagsToo ? '<p class="hint invite-tag">They&rsquo;ll be tagged in &ldquo;' + esc(m.title) + "&rdquo;, so they see it straight away.</p>" : "")
      + '<div class="bar"><button class="link left" data-dialog="friends">Back</button><button class="primary" data-do="invite">Invite</button></div>'
      + '<p class="hint">' + (S.is_owner
        ? "For now, also press Share in Imbue Studio and give their email access, so they can open Memolens."
        : "They can open Memolens once the person who runs it lets their email in.") + "</p>");
  }
  // A friend's first visit: who brought them in, and what everyone should call them (the name the inviter typed,
  // which they can swap for a nickname or a handle before anyone sees more). Closing it any way keeps the name.
  let welcomeDraft = null;
  let welcomeSending = null;
  function welcomeDialog() {
    const w = S.welcome;
    if (!w) return;
    const me = person(S.me);
    const by = w.invited_by ? esc(person(w.invited_by).name) : "";
    const title = w.memory_title ? "&ldquo;" + esc(w.memory_title) + "&rdquo;" : "";
    const line = by && title ? by + " invited you to " + title + "." : by ? by + " invited you." : title ? "You were tagged in " + title + "." : "";
    openDialog("<h2>Welcome to Memolens</h2>"
      + (line ? '<p class="muted" style="margin-bottom:14px">' + line + "</p>" : "")
      + '<label>What should people call you?<input type="text" id="wl-name" maxlength="60" value="' + esc(welcomeDraft == null ? me.name : welcomeDraft) + '">'
      + '<span class="under">Your name, a nickname or a handle. Everyone in Memolens sees it; change it any time from your face.</span></label>'
      + '<div class="row welcome-face">' + face(S.me, "mid") + '<button class="chip plain" data-do="welcome-face">' + (me.photo ? "Change your photo" : "+ Add a photo") + "</button></div>"
      + '<div class="bar"><button class="primary" data-do="welcome-done">Start</button></div>');
  }
  function finishWelcome() {
    const input = $("wl-name");
    if (welcomeSending) return welcomeSending;
    if (!input || !S.welcome) return Promise.resolve(S);
    const typed = input.value.trim() || person(S.me).name;
    welcomeSending = change("POST", "/api/me/welcome", { name: typed }).then((done) => { welcomeSending = null; welcomeDraft = null; return done; });
    return welcomeSending;
  }
  let nameSave = Promise.resolve();
  let nameSending = null;
  function saveMyName() {
    const input = $("me-name");
    if (!input) return nameSave;
    const typed = input.value.trim();
    if (!typed) { input.value = person(S.me).name; return nameSave; }
    if (typed === person(S.me).name || typed === nameSending) return nameSave;
    nameSending = typed;
    nameSave = change("PATCH", "/api/me", { name: typed }, "Name saved").then((done) => { nameSending = null; return done; });
    return nameSave;
  }
  // The creator and co-creators choose what someone else in the memory is, or take them out of it.
  function personDialog(m, id) {
    const role = roleOf(id, m);
    const name = nameOf(id);
    const choices = [
      ["co-creator", "Co-creator", "Runs the memory with its creator: renames and re-dates it, picks co-creators and moderators, removes what others added"],
      ["moderator", "Moderator", "Removes what contributors and other moderators added"],
      ["contributor", "Contributor", "Adds to the memory, and removes only their own things"],
    ];
    openDialog("<h2>" + esc(name) + " in this memory</h2>"
      + '<p class="muted" style="margin-bottom:8px">' + esc(name) + " is " + (role === "contributor" ? "a contributor" : "a " + role) + ".</p>"
      + choices.map((c) => '<button class="result' + (c[0] === role ? " on" : "") + '" data-do="set-role" data-id="' + id + '" data-role="' + c[0] + '">'
        + c[1] + (c[0] === role ? " (now)" : "") + "<small>" + c[2] + "</small></button>").join("")
      + (mayTakeAway(id, m) ? '<div class="bar" style="margin-top:12px"><button class="danger left" data-untag="' + id + '">Take ' + esc(name) + " out of this memory</button></div>" : ""));
  }
  function leaveDialog(m) {
    const what = addedBy(m, S.me);
    openDialog("<h2>Leave &ldquo;" + esc(m.title) + "&rdquo;?</h2>"
      + '<p class="muted" style="margin-bottom:10px">It will no longer show on your timeline or calendar. Anyone still in it can tag you again.</p>'
      + (what
        ? '<p class="muted" style="margin-bottom:6px">You added ' + what + ".</p>"
          + '<button class="result" data-do="leave-memory" data-take="0">Leave, and keep what I added here<small>It stays in the memory, with your name on it.</small></button>'
          + '<button class="result leave-take" data-do="leave-memory" data-take="1">Leave, and take what I added with me<small>It is erased for good. This can&rsquo;t be undone.</small></button>'
        : '<div class="bar"><button class="primary" data-do="leave-memory" data-take="0">Leave this memory</button></div>'));
  }
  function leaveAppDialog() {
    const kept = S.memories.filter((x) => x.keeper === S.me).length;
    openDialog("<h2>Leave Memolens?</h2>"
      + '<p class="muted" style="margin-bottom:10px">You will be taken out of every memory you are in.'
      + (kept ? " The " + (kept === 1 ? "memory" : kept + " memories") + " you created pass" + (kept === 1 ? "es" : "") + " to a co-creator, else a moderator, else whoever was tagged first; one with nobody else in it is removed." : "")
      + "</p>"
      + '<button class="result" data-do="leave-app" data-take="0">Leave, and keep what I added<small>Your photos, words and stickers stay in friends&rsquo; memories, with your name on them.</small></button>'
      + '<button class="result leave-take" data-do="leave-app" data-take="1">Leave, and take everything I added<small>Erased for good from every memory, your photo of yourself too. This can&rsquo;t be undone.</small></button>');
  }

  // ---- voice memos: playing and recording --------------------------------------------------------
  function paintPlayer() {
    document.querySelectorAll("[data-memo]").forEach((el) => {
      const on = el.dataset.memo === playingId;
      const length = Number(el.dataset.duration) || player.duration || 0;
      const done = on && length ? Math.min(1, player.currentTime / length) : 0;
      const bars = el.querySelectorAll(".wave i");
      bars.forEach((bar, i) => bar.classList.toggle("heard", on && i < done * bars.length));
      el.classList.toggle("playing", on && !player.paused);
    });
  }
  function togglePlay(id) {
    if (playingId === id && !player.paused) { player.pause(); return; }
    if (playingId !== id) { player.src = "/files/memo/" + id; playingId = id; }
    player.play().catch(() => say("This recording will not play in this browser."));
  }
  ["timeupdate", "play", "pause", "ended"].forEach((name) => player.addEventListener(name, paintPlayer));
  player.addEventListener("ended", () => { player.currentTime = 0; });

  function peaksOf(buffer, count) {
    const data = buffer.getChannelData(0);
    const step = Math.max(1, Math.floor(data.length / count));
    const out = [];
    let top = 0;
    for (let i = 0; i < count; i++) {
      let peak = 0;
      for (let j = i * step; j < Math.min(data.length, (i + 1) * step); j += 16) peak = Math.max(peak, Math.abs(data[j]));
      out.push(peak);
      top = Math.max(top, peak);
    }
    return out.map((v) => (top ? Math.round((v / top) * 1000) / 1000 : 0));
  }
  async function uploadMemo(blob, name, seconds) {
    const m = current();
    if (!m) return;
    const text = $("rec-text");
    if (text) text.textContent = "Saving…";
    let duration = seconds || 0;
    let peaks = [];
    try {
      const Context = window.AudioContext || window.webkitAudioContext;
      const context = new Context();
      const buffer = await context.decodeAudioData(await blob.arrayBuffer());
      duration = buffer.duration || duration;
      peaks = peaksOf(buffer, 64);
      context.close();
    } catch (e) {
      peaks = [];
    }
    const form = new FormData();
    form.append("files", blob, name);
    form.append("duration", String(duration));
    form.append("peaks", JSON.stringify(peaks));
    try { S = await api("POST", "/api/memories/" + m.id + "/memos", form); } catch (e) {
      say(e.message);
      if (text) text.textContent = "That could not be saved. Try again.";
      return;
    }
    closeDialog();
    afterChange();
    say("Voice memo added");
  }
  function stopRecording(discard) {
    if (!recording) return;
    recording.discard = !!discard;
    clearInterval(recording.timer);
    recording.recorder.stop();
  }
  async function startRecording() {
    if (!navigator.mediaDevices || !window.MediaRecorder) { say("Recording is not available in this browser. Choose a recording instead."); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) {
      // Say which it is: the person said no (or this page was never offered the microphone), or there is none.
      const text = $("rec-text");
      const why = e && (e.name === "NotAllowedError" || e.name === "SecurityError")
        ? "The microphone is blocked for this app. Allow it in your browser's site settings, then try again, or choose a recording instead."
        : e && e.name === "NotFoundError"
          ? "No microphone was found on this device. Choose a recording instead."
          : "The microphone could not be started. Choose a recording instead.";
      if (text) text.textContent = why; else say(why);
      return;
    }
    const recorder = new MediaRecorder(stream);
    const chunks = [];
    const started = Date.now();
    const session = { recorder: recorder, discard: false, timer: 0 };
    recorder.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
    recorder.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      recording = null;
      if (session.discard) return;
      const type = recorder.mimeType || "audio/webm";
      const ext = type.includes("mp4") ? ".m4a" : type.includes("ogg") ? ".ogg" : ".webm";
      uploadMemo(new Blob(chunks, { type: type }), "voice-memo" + ext, (Date.now() - started) / 1000);
    };
    recording = session;
    recorder.start();
    const state = $("rec-state");
    const button = $("rec-button");
    if (state) state.classList.add("live");
    if (button) button.textContent = "Stop and save";
    const tick = () => { const text = $("rec-text"); if (text) text.textContent = "Recording " + clock((Date.now() - started) / 1000); };
    tick();
    session.timer = setInterval(tick, 500);
  }

  // ---- adding photos and videos -------------------------------------------------------------------
  async function uploadMedia(files) {
    const m = current();
    if (!m || !files.length) return;
    let done = 0;
    const failed = [];
    for (const file of files) {
      say("Adding " + (done + failed.length + 1) + " of " + files.length + "…", null, true);
      const form = new FormData();
      form.append("files", file, file.name);
      try { S = await api("POST", "/api/memories/" + m.id + "/media", form); done += 1; } catch (e) { failed.push(e.message); }
    }
    afterChange();
    if (failed.length) say(failed[0] + (failed.length > 1 ? " (" + failed.length + " files were not added)" : ""));
    else say(done === 1 ? "Added to memory" : done + " added to memory");
  }
  $("pick-media").addEventListener("change", (event) => {
    const files = Array.from(event.target.files || []);
    event.target.value = "";
    uploadMedia(files);
  });
  $("pick-face").addEventListener("change", async (event) => {
    const file = (event.target.files || [])[0];
    event.target.value = "";
    if (!file) return;
    const form = new FormData();
    form.append("files", file, file.name);
    if (await change("POST", "/api/me/photo", form, "That is you now")) { if (faceFrom === "welcome") welcomeDialog(); else youDialog(); }
  });
  $("pick-audio").addEventListener("change", (event) => {
    const file = (event.target.files || [])[0];
    event.target.value = "";
    if (file) uploadMemo(file, file.name, 0);
  });

  // ---- the things buttons do ------------------------------------------------------------------------
  async function act(name, target) {
    const m = current();
    const value = (id) => { const el = $(id); return el ? el.value.trim() : ""; };
    if (name === "show-menu") {
      const wrap = target.closest(".show-wrap");
      const opening = !wrap.classList.contains("open");
      closeShowMenu();
      if (opening) { wrap.classList.add("open"); target.setAttribute("aria-expanded", "true"); }
      return;
    }
    if (name === "show") {
      show = target.dataset.show;
      try { localStorage.setItem("memolens.show", show); } catch (e) { /* the choice lasts this visit only */ }
      closeShowMenu();
      renderKeepingScroll();
      return;
    }
    if (name === "pick-media") { closeMenu(); $("pick-media").click(); return; }
    if (name === "pick-audio") { $("pick-audio").click(); return; }
    if (name === "day") { dayDialog(target.dataset.day); return; }
    if (name === "record") { if (recording) stopRecording(false); else startRecording(); return; }
    if (name === "write") {
      closeMenu();
      const box = $("my-voice");
      if (box) { box.scrollIntoView({ block: "center" }); box.focus(); }
      return;
    }
    if (name === "sticker" && m) {
      closeMenu();
      const firstPhoto = m.media.findIndex((x) => x.kind === "photo");
      if (firstPhoto < 0) return;
      if (wideScreen.matches) openZoom(m.media[firstPhoto].id, true);
      else { if (m.media[heroIndex].kind !== "photo") mountHero(m, firstPhoto); openDialog("<h2>Put a sticker on this photo</h2>" + tray()); }
      return;
    }
    if (name === "toggle-stickers" && editor) {
      editor.toggleHidden();
      if (app.classList.contains("dialog-open")) closeDialog();
      if (app.classList.contains("zoomed")) drawZoomBar(null);
      return;
    }
    if (name === "create-memory") {
      const title = value("nm-title");
      if (!title) { $("nm-title").focus(); return; }
      const when = readWhen();
      if (!when) return;
      let made;
      const limits = readLimits();
      try { made = await api("POST", "/api/memories", Object.assign({ title: title }, when, limits ? { limits: limits } : {})); } catch (e) { say(e.message); return; }
      S = made;
      closeDialog();
      query = "";
      onlyWith = null;
      searchBox.value = "";
      go(made.made);
      return;
    }
    if (name === "save-memory" && m) {
      const title = value("em-title");
      if (!title) { $("em-title").focus(); return; }
      const when = readWhen();
      if (!when) return;
      const limits = readLimits();
      if (await change("PATCH", "/api/memories/" + m.id, Object.assign({ title: title }, when, limits ? { limits: limits } : {}), "Saved")) closeDialog();
      return;
    }
    if (name === "days-from-photos" && m) { change("POST", "/api/memories/" + m.id + "/days-from-photos", undefined, "Days taken from your photos"); return; }
    if (name === "places-from-photos" && m) {
      const before = m.places.length;
      say("Looking up where your photos were taken\u2026", null, true);
      const after = await change("POST", "/api/memories/" + m.id + "/places-from-photos");
      const now = after && current();
      if (now) say(now.places.length > before ? "Added from your photos" : "Those spots are already covered by the places here");
      return;
    }
    if (name === "set-role" && m) {
      const role = target.dataset.role;
      closeDialog();
      change("POST", "/api/memories/" + m.id + "/roles", { person_id: target.dataset.id, role: role }, nameOf(target.dataset.id) + " is now a " + role);
      return;
    }
    if (name === "leave-memory" && m) {
      const take = target.dataset.take === "1";
      closeDialog();
      if (await change("POST", "/api/memories/" + m.id + "/leave", { is_taking_contributions: take }, take ? "You left, and took what you added" : "You left this memory")) go("");
      return;
    }
    if (name === "leave-app") {
      const take = target.dataset.take === "1";
      closeDialog();
      if (await change("POST", "/api/me/leave", { is_taking_contributions: take }, "You left Memolens")) go("");
      return;
    }
    if (name === "tag" && m) { closeDialog(); change("POST", "/api/memories/" + m.id + "/people", { person_id: target.dataset.id }, "Tagged"); return; }
    if (name === "tag-new" && m) {
      const friend = value("tg-name");
      if (!friend) { $("tg-name").focus(); return; }
      const email = value("tg-email");
      if (await change("POST", "/api/memories/" + m.id + "/people", email ? { name: friend, email: email } : { name: friend }, friend + " tagged")) closeDialog();
      return;
    }
    if (name === "pick-place" && m) {
      const place = foundPlaces[Number(target.dataset.index)];
      if (!place) return;
      closeDialog();
      change("POST", "/api/memories/" + m.id + "/places", place, "Place added");
      return;
    }
    if (name === "place-typed" && m) {
      const typed = value("pl-q");
      closeDialog();
      if (typed) change("POST", "/api/memories/" + m.id + "/places", { name: typed }, "Place added");
      return;
    }
    if ((name === "label" || name === "label-new") && m) {
      const label = name === "label" ? target.dataset.name : value("lb-name");
      if (!label) { $("lb-name").focus(); return; }
      closeDialog();
      change("POST", "/api/memories/" + m.id + "/labels", { name: label }, "Label added");
      return;
    }
    if (name === "save-voice") {
      const text = value("ev-text");
      if (!text) { $("ev-text").focus(); return; }
      if (await change("PATCH", "/api/voices/" + target.dataset.id, { text: text }, "Saved")) closeDialog();
      return;
    }
    if (name === "welcome-face") { welcomeDraft = value("wl-name"); faceFrom = "welcome"; $("pick-face").click(); return; }
    if (name === "welcome-done") {
      const done = await finishWelcome();
      if (done) { closeDialog(); say("Welcome, " + person(S.me).name); }
      return;
    }
    if (name === "limits-open") {
      const box = $("limits");
      box.hidden = !box.hidden;
      target.setAttribute("aria-expanded", String(!box.hidden));
      target.classList.toggle("open", !box.hidden);
      return;
    }
    if (name === "face-menu") { if (app.classList.contains("face-open")) closeFaceMenu(); else { closeMenu(); openFaceMenu(); } return; }
    if (name === "pick-face") { faceFrom = "you"; $("pick-face").click(); return; }
    if (name === "remove-face") { if (await change("DELETE", "/api/me/photo", undefined, "Photo removed")) youDialog(); return; }
    if (name === "done-me") { await saveMyName(); closeDialog(); return; }
    if (name === "friend") {
      const friend = person(target.dataset.id);
      closeDialog();
      search(friend.name, friend.id);
      return;
    }
    if (name === "invite") {
      const friend = value("iv-name");
      if (!friend) { $("iv-name").focus(); return; }
      const email = value("iv-email");
      const body = email ? { name: friend, email: email } : { name: friend };
      const tagsToo = m && mayAdd(m, "tags");
      if (await change("POST", tagsToo ? "/api/memories/" + m.id + "/people" : "/api/people", body, friend + (tagsToo ? " invited and tagged" : " invited"))) friendsDialog();
    }
  }
  function openNamedDialog(kind, target) {
    const m = current();
    if (kind === "new-memory") newMemoryDialog();
    else if (kind === "people" || kind === "friends") friendsDialog();
    else if (kind === "you") youDialog();
    else if (kind === "leave-app") leaveAppDialog();
    else if (kind === "invite") inviteDialog();
    else if (!m) return;
    else if (kind === "leave") leaveDialog(m);
    else if (kind === "edit-memory") editMemoryDialog(m);
    else if (kind === "tag") tagDialog(m);
    else if (kind === "place") placeDialog();
    else if (kind === "label") labelDialog(m);
    else if (kind === "memo") memoDialog();
    else if (kind === "voice") voiceDialog(m, target.dataset.id);
    else if (kind === "photo") photoDialog(m);
  }
  const REMOVED_WORDS = { memory: "Memory removed", media: "Removed", memo: "Voice memo removed", voice: "Account removed", place: "Place removed", label: "Label removed", sticker: "Sticker removed" };

  // ---- clicks, typing, and keeping up to date ----------------------------------------------------------
  document.addEventListener("click", (event) => {
    const target = event.target.closest("[data-person],[data-open],[data-close],[data-home],[data-home-view],[data-mode],[data-media],[data-zoom],[data-unzoom],[data-tray],[data-emoji],[data-stk-size],[data-stk-remove],[data-search],[data-play],[data-who],[data-dialog],[data-dialog-close],[data-when],[data-do],[data-remove],[data-untag],[data-undo],#add-voice,#plus");
    if (!event.target.closest("#menu,#plus")) closeMenu();
    if (!event.target.closest(".show-wrap")) closeShowMenu();
    if (!event.target.closest("#face-menu,#me-button")) closeFaceMenu();
    if (!target || !S) return;
    const r = route();
    const data = target.dataset;
    if (target.id === "plus") { if (app.classList.contains("menu-open")) closeMenu(); else openMenu(); return; }
    if (data.undo) {
      const parts = data.undo.split(":");
      toast.classList.remove("on");
      change("POST", "/api/restore", { kind: parts[0], id: parts[1] }, "Put back");
      return;
    }
    if (data.remove) {
      const parts = data.remove.split(":");
      if (app.classList.contains("dialog-open")) closeDialog();
      change("POST", "/api/remove", { kind: parts[0], id: parts[1] }, REMOVED_WORDS[parts[0]] || "Removed", { kind: parts[0], id: parts[1] });
      return;
    }
    if (data.person) { const m = current(); if (m) personDialog(m, data.person); return; }
    if (data.untag) { if (app.classList.contains("dialog-open")) closeDialog(); change("DELETE", "/api/memories/" + r.id + "/people/" + data.untag, undefined, "Taken out of this memory"); return; }
    if ("dialogClose" in data) { closeDialog(); return; }
    if (data.when) {
      whenKind = data.when;
      const m = current();
      dialog.querySelectorAll("[data-when]").forEach((b) => b.classList.toggle("on", b.dataset.when === whenKind));
      $("when-fields").innerHTML = whenFields(whenKind, $("em-title") ? m : null);
      return;
    }
    if (data.dialog) { openNamedDialog(data.dialog, target); return; }
    if (data.do) { act(data.do, target); return; }
    if (data.open) { if (app.classList.contains("dialog-open")) closeDialog(); go(data.open, r.mode); return; }
    if ("close" in data) { go(""); return; }
    if ("home" in data) { event.preventDefault(); query = ""; onlyWith = null; searchBox.value = ""; homeView = "timeline"; go(""); return; }
    if (data.mode) { go(r.id, data.mode); return; }
    if (data.homeView) { homeView = data.homeView; go(""); return; }
    if (data.media) { const m = current(); if (m) { mountHero(m, Number(data.media)); $("strip").innerHTML = stripHtml(m); } return; }
    if (data.zoom) { openZoom(data.zoom, false); return; }
    if ("unzoom" in data) { closeZoom(); return; }
    if ("tray" in data) {
      if (app.classList.contains("zoomed")) { trayOpen = !trayOpen; drawZoomBar(editor ? editor.selected() : null); }
      else openDialog("<h2>Put a sticker on this photo</h2>" + tray());
      return;
    }
    if (data.emoji && editor) {
      if (app.classList.contains("dialog-open")) { closeDialog(); say("Drag the sticker where you want it"); }
      editor.add(data.emoji);
      return;
    }
    if (data.stkSize && editor) { editor.resize(Number(data.stkSize)); return; }
    if ("stkRemove" in data && editor) { editor.remove(); return; }
    if (data.search) { search(data.search); return; }
    if (data.play) { togglePlay(data.play); return; }
    if (data.who) { who = data.who; applyWho(); return; }
    if (target.id === "add-voice") {
      const box = $("my-voice");
      const text = box.value.trim();
      if (!text) { box.focus(); return; }
      box.value = "";
      change("POST", "/api/memories/" + r.id + "/voices", { text: text }, "Added to memory");
    }
  });
  searchBox.addEventListener("input", () => search(searchBox.value));
  // "Several days": the calendar for each end offers only days on the right side of the other end, and
  // moving the first day past the last carries the last day along with it.
  function keepDaysInOrder(changed) {
    const from = $("wh-day");
    const to = $("wh-end");
    if (!from || !to) return;
    if (changed === from && from.value && to.value && to.value < from.value) to.value = from.value;
    if (from.value) to.min = from.value; else to.removeAttribute("min");
    if (to.value) from.max = to.value; else from.removeAttribute("max");
    const note = $("wh-note");
    if (note && (!to.value || !from.value || to.value >= from.value)) note.hidden = true;
  }
  dialog.addEventListener("change", (event) => {
    if (event.target.id === "wh-day" || event.target.id === "wh-end") keepDaysInOrder(event.target);
    if (event.target.id === "me-name") saveMyName();
    if (event.target.dataset.limit) {
      const chosen = readLimits();
      $("limits-summary").textContent = limitsSummary((kind) => chosen[kind]);
    }
  });
  dialog.addEventListener("input", (event) => {
    if (event.target.id === "wh-day" || event.target.id === "wh-end") { keepDaysInOrder(event.target); return; }
    if (event.target.id === "fr-find") { $("fr-list").innerHTML = friendRows(event.target.value); return; }
    if (event.target.id !== "pl-q") return;
    clearTimeout(placeTimer);
    placeTimer = setTimeout(runPlaceSearch, 350);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      if (app.classList.contains("dialog-open")) closeDialog();
      else if (app.classList.contains("zoomed")) closeZoom();
      else if (app.classList.contains("menu-open")) closeMenu();
      else if (app.classList.contains("face-open")) closeFaceMenu();
      else closeShowMenu();
      return;
    }
    if (event.key === "Enter" && event.target.tagName === "INPUT" && dialog.contains(event.target) && event.target.id !== "pl-q") {
      if (event.target.id === "me-name") { event.preventDefault(); event.target.blur(); return; }
      const main = dialog.querySelector(".bar .primary");
      if (main) { event.preventDefault(); main.click(); }
    }
  });
  window.addEventListener("hashchange", () => render());
  wideScreen.addEventListener("change", () => { if (!app.classList.contains("dialog-open")) render(true); });

  // Friends add things too: look for news when the window comes back, and every half minute,
  // but never while something is open or being typed.
  async function refresh() {
    if (!S || document.visibilityState !== "visible") return;
    if (["dialog-open", "zoomed", "menu-open", "face-open"].some((c) => app.classList.contains(c))) return;
    const active = document.activeElement;
    if (active && (active.tagName === "TEXTAREA" || active.tagName === "INPUT")) return;
    let fresh;
    try { fresh = await api("GET", "/api/state"); } catch (e) { return; }
    const plain = (state) => JSON.stringify(Object.assign({}, state, { made: null }));
    if (plain(fresh) === plain(S)) return;
    S = fresh;
    renderKeepingScroll();
  }
  document.addEventListener("visibilitychange", refresh);
  setInterval(refresh, 30000);

  async function start() {
    try { S = await api("GET", "/api/state"); } catch (e) {
      view.innerHTML = '<div class="welcome"><h1>Memolens could not open</h1><p>' + esc(e.message) + "</p></div>";
      return;
    }
    render();
    if (S.welcome) welcomeDialog();
  }
  start();
})();
