# Radio web app review

Reviewed 8 Dec 2026

## Executive summary

The app is further along than your brief says, and the code is careful: it already has Media Session with per-track lock-screen metadata, `audioSession` set to playback, auto-reconnect with back-off, a stall watchdog, AirPlay, a sleep timer, a remembered last station, a service worker, safe-area handling, VoiceOver labels and escaped rendering of third-party text. The remaining problems are concentrated in five places: one verified layout break, resilience of background audio, keyboard and VoiceOver behaviour of the player sheet, how live data fails, and the hourly GitHub Action that feeds it.

**Top 5 changes to make first**

1. **Fix the player in landscape (verified).** At iPhone landscape sizes the artwork collapses to 0 px and the transport row sits below the screen edge with no way to scroll. A tested CSS fix is in section 4 (L1).
2. **Harden background audio.** After about 60 s offline the stream gives up and never resumes when the network returns; lock-screen Play can turn into Pause while buffering; AirPods removal can make the radio start by itself later. Fixes in section 1 (A1, A3, A4).
3. **Make the player sheet a real dialog.** Closed, its buttons are off-screen but still reachable by Tab; the bar button's label hides what is playing from VoiceOver; Space is hijacked on focused buttons. Fixes in section 5 (C1, C2, C5).
4. **Stop one failed fetch wiping every show title.** `fetchShow` returns `null` for both "nothing on" and "request failed", so a cellular blip blanks the grid and flips the lock screen to "Live from London". Also poll only the current station while the screen is locked (section 6, D1, D2).
5. **Protect the schedule pipeline.** GitHub disables scheduled workflows after 60 days without repository activity (your last commit was 7 Dec 2026, so roughly early February 2027), and a failed scrape currently overwrites the last good schedule with an empty file (section 6, D6).

Each issue below is tagged with an ID, impact (High / Med / Low) and effort (S under an hour, M a few hours, L a day or more). The roadmap table at the end orders them.

## How I reviewed it, and what already works

I cloned `hliashmx/radio` (one commit, 466bbf2, "Design pass…") and read every file: `index.html` (58 KB, inline CSS and JS), `sw.js`, the manifest, both schedule scripts and the Pages workflow. I rendered the player in headless Chrome at iPhone and iPad sizes to measure layout. I did not test on a real iPhone, iPad or Mac, and I could not call the third-party station APIs from my sandbox, so anything that depends on those is marked **Assumption**.

Your brief lists a sleep timer and remembering the last station as ideas. Both exist already (the sleep timer cycles 15/30/60/90 min; the last station id is stored and used by the Play button), as do AirPlay, an "Up next" line, a show progress bar and a Spotify search link for tracks. The sections below therefore focus on gaps, not on re-proposing those.

What I checked and found sound, so you can skip worrying about it:

- Safe areas: `viewport-fit=cover`, `env(safe-area-inset-*)` on the wrapper, bar and sheet; `black-translucent` status bar with matching top padding.
- iOS gesture clashes on tiles: `user-select: none`, `-webkit-touch-callout: none` (inherited by the logo images) and a suppressed `contextmenu` on the grid.
- Lock-screen artwork uses opaque JPEGs (`logos/art/*.jpg`), which avoids iOS painting transparent corners white.
- Colour contrast of the palette: `--dim2` on the background is 5.8:1 and `--dim` is 7.5:1 (computed), both above 4.5:1.
- Third-party text is HTML-escaped before it reaches `innerHTML`, and `decode()` uses a `<textarea>`, so scraped titles cannot inject markup.
- Apple touch icon is 180 px and opaque (no alpha), as iOS requires.

## 1. Audio playback on Apple devices

The setup is right on paper: `navigator.audioSession.type = "playback"` (Safari 16.4+), a user-gesture `play()`, Media Session handlers for play, pause, next, previous and stop, opaque artwork, native HLS on Apple browsers and hls.js elsewhere, and a reconnect loop with back-off (1, 2, 4, 8, 15, 30 s). I could not test lock-screen behaviour on a device, so each item below says whether it is read from the code or needs a device test.

**A1. Reconnect gives up after about 60 s and never resumes when the network returns** (iPhone on cellular; High / S)

`reconnect()` ends in `fail(false)`, which sets `wantPlay = false`. The `online` listener only acts when `wantPlay` is true, so a tunnel, lift or flight longer than a minute leaves the radio silent for good, with the phone in your pocket. Fix: remember that the stop was a network give-up, not an off-air station.

```js
let resumeWhenOnline = false;

function fail(missing) {
  const s = byId[state.current]; if (!s) return;
  clearRetry(); wantPlay = false; state.reconnecting = false;
  resumeWhenOnline = !missing;            // network give-up: try again when we're back
  stopAll();
  if (missing) state.offline[s.id] = true;
  state.status = "error"; render(); updateSession();
}
// clear it when the listener acts: pauseNow(), and play() when it is not a retry
window.addEventListener("online", () => {
  if ((wantPlay && state.status !== "playing") || resumeWhenOnline) {
    resumeWhenOnline = false; retries = 0;
    play(state.current, { watch: state.watching, retry: true });
  }
});
```

Assumption: whether iOS lets `play()` start from a suspended page without a gesture. If it refuses, `NotAllowedError` is already handled and the app shows Paused, so the worst case is the current behaviour.

**A2. Switching station tears the media element down first** (iPhone lock screen next/previous; Med / S; needs device test)

`play()` calls `stopAll()`, which pauses, removes `src` and calls `load()` before the new source is attached. On iOS that empties the audio session for a moment, and when the change comes from a lock-screen button the page may be suspended in that gap. Reusing the element avoids the gap, because assigning a new `src` aborts the old load:

```js
function stopAll(keepAudio = false) {
  for (const m of [audio, video]) {
    if (keepAudio && m === audio) continue;   // new src replaces the old stream in place
    m.pause(); m.removeAttribute("src"); m.load();
  }
  if (hls) { hls.destroy(); hls = null; }
}
// in play(): after state.watching is set
stopAll(!state.watching && !s.hls);
```

**A3. Lock-screen Play and Pause are both mapped to `togglePlay`, and `stop` leaves a stale state** (iPhone, AirPods; Med / S)

If the stream is buffering or reconnecting (`status === "loading"`) and you press Play on the lock screen or AirPods, `togglePlay()` treats "loading" as playing and pauses. The `stop` handler also calls `stopAll()` but never `updateSession()`, so `playbackState` stays "playing". Give each action its own meaning:

```js
h("play",  () => { if (state.status !== "playing" && state.status !== "loading") togglePlay(); });
h("pause", () => { if (state.status === "playing" || state.status === "loading") pauseNow(); });
h("stop",  () => { pauseNow(); stopAll(); });   // pauseNow() already calls render() and updateSession()
```

**A4. The radio can start by itself when you come back to the app** (iPhone; Med / S)

The `pause` handler sets `resumeOnReturn = document.hidden`. If AirPods come out or Bluetooth disconnects while the phone is locked, iOS pauses the element; hours later you open the app and `visibilitychange` calls `play()`, out loud on the speaker. Either drop auto-resume and rely on the visible Play button, or limit it to a short window:

```js
let pausedAt = 0;   // set pausedAt = Date.now() inside the 'pause' handler
// in visibilitychange:
if (resumeOnReturn && !wantPlay && state.current && Date.now() - pausedAt < 60000) play(state.current);
```

**A5. The stall watchdog depends on events and waits 15 s** (Wi-Fi to cellular switch; Med / S)

`armStall()` is only armed by `play`, `waiting` and `stalled`. If a network switch leaves the element frozen without any event, nothing notices; if one does fire, you wait 15 s of silence. Add a heartbeat that checks real progress, and shorten the wait after `waiting` to about 8 s:

```js
let lastT = -1, frozen = 0;
setInterval(() => {
  if (!wantPlay || state.status !== "playing") { frozen = 0; return; }
  const t = media().currentTime;
  frozen = t === lastT ? frozen + 1 : 0; lastT = t;
  if (frozen >= 2) { frozen = 0; streamError(false); }   // about 10 s with no progress
}, 5000);
```

**A6. Lock-screen metadata is rebuilt on every `updateSession()`** (iPhone lock screen, Mac Control Centre; Low-Med / S)

`updateSession()` runs after almost every render and every poll, and creates a new `MediaMetadata` each time even when nothing changed, which can make the system re-fetch artwork and flicker. Compare before assigning:

```js
let lastMeta = "";
// inside updateSession(), build `meta` = { title, artist, album, artwork }, then:
const key = JSON.stringify(meta);
if (key !== lastMeta) { lastMeta = key; navigator.mediaSession.metadata = new MediaMetadata(meta); }
navigator.mediaSession.playbackState = state.status === "playing" ? "playing" : "paused";
```

**A7. AirPlay button state** (Low / S)

The picker works, and iOS and macOS also expose AirPlay through the Now Playing controls. Two small gaps: availability is read from whichever element is `media()` at event time, so after switching The Lot between audio and video the button can be stale; and the button does not show when you are already routed to another device.

```js
for (const el of [audio, video]) el.addEventListener("webkitcurrentplaybacktargetiswirelesschanged", () => {
  if (el === media()) airplayBtn.setAttribute("aria-pressed", String(!!el.webkitCurrentPlaybackTargetIsWireless));
});
```

**A8. Device test plan** (no code; do this after A1–A5)

- Start a station, lock the phone for 10 minutes on cellular and confirm it keeps playing and the lock screen shows the show title.
- Toggle airplane mode for 20 s, then for 90 s (this checks A1), then switch Wi-Fi to cellular (A5).
- Take AirPods out while locked, then unlock and open the app (A4).
- Take a phone call or trigger Siri, then resume from the lock screen.
- Open The Lot with video, lock the phone, and check that it carries on as audio. The code swaps video to audio in `visibilitychange`; on iOS the video may already be paused by the system when that fires, and starting audio from a hidden page without a gesture may be refused (Assumption).
- Silent switch on, with and without the app added to the Home Screen.

## 2. PWA and Home Screen

In place: manifest with `display: standalone` and matching `#101012` colours, `apple-touch-icon` (180 px, opaque), `apple-mobile-web-app-capable`, `black-translucent` status bar with safe-area padding, and a service worker that caches the shell. The icon (orange field, black broadcast glyph) fills the canvas edge to edge, which is what iOS wants.

**P1. Service worker waits up to 4 s on a bad connection** (iPhone Home Screen cold start; Med / S)

Navigation is network-first with a 4 s race against the cache. On weak cellular the app can sit on a blank screen for those 4 s even though a cached copy exists. The page is one 58 KB file, so serve the cached copy at once and refresh it in the background (stale-while-revalidate). A new version then appears on the next launch. Use `cache: "no-cache"` so the refresh revalidates instead of obeying GitHub Pages' default 10-minute HTTP cache (Assumption: Pages' default `max-age=600`).

```js
if (req.mode === "navigate") {
  e.respondWith((async () => {
    const cache = await caches.open(VERSION);
    const cached = await cache.match("./");
    const refresh = fetch(req, { cache: "no-cache" })
      .then(r => { if (r.ok) cache.put("./", r.clone()); return r; });
    if (cached) { e.waitUntil(refresh.catch(() => {})); return cached; }
    return refresh.catch(() => Response.error());
  })());
  return;
}
```

**P2. Logos are not precached, so a first offline launch shows placeholder tiles** (all devices; Low-Med / S)

Logos are cached on first use only. The text-on-tint placeholder you built looks good, but precaching the 12 grid logos costs 374 KB in total. Keep the `?v=2` query identical to `logoUrl()` and bump `VERSION`.

```js
const VERSION = "radio-v2";
const LOGOS = ["nts","kiosk","dublab","lyl","lot","wwfm","subtle","cashmere","doyou","echobox","rrfm","operator"]
  .map(n => `logos/${n}.png?v=2`);
const SHELL = ["./", "manifest.webmanifest", "icons/icon-32.png", "icons/icon-180.png", "icons/icon-192.png", ...LOGOS];
```

**P3. No offline indicator** (all devices; Low-Med / S)

Offline, the grid has no titles and Play leads to about 60 s of "Reconnecting". Say so and fail fast:

```js
const setOnline = () => document.documentElement.classList.toggle("is-offline", !navigator.onLine);
addEventListener("online", setOnline); addEventListener("offline", setOnline); setOnline();
// in play(): if (!navigator.onLine) { toast("You're offline"); state.status = "error"; render(); return; }
```

**P4. No launch screen** (iPhone and iPad Home Screen; Low-Med / M; Assumption)

There is no `apple-touch-startup-image`. Historically iOS shows a blank screen until the first paint when none is supplied. Cold-launch the app on your iPhone 17 Pro (swipe it away, reopen) and see whether you get a white flash; your `html` background is already dark, so it may be a non-issue. If it flashes, add images per device size (the 17 Pro is 402 × 874 pt at 3×, so 1206 × 2622 px):

```html
<link rel="apple-touch-startup-image" href="icons/splash-1206x2622.png"
  media="(device-width: 402px) and (device-height: 874px) and (-webkit-device-pixel-ratio: 3) and (orientation: portrait)">
```

A generator such as `pwa-asset-generator` can produce the full set from `icon-512.png` on `#101012` (check its README for flags).

**P5. Manifest tidy-up** (Low / S)

`purpose: "any maskable"` on one icon is discouraged: a maskable icon needs extra padding, so one file cannot serve both. iOS ignores manifest icons for the Home Screen and uses `apple-touch-icon`, so this mostly affects Android and desktop Chrome installs. Add `id`, `lang` and `categories` while you are there.

```json
{
  "id": "/radio/", "name": "Radio", "short_name": "Radio", "lang": "en",
  "categories": ["music", "entertainment"],
  "start_url": "./", "scope": "./", "display": "standalone", "orientation": "any",
  "background_color": "#101012", "theme_color": "#101012",
  "icons": [
    { "src": "icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any" },
    { "src": "icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any" },
    { "src": "icons/icon-512-maskable.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable" }
  ]
}
```

**P6. Small viewport and font details** (Low / S)

`body { min-height: 100vh }` should be `100dvh` so any future full-height layout does not hide under Safari's toolbar. `theme-color` is a single dark value, which is right for a dark-only app; if you add a light theme, add a second tag with `media="(prefers-color-scheme: light)"`.

## 3. Interaction design

The touch side of long-press is handled well: no text selection, no image callout, no context menu. The weak spots are mouse and trackpad, feedback while holding, and how people find the gesture.

**I1. Press-and-hold fires on slow mouse clicks, and right-click is blocked** (Mac, iPad with trackpad; Med / S)

The 550 ms timer runs for every pointer type. A slow click, a trackpad press-and-hold or a Force Click on a Mac tile silently toggles a favourite and swallows the click. Meanwhile `contextmenu` is suppressed, so the natural desktop gesture does nothing. Limit hold to touch and pen, and add right-click and a keyboard shortcut for fine pointers:

```js
let holdTimer = null, held = false, sx = 0, sy = 0, pressing = null;
function cancelHold() { clearTimeout(holdTimer); pressing?.classList.remove("pressing"); pressing = null; }

grid.addEventListener("pointerdown", e => {
  if (e.pointerType === "mouse") return;            // desktop uses right-click or F
  const t = e.target.closest(".tile"); if (!t) return;
  held = false; cancelHold(); sx = e.clientX; sy = e.clientY;
  pressing = t; t.classList.add("pressing");
  holdTimer = setTimeout(() => { held = true; cancelHold(); toggleFav(t.dataset.id); }, 550);
});
grid.addEventListener("pointermove", e => { if (pressing && Math.hypot(e.clientX - sx, e.clientY - sy) > 10) cancelHold(); });
for (const ev of ["pointerup", "pointercancel", "pointerleave"]) grid.addEventListener(ev, cancelHold);

grid.addEventListener("contextmenu", e => {
  e.preventDefault();
  if (!matchMedia("(pointer: fine)").matches) return;   // touch long-press is handled above
  const t = e.target.closest(".tile"); if (t) toggleFav(t.dataset.id);
});
grid.addEventListener("keydown", e => {
  if (e.key.toLowerCase() === "f" && !e.metaKey && !e.ctrlKey && !e.altKey) {
    const t = e.target.closest(".tile"); if (t) { e.preventDefault(); toggleFav(t.dataset.id); }
  }
});
```

The `pointermove` check also fixes finger slop: a finger that drifts more than 10 px no longer favourites. The guard in the `contextmenu` handler is there because I could not confirm whether iOS Safari ever fires that event on a touch long-press (Assumption); the guard prevents a double toggle either way.

**I2. No feedback while holding, and a hover state is missing** (iPhone, iPad, Mac; Low-Med / S)

Nothing tells you the hold is registering until the toast appears. `navigator.vibrate` does not exist in Safari on iOS, so the haptic line in your code is a silent no-op and the toast is the only confirmation. Add a visible press animation, stop the image drag ghost on Mac, and give pointer devices a hover state:

```css
.tile img { -webkit-user-drag: none; pointer-events: none; }
.tile.pressing .face { transform: scale(.92); transition: transform .55s cubic-bezier(.2,.8,.2,1); }
@media (hover: hover) { .tile:hover .face { transform: scale(1.03); } }
```

**I3. Discoverability of favourites** (all devices; Med / S)

The hint line disappears the moment the first favourite exists and is only worded for touch. The heart button in the player sheet is a good alternative path (it has `aria-pressed`), but you have to know to open the sheet. Options, cheapest first: word the hint per device, keep favourites visually grouped (a small "Favorites" label above them), and on pointer devices show a heart button on tile hover and focus.

```js
const fine = matchMedia("(pointer: fine)").matches;
hint.textContent = fine
  ? "Click to play. Right-click, or press F, to favorite a station."
  : "Tap to play. Press and hold a station to make it a favorite.";
```

**I4. Loading and error feedback** (all devices; Low / S)

The spinner on the tile and play button, "Reconnecting", "Can't connect" with a retry icon, and "Off air right now" are all clear. One gap: a slow first connection looks the same as a fast one. After 8 s, say "Still connecting" in the eyebrow line (set `state.slow` in a timer started by `play()`, clear it in the `playing` handler, and add it to the `lead` lookup in `render()`).

**I5. Tap targets** (iPhone; Low / S)

Tiles, the play button (52 px), transport buttons (44–76 px) and the sheet buttons (44 px) meet Apple's 44 pt guideline. The exceptions are the show-link chips (32 px) and the "Open in Spotify" pill in the track card (40 px). Set `min-height: 44px` on `.show-links a` and `.np .pill`.

**I6. Swipe-down-to-close ignores scroll position** (iPhone; Low / S)

The `touchend` handler closes the sheet on any 90 px downward drag from anywhere. Once the landscape layout in section 4 makes the sheet scrollable, a scroll gesture would close it. Add the scroll check:

```js
sheet.addEventListener("touchend", e => {
  if (y0 !== null && sheet.scrollTop === 0 && e.changedTouches[0].clientY - y0 > 90) closeSheet();
  y0 = null;
});
```

## 4. Layout across devices

**L1. The player sheet breaks in landscape** (iPhone landscape; High / S; verified in headless Chrome, not Safari)

I opened the sheet with a station that has a show, a next show and a track card, at the CSS sizes of an iPhone in landscape. At 874 × 402 the artwork collapses to 0 px high, the sheet's content is 440 px tall in a 402 px viewport, and the play, previous, next and sleep buttons end below the screen edge. The sheet is `position: fixed` with no overflow, so you cannot scroll to them. At 667 × 375 the result is the same. Portrait at 402 × 874 and a 375 × 1000 Split View column are fine. On a real iPhone the home-indicator inset (my estimate is about 21 px at the bottom in landscape) makes it slightly worse, because my emulation had zero safe-area insets.

This two-column layout puts the artwork on the left and the info and controls on the right. I applied it in the same harness: the sheet then fits exactly (402 of 402 px, play button visible, artwork 315 px) at 874 × 402, and 667 × 375 fits as well, with portrait unchanged.

```css
@media (orientation: landscape) and (max-height: 520px) {
  .sheet { display: grid; grid-template-columns: minmax(0, 38%) minmax(0, 1fr);
    grid-template-rows: auto minmax(0, 1fr) auto; column-gap: 28px; overflow-y: auto;
    padding-top: calc(var(--safe-t) + 8px); }
  .sheet-top { grid-column: 1 / -1; }
  .stage { grid-column: 1; grid-row: 2 / 4; margin: 0 0 8px; }
  .sheet-info { grid-column: 2; grid-row: 2; margin: 0; max-width: none; align-self: end; }
  .sheet-ctl { grid-column: 2; grid-row: 3; margin-top: 10px; gap: 14px; }
  .sheet-ctl .round { width: 48px; height: 48px; }
  .sheet-ctl .round.play { width: 60px; height: 60px; }
  .sheet-info .title { font-size: 22px; -webkit-line-clamp: 2; }
  .np { margin-top: 8px; }
  .np-card { padding: 8px 10px; }
}
```

The `overflow-y: auto` is the safety net for very short windows (a small Mac window, iPad Split View in landscape). Pair it with the scroll check in I6. The Lot's video view uses the same stage, so check it in landscape too.

**L2. iPad Split View, Stage Manager and Mac windows** (Low; no change needed)

Breakpoints are on viewport width (3 columns under 600 px, 5 from 600, 7 from 980), which is the right basis because Split View and Stage Manager windows report their own width. I measured a 375 px wide, 1000 px tall window and the sheet fits. The artwork uses container units (`cqw`, `cqh`), which need Safari 16 or later. One cosmetic point: 13 stations leave one orphan tile in the last row on phones (4 rows of 3 plus 1), and 3 tiles on the iPad-width layout; adding a 14th tile or a "Favorites" header would balance that if it bothers you. Macs have no hover state on tiles (I2 adds one).

**L3. Dark and light mode** (Low / M; design choice)

The app is dark-only (`color-scheme: dark`, fixed `theme-color`). That is consistent and cheap, and fine on all three devices. If you ever want a light theme, the tinted logo tiles carry over unchanged; you would redefine the CSS variables under `@media (prefers-color-scheme: light)` and add a second `theme-color` tag with a matching `media` attribute.

**L4. Dynamic Type and text scaling** (iPhone, iPad; Low-Med / M)

All type is in fixed `px`, so iOS Dynamic Type does not reach it. Inside a Home Screen app, Safari's per-site text size menu is also not available (Assumption on how that menu behaves in standalone mode). The WebKit technique is to base the root size on the system body style and size text in `rem`:

```css
@supports (font: -apple-system-body) {
  html { font: -apple-system-body; font-family: var(--font); }   /* 1rem = the user's body size (17px by default) */
}
.name { font-size: .82rem; }       /* was 14px */
.show { font-size: .71rem; }       /* was 12px */
.title { font-size: .94rem; }      /* was 16px */
```

Tile names and show lines already truncate (ellipsis and a 2-line clamp), so larger text will degrade gracefully; test at the largest accessibility size. Convert the rest of the px sizes gradually.

**L5. Older Safari fallback for the bar background** (Low / S)

`color-mix()` needs Safari 16.2. Before that, the whole `background` declaration on `.bar` is invalid and the bar becomes transparent over the grid. Your devices are newer, but one extra line costs nothing:

```css
.bar { background: rgba(26, 26, 30, .92); background: color-mix(in srgb, var(--surface) 92%, transparent); }
```

## 5. Accessibility

Already good: buttons carry `aria-label`s, the favourite and video toggles use `aria-pressed`, the toast and the track card are `role="status"`, focus rings use `:focus-visible`, `prefers-reduced-motion` is respected for the animations, zoom is not disabled, and `lang` is set. The gaps are about the player sheet, what screen readers hear, and keyboard focus.

**C1. The player sheet is not a real dialog** (Mac keyboard, iPad keyboard, VoiceOver; High / S)

When closed, the sheet is only moved off-screen with a transform and marked `aria-hidden="true"`, yet its buttons stay in the Tab order, so keyboard focus can land on invisible controls. When open, the page behind stays reachable and focus is neither moved into the sheet nor restored afterwards. `inert` (Safari 15.5+) fixes all of it:

```html
<section class="sheet" id="sheet" role="dialog" aria-modal="true" aria-label="Player" inert>
```

```js
const behind = [document.querySelector(".wrap"), document.getElementById("bar")];
let opener = null;
function openSheet() {
  opener = document.activeElement;
  sheet.inert = false; behind.forEach(el => el.inert = true);
  sheet.classList.add("open");
  document.getElementById("sheetClose").focus({ preventScroll: true });
}
function closeSheet() {
  sheet.classList.remove("open"); sheet.inert = true; behind.forEach(el => el.inert = false);
  opener?.focus?.({ preventScroll: true });
  if (state.watching && state.current) play(state.current);   // existing: video off when the player closes
}
```

Remove the `aria-hidden` toggling in both functions; `inert` replaces it.

**C2. The bottom bar hides what is playing from VoiceOver** (iPhone, iPad, Mac; Med / S)

`#barOpen` has a fixed `aria-label="Open player"`, which overrides its visible text, so VoiceOver never reads "Now playing · NTS 1 · London" or the show title. Set the label from the same strings you render:

```js
document.getElementById("barOpen").setAttribute("aria-label",
  s ? `${meta}. ${title}. Open player` : "Not playing. Play the last station");
```

**C3. Station tiles omit the show and the playing state** (VoiceOver; Med / S)

Each tile's `aria-label` is just the name plus ", favorite" or ", offline", which replaces the visible text, so the show title on the tile is never announced and nothing says which station is playing.

```js
const label = [s.name, !off && show?.title, cur && state.status === "playing" && "playing",
               state.favs.has(s.id) && "favorite", off && "offline"].filter(Boolean).join(", ");
// on the button: aria-label="${escapeHTML(label)}" ${cur ? 'aria-current="true"' : ""}
```

**C4. State changes are not announced** (VoiceOver; Med / S)

Only the toast and the track card are live regions. Connecting, playing, reconnecting, can't connect and off air change silently. Add one visually hidden polite region and call it from `render()`:

```html
<div id="sr" class="sr" role="status" aria-live="polite"></div>
```

```css
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
```

```js
let lastSay = "";
function say(msg) {
  if (!msg || msg === lastSay) return; lastSay = msg;
  const el = document.getElementById("sr"); el.textContent = ""; setTimeout(() => el.textContent = msg, 50);
}
// in render():
say(!s ? "" : state.reconnecting ? "Reconnecting"
  : state.status === "playing" ? `Playing ${s.name}${show?.title ? ", " + show.title : ""}`
  : state.status === "error" ? (offAir ? `${s.name} is off air` : `Can't connect to ${s.name}`)
  : state.status === "paused" ? "Paused" : "");
```

**C5. Space is hijacked on focused buttons and links** (Mac with Full Keyboard Access or VoiceOver, iPad keyboard; Med / S)

The global `keydown` handler calls `preventDefault()` and `togglePlay()` for Space whenever the target is not an input. On a focused station tile, Space therefore toggles the current station instead of activating the tile you are on. Skip interactive targets:

```js
document.addEventListener("keydown", e => {
  const interactive = e.target.closest("input, textarea, select, button, a");
  if (e.key === " " && !interactive) { e.preventDefault(); togglePlay(); }
  else if (e.key === "ArrowRight" && e.shiftKey) step(1);
  else if (e.key === "ArrowLeft" && e.shiftKey) step(-1);
  else if (e.key === "Escape") closeSheet();
});
```

**C6. Focus is destroyed whenever a tile's content changes** (VoiceOver, keyboard; Med / S quick fix, M proper fix)

`renderGrid()` swaps changed tiles with `outerHTML`. That removes the focused element, so keyboard and VoiceOver focus is lost every time the show title or playback state of the focused tile changes (and a press in progress on that tile is dropped). Quick fix: put focus back after the swap.

```js
const focusedId = document.activeElement?.closest?.(".tile")?.dataset.id;
// ...existing loop that sets outerHTML...
if (focusedId) grid.querySelector(`[data-id="${focusedId}"]`)?.focus({ preventScroll: true });
```

The proper fix is to patch the existing node (`classList`, `aria-label`, the `.show` text, the badge span) instead of replacing it. The same applies after favouriting, which re-sorts the grid.

**C7. Contrast of dim text on the player sheet for light logos** (iPhone, iPad, Mac; Low-Med / S; estimate)

The sheet gradient starts from the artwork's average colour scaled to 42% brightness. For stations with white logos (dublab, LYL Radio, The Lot, Worldwide FM) that average is a neutral grey. Using the gradient stops in your CSS, I computed the `--dim2` text ("Up next", progress times) at about 4.0:1 near the middle of the sheet, rising to 5.2:1 lower down; WCAG AA needs 4.5:1 for small text. These are estimates from the formula, not measured pixels. Fix: lower the scale factor in `moodFrom()` from 0.42 to about 0.30, or use `--dim` instead of `--dim2` inside the sheet.

**C8. Small items** (Low / S)

- Put the hint paragraph inside `<main>`.
- Extend reduced motion to the remaining transitions: `@media (prefers-reduced-motion: reduce) { .face, .prog b, .toast { transition: none; } }`.
- Set `aria-hidden="true"` on the clock, or leave it; VoiceOver reads it harmlessly as a bare time.
- The progress bar hides its start and end times from screen readers (`aria-hidden`); the same information is lost silently, which is acceptable because "Up next" carries the time of the next show.

## 6. Live data

How it works today: NTS 1 and 2 share one request; the four Airtime stations (Kiosk, dublab, Cashmere, Do!! You!!!) each get one; Worldwide FM and Subtle each call Radiocult's live endpoint; The Lot and the Radiocult schedule come from JSON files that your GitHub Action regenerates hourly. Everything refreshes every 2 minutes while the page is visible or playing, plus a one-shot timer just after the soonest show change. The current station's track is polled on its own schedule (15 s for Radiocult, 30 s for Airtime, aligned to the song end, with back-off on errors). Requests time out after 8 s and polling stops when the page is hidden and idle. That design is sound; the issues are how it fails and how much it polls while the phone is locked.

**D1. One failed request erases the last known show title** (iPhone on cellular, lock screen; High / S)

`fetchShow()` catches errors and returns `null`, the same value it returns for "nothing on air". `refreshShows()` then does `delete state.shows[s.id]`. A single dropped request blanks that tile and flips the lock screen to "Live from London" until the next successful refresh. Return `undefined` on errors and keep the old data until the show's own end time has passed:

```js
// fetchShow(): in the catch block
} catch (e) { console.warn("show", s.id, e); return undefined; }   // undefined = request failed, null = nothing on air

// refreshShows(): inside the per-station callback
const show = await fetchShow(s);
if (show === undefined) {                        // failed: keep what we had until it expires
  const old = state.shows[s.id];
  if (old?.end && old.end < Date.now()) delete state.shows[s.id];
  return;
}
if (show) { /* existing code */ } else delete state.shows[s.id];
```

**D2. While the phone is locked, all 13 stations are polled every 2 minutes** (iPhone battery; Med / S)

Each refresh is about 10 requests (counted from the code), which is about 300 an hour that wake the radio, even though the lock screen only needs the current station. Listening with the screen locked is the main use, so narrow the refresh when the page is hidden, including the boundary timer:

```js
let lastRefresh = 0;
async function refreshShows() {
  if (Date.now() - lastRefresh < 15000) return;   // see D3
  lastRefresh = Date.now(); ntsOnce = null; rcSchedOnce = null;
  const only = document.hidden && state.current;  // locked: refresh just the current station
  await Promise.all(STATIONS.filter(s => !only || s.id === state.current).map(async s => { /* unchanged */ }));
  render(); updateSession();
  const now = Date.now();
  const pool = only ? [state.shows[state.current]] : Object.values(state.shows);
  const ends = pool.filter(Boolean).flatMap(x => [x.end, x.next?.start]).filter(t => t > now);
  clearTimeout(showTimer);
  if (ends.length) showTimer = setTimeout(refreshShows, Math.min(...ends) - now + 20000);
}
```

**D3. Redundant requests and overlapping timers** (Low / S)

`radiocult-schedule.json` is fetched once per Radiocult station, so twice per refresh. Share one promise, as you already do for NTS (`ntsOnce`):

```js
let rcSchedOnce = null;   // reset at the start of refreshShows()
const sched = await (rcSchedOnce ||= getJSON("radiocult-schedule.json").catch(() => null));
```

The 2-minute `setInterval` and the show-boundary timer are independent, so refreshes can bunch up a few seconds apart; the 15 s guard in D2 absorbs that.

**D4. Station endpoints are undocumented** (all devices; Med / M; Assumption)

NTS `api/v2/live`, Airtime `live-info-v2` and Radiocult `api/station/…/schedule/live` are the endpoints the stations' own sites use. They work from your page today, since the app relies on them, but I could not call them from my sandbox to check CORS headers or response shapes. Your parsing is already defensive (optional chaining, validation of dates and durations). Two additions would make drift visible instead of silent: a `?debug` view that lists, per station, the last successful fetch time and last error, and a small unit test file for the pure parsers (`tidy`, `airtimeTrack`, `radiocultTrack`, `nextLine`) with one saved sample response each.

**D5. The Lot stream URL looks like a test host** (all devices; Low-Med / S; Assumption)

The stream is `https://live-test.thelotradio.com/live/…`. If that is the same URL their own site plays, fine; if not, it can disappear without notice. I could not check from my sandbox. A cheap safeguard is a `fallback` link in the station entry that the sheet shows when playback fails ("Open thelotradio.com").

**D6. The hourly workflow can stop silently, and it overwrites good data with empty data** (all devices; High / S)

Two separate problems in `.github/workflows/pages.yml`:

1. GitHub documents that in a public repository, scheduled workflows are disabled automatically after 60 days without repository activity. Your last commit is 7 Dec 2026, so the hourly run would stop around early February 2027 unless you push something. The Lot, Worldwide FM and Subtle schedules (and the Lot's show titles) then expire within 36 hours, because the files only cover that window. The app degrades to blank titles, not wrong ones, since it filters by time. Mitigation: push a small commit every month or two, add a calendar reminder, or use a keep-alive action; GitHub also emails a warning before it disables a workflow, per community reports I found.
2. If the Lot scraper finds no shows (its page layout changes), the step falls through to `echo '{"shows":[]}' > lot-schedule.json`, replacing the last good schedule with an empty one. The Radiocult script drops any station that fails and rewrites the file without it. Seed both files from the live site first, and let the scripts keep the previous data on failure:

```yaml
      - name: Start from the schedules that are live now
        run: |
          curl -fsS https://hliashmx.github.io/radio/lot-schedule.json -o lot-schedule.json || echo '{"shows":[]}' > lot-schedule.json
          curl -fsS https://hliashmx.github.io/radio/radiocult-schedule.json -o radiocult-schedule.json || echo '{"stations":{}}' > radiocult-schedule.json
      - name: Collect The Lot Radio's schedule
        # lot_schedule.py exits before writing when it finds nothing, so the seeded file stays
        run: python3 scripts/lot_schedule.py lot-schedule.json || echo "::warning::Lot schedule scrape failed, keeping the previous file"
      - name: Collect the Radiocult schedules (Worldwide FM, Subtle)
        run: python3 scripts/radiocult_schedule.py radiocult-schedule.json || echo "::warning::Radiocult fetch failed, keeping the previous file"
```

```python
# radiocult_schedule.py, before writing the file
prev = {}
try: prev = json.load(open(out)).get("stations", {})
except Exception: pass
for key in STATIONS:
    result.setdefault(key, prev.get(key, []))      # keep the last good data for a station that failed
if not any(result.values()):
    sys.exit("no schedule from any station")
```

The `::warning::` lines show up in the run summary, so a broken scraper is visible without opening logs.

**D7. Off-air detection covers three stations** (Low / M)

Only Echobox, Radio Radio and Operator are probed (a `Range: bytes=0-1` request every 5 minutes while visible). For the other stations an off-air stream is discovered only when playback fails, after up to 60 s of reconnect attempts, and the tile never shows "Offline". That is a reasonable limit for hosts that do not allow the check. If you want more coverage, the Radiocult schedule data you already collect could mark Worldwide FM and Subtle as off air outside scheduled shows (Assumption: their live feed may keep a stream up between shows).

**D8. Time formatting** (Low / S)

`toLocaleTimeString(..., { hour12: false })` can print "24:05" just after midnight in some engines; `hourCycle: "h23"` avoids that. The clock also updates every 10 s, so it can lag a minute change by up to 10 s; schedule it on the minute boundary.

```js
const hhmm = t => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
function clockTick() { document.getElementById("clock").textContent = hhmm(Date.now()); setTimeout(clockTick, 60000 - Date.now() % 60000 + 50); }
clockTick();   // keep the 10 s tick for renderProgress() and renderSleep() only
```

## 7. Performance and code quality

Load is light: one 58 KB HTML file with inline CSS and JS, no framework, no blocking resources, font loading deferred, and a diffing renderer so logos do not reload on every update. The 12 grid logos total 374 KB. The weight is in the images the player loads, not in the code.

**F1. Large artwork is downloaded for every station you tap, even if you never open the player** (iPhone on cellular; Med / S)

`render()` calls `setImg(bigArt, big)` on every update, where `big` is `logos/big/<station>.png` (up to 266 KB each, 1.7 MB for all 12) or a show image. Skipping through a few stations downloads megabytes nobody sees. You already ship opaque 1024 px JPEGs in `logos/art/` (15–86 KB each, 0.6 MB total) for the lock screen, and the sheet already rounds corners in CSS, so use those and load only when the sheet is open. Check the result visually, because the PNGs have baked-in transparent corners.

```js
const big = s ? (show?.image || artUrl(s)) : art;          // was bigLogoUrl(s)
if (sheet.classList.contains("open")) setImg(bigArt, big);
// and call render() at the end of openSheet() so the image loads on open
```

Then `logos/big/` can be deleted, which also shrinks every deploy by 1.7 MB.

**F2. `moodFrom()` downloads the artwork a second time and can keep a stale colour** (Low / S)

It loads the same image again with `crossOrigin="anonymous"` (a separate cache entry, so a second download). If a show image's host sends no CORS headers (likely for some NTS and Airtime images, Assumption), the image fails to load, `onerror` is not handled, and the previous station's colour stays. Handle the error and fall back to the station's own tint:

```js
img.onerror = () => {
  const t = TINTS[byId[state.current]?.logo];
  document.getElementById("sheet").style.setProperty("--mood", t || "#26201c");
};
```

**F3. Inter from Google Fonts adds two origins and a layout shift for no gain on your devices** (iPhone, iPad, Mac; Low-Med / S)

All three of your devices render SF Pro through `-apple-system`, which is already first in the fallback list after Inter. Removing lines 16–19 of `index.html` (the two `preconnect`s and the stylesheet) removes two network origins, the text reflow when Inter swaps in, and a third-party request that sends the visitor's IP to Google. Set `--font: -apple-system, BlinkMacSystemFont, "SF Pro Text", system-ui, sans-serif;`. If you want Inter for brand reasons, self-host a woff2 file and precache it.

**F4. hls.js is loaded from a CDN with no integrity check and is not cached** (Chrome and Firefox desktop only; Low-Med / S)

Safari plays HLS natively, so this only affects other browsers. The tag is `async`, so tapping The Lot immediately can run before `Hls` exists; the code then falls through to `el.src = url`, which fails and enters the reconnect loop. Add Subresource Integrity (the hash below is the SHA-384 of `dist/hls.min.js` from the npm package at 1.5.17, which jsDelivr normally serves as is; if the console reports an integrity error, regenerate it), or better, self-host the file and add it to the service worker shell.

```html
<script src="https://cdn.jsdelivr.net/npm/hls.js@1.5.17/dist/hls.min.js"
        integrity="sha384-9v3HcdYrO3D+OPDTjZ40RXocgE4GtXVCd3/mCS62JsM93JXgI1afJVuwjFvsu6ni"
        crossorigin="anonymous" async></script>
```

**F5. Structure and maintainability** (Med / M; later)

About 660 lines of JavaScript sit in one inline script with a shared global scope. The fragile part is the playback state machine: five pieces of loose state (`wantPlay`, `resumeOnReturn`, `videoOnReturn`, `retries`, `state.reconnecting`) and four timers (`retryTimer`, `stallTimer`, `steadyTimer`, `trackTimer`) are mutated from many places, so changes like A1 and A4 touch several functions. A no-build way to improve this is to split the script into ES modules (`<script type="module">` is supported in Safari 11+): `stations.js` (the data), `info.js` (`fetchShow`, `refreshTrack` and the parsers), `player.js` (play, reconnect, stall, Media Session) and `ui.js` (render and input). Separate files can be cached and precached by the service worker, and the parsers become testable. Do this after the fixes above, not before.

**F6. Other bugs I found while reading** (Low / S each)

- `closeSheet()` while watching The Lot's video calls `play(state.current)`, which tears down and restarts the stream, so you hear a rebuffer when you close the player. Hiding the video element and switching to the audio rendition without a full restart avoids it.
- On launch the bar says "Not playing / Pick a station", but pressing Play starts the stored last station. See N1 in section 8.
- Safari may turn digit strings in show titles into tappable phone links. Add `<meta name="format-detection" content="telephone=no">` (Assumption: it applies to text inserted via `innerHTML` as well).
- The sleep timer uses a plain `setTimeout`. If you ever see it fire late after the device slept, also compare the absolute `sleepAt` time inside `tick()` (Assumption: untested on device).

## 8. Nice-to-have features

The sleep timer, last-station memory, AirPlay, "Up next" and the Spotify link already exist. These ideas fit the same minimal style.

**N1. Show the last station on launch, and accept a `?play=` link** (iPhone, iPad, Mac; Med / S)

The bar reads "Not playing / Pick a station" even though Play will start the stored last station. Select it on launch without playing (browsers block autoplay anyway), so one tap resumes. A `?play=nts1` query parameter uses the same path and lets an iOS Shortcut, an NFC tag or a bookmark open the app on a specific station.

```js
// before the first render()
const fromLink = new URLSearchParams(location.search).get("play");
const start = byId[fromLink] || byId[store.get("last", null)];
if (start) { state.current = start.id; state.status = "paused"; state.restored = true; }

// render(): const lead = state.restored ? "Last played" : ( ...existing lookup... );
// play(): state.restored = false;
// updateSession(): if (state.restored) return;   // no lock-screen controls before anything has played
```

**N2. Recently played tracks** (all devices; Low-Med / M)

Six stations publish track data (Worldwide FM and Subtle through Radiocult; Kiosk, dublab, Cashmere and Do!! You!!! through Airtime). Keep the last 50 distinct tracks in `localStorage` and show them in a simple list with the existing Spotify search link, so a track you liked an hour ago is still findable. This suits a digging habit and needs no backend.

```js
function logTrack(s, t) {
  const h = store.get("history", []), key = `${s.id}|${t.artist}|${t.title}`;
  if (h[0]?.key === key) return;
  h.unshift({ key, station: s.id, artist: t.artist, title: t.title, at: Date.now() });
  store.set("history", h.slice(0, 50));
}
// in refreshTrack(), after state.track is set to an ok track: if (t) logTrack(s, t);
```

**N3. Syncing favourites across iPhone, iPad and Mac** (all devices; Med / S for copy-paste, M for a backend)

Three facts shape the options. A Home Screen web app has storage isolated from Safari by design (a WebKit maintainer's answer on the bug tracker), so favourites made in a Safari tab are already invisible to the installed app on the same phone. Safari tabs (including Safari on the Mac) can have script-writable storage deleted after 7 days of Safari use without interaction with the site, while Home Screen apps are exempt and have their own counter. And a link opened on iOS opens in Safari, not in the installed app (Assumption), so a share-by-link import would land in the wrong storage.

Options, cheapest first:

1. **Copy and paste a code (S).** Copy the favourite ids as text on one device and paste them into a small field on another; Universal Clipboard makes this nearly instant between iPhone, iPad and Mac, and it works inside the installed app.
2. **A tiny backend (M).** A Cloudflare Worker with KV, keyed by a random sync code you paste once per device.
3. **CloudKit JS (L).** True iCloud sync, but it needs an Apple Developer account and a sign-in flow, which is heavy for this app (Assumption on setup effort).

```js
const favCode = () => [...state.favs].join(",");
async function copyFavs() { await navigator.clipboard.writeText(favCode()); toast("Favorites copied"); }
function importFavs(text) {
  const ids = text.split(/[\s,]+/).filter(id => byId[id]);
  ids.forEach(id => state.favs.add(id));
  store.set("favs", [...state.favs]); render();
  toast(`${ids.length} favorites imported`);
}
// after the first favourite is saved: navigator.storage?.persist?.();   // asks Safari to keep the data
```

On the Mac, Safari 17's File > Add to Dock gives the app its own window and storage; I could not confirm whether those apps are exempt from the 7-day rule (Assumption), so keep the copy-paste export as a backup.

**N4. Sleep timer: "until this show ends" and absolute-time checks** (Low-Med / S)

You already know each show's end time, so add a fifth option that sets the timer to it. Fading the volume out is not possible on iPhone and iPad: `audio.volume` is read-only there (Assumption: long-standing iOS behaviour, not re-checked), and routing audio through Web Audio would silence cross-origin streams without CORS headers. A clean stop is the right behaviour.

```js
const SLEEP_STEPS = [0, 15, 30, 60, 90, -1];       // -1 = until the current show ends
function setSleep(min) {
  clearTimeout(sleepTimer);
  const end = state.shows[state.current]?.end;
  const ms = min === -1 ? Math.max(60000, (end || 0) - Date.now()) : min * 60000;
  sleepAt = min ? Date.now() + ms : 0;
  if (min) sleepTimer = setTimeout(() => { sleepAt = 0; if (wantPlay) pauseNow(); toast("Sleep timer: radio paused"); renderSleep(); }, ms);
  toast(min === -1 ? "Sleep timer: end of show" : min ? `Sleep timer: ${min} min` : "Sleep timer off");
  renderSleep();
}
```

The click handler's `SLEEP_STEPS.find(m => m > cur)` needs a small change so -1 sorts last; cycle by index instead.

**N5. Mac keyboard shortcuts** (Mac, iPad keyboard; Low / S)

Media keys already work through Media Session. Add `1`–`9` to play the first nine stations in grid order, `F` for favourite (I1), `S` for the sleep timer, and `?` for a small cheat sheet. The existing handler already ignores inputs; keep it ignoring buttons for Space (C5).

## iOS and Safari differences that affect this app

- **Storage:** a Home Screen app does not share storage with Safari, so favourites live separately in each (N3). Safari tabs, on iPhone and Mac, can lose script-writable storage after 7 days of Safari use without visiting the site; Home Screen apps are exempt. WebKit grants `navigator.storage.persist()` requests by heuristics, including whether the site is a Home Screen app.
- **Audio session:** `navigator.audioSession` is Safari-only (16.4+) and is what keeps playback going with the silent switch on. Chrome and Firefox ignore it, which your try/catch handles.
- **Volume and haptics:** `audio.volume` is read-only on iOS, so no JavaScript fades or ducking (N4). `navigator.vibrate` does not exist on iPhone, so the hold-to-favourite haptic is a no-op (I2).
- **HLS:** Safari plays HLS natively (`canPlayType` is truthy), so hls.js is never loaded on your devices; Chrome and Firefox need it (F4). iOS also stops video when the app leaves the screen, which is why The Lot swaps to audio on `visibilitychange` (A8).
- **Home Screen icons and launch screens:** iOS takes the Home Screen icon from `apple-touch-icon`, not the manifest, and fills transparent pixels with black; yours is opaque, as is the lock-screen artwork (iOS paints transparent corners white on the lock screen). Launch images need `apple-touch-startup-image` (P4).
- **Links:** a link tapped in an installed iOS app that points to another site opens in an in-app Safari view, and a link to your own app from Messages opens in Safari, not in the installed app (Assumption).
- **Viewport and layout units:** use `dvh` instead of `vh` under the Safari toolbar (P6); `inert` needs Safari 15.5+ (C1); `color-mix()` needs 16.2+ (L5); container units need 16+ (the sheet artwork).
- **Background timers:** iOS throttles or suspends page timers when no audio is playing. While audio plays, timers keep running, but once a stream drops, the reconnect timers may be frozen until you return (A1, Assumption). That is why the device test plan in A8 matters more than anything the code can tell me.

## Roadmap

Quick wins are each under an hour and together fit in one evening. Medium-term items are small code changes whose value depends on a device test. Later items are bigger or optional.

| Phase | Item | IDs | Impact | Effort |
| --- | --- | --- | --- | --- |
| Quick win | Landscape player layout (tested CSS) | L1, I6 | High | S |
| Quick win | Make the player sheet an `inert` dialog with focus handling | C1 | High | S |
| Quick win | Keep last known show titles when a fetch fails | D1 | High | S |
| Quick win | Seed schedules from the live site, keep data on scrape failure, plan around the 60-day cron disable | D6 | High | S |
| Quick win | Lock-screen Play/Pause/Stop handlers; stop surprise auto-resume | A3, A4 | Med | S |
| Quick win | VoiceOver labels on bar and tiles; Space no longer hijacks buttons | C2, C3, C5 | Med | S |
| Quick win | Poll only the current station while locked; share the schedule request | D2, D3 | Med | S |
| Quick win | Load big artwork only when the sheet is open, then delete `logos/big/` | F1 | Med | S |
| Quick win | Right-click, F key and touch-only hold for favourites; hold feedback; hint per device | I1, I2, I3 | Med | S |
| Quick win | Drop Google Fonts; add SRI to hls.js | F3, F4 | Low-Med | S |
| Medium-term | Resume after a network give-up when `online` fires | A1 | Med | S |
| Medium-term | Heartbeat stall watchdog; shorter wait after buffering | A5 | Med | S |
| Medium-term | Reuse the audio element when switching stations | A2 | Med | S |
| Medium-term | Run the device test plan and adjust A1–A5 | A8 | High | M |
| Medium-term | Stale-while-revalidate service worker; precache logos; offline indicator | P1, P2, P3 | Med | S |
| Medium-term | Live region for state changes; restore tile focus after re-render | C4, C6 | Med | S |
| Medium-term | Show last station on launch; `?play=` links | N1 | Med | S |
| Medium-term | Favourites copy-and-paste sync; request persistent storage | N3 | Med | S |
| Medium-term | De-duplicate Media Session metadata; AirPlay state | A6, A7 | Low-Med | S |
| Later | Split into modules and add parser tests | F5, D4 | Med | M |
| Later | Dynamic Type via `-apple-system-body` and `rem` | L4 | Low-Med | M |
| Later | Launch images for iPhone and iPad | P4 | Low-Med | M |
| Later | Recently played tracks | N2 | Low-Med | M |
| Later | End-of-show sleep option; Mac shortcuts | N4, N5 | Low-Med | S |
| Later | Fallback link for The Lot; wider off-air detection | D5, D7 | Low-Med | M |
| Later | Backend sync for favourites; light theme | N3, L3 | Low-Med | M |

## Assumptions and sources

**What I could not verify**

- Anything that depends on real iPhone, iPad or Mac behaviour: background and lock-screen playback, reconnect while locked, AirPlay routing, launch screens, Dynamic Type in a Home Screen app. Section 1's test plan (A8) covers these.
- Layout results come from headless Chrome emulating iPhone and iPad sizes with zero safe-area insets, not from Safari. The landscape break in L1 is measured; the exact amount on a real iPhone will be a little worse.
- The station APIs (NTS, Airtime, Radiocult), their CORS headers and response shapes, the live-test host for The Lot, and the stations' streams. My sandbox only reaches package registries and GitHub, so I read your code but did not call them.
- The deployed site: I reviewed the `main` branch of the repo, which your Pages workflow publishes, not a download of the deployed files.
- Safari 17 "Add to Dock" web apps and the 7-day storage rule; `audio.volume` on current iOS; whether iOS fires `contextmenu` on touch long-press.

**Sources**

- Repository reviewed: [hliashmx/radio](https://github.com/hliashmx/radio), commit 466bbf2 (7 Dec 2026).
- Home Screen apps and Safari do not share storage, by design: [WebKit bug 181849](https://bugs.webkit.org/show_bug.cgi?id=181849).
- Home Screen apps have their own days-of-use counter for the 7-day cap: [The Register, 26 Mar 2020](https://www.theregister.com/2020/03/26/apple_relax_were_not_totally/).
- Storage API and persistence heuristics in Safari 17: [WebKit, Updates to Storage Policy](https://webkit.org/?p=14403).
- Scheduled workflows are disabled after 60 days without repository activity: [GitHub Docs, disable and enable workflows](https://docs.github.com/en/enterprise-server@3.15/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows); GitHub emails a warning beforehand, per [this community discussion](https://github.com/orgs/community/discussions/184653).
