#!/usr/bin/env python3
"""Writes lot-schedule.json: The Lot Radio's shows (title, genres, profile links, start, end) from the schedule embedded in
thelotradio.com. Their site doesn't allow other sites to read it, so a GitHub Action runs this every hour and
publishes the file next to the web app."""
import datetime
import json
import re
import sys
import urllib.request

URL = "https://www.thelotradio.com"
EVENT = re.compile(
    # the description is missing on some events (the holiday "STAFF PICKS" days), so it's optional
    r'"summary":"((?:[^"\\]|\\.){1,200})",(?:"description":"((?:[^"\\]|\\.){0,4000})",)?"start":"([0-9T:+\-.Z]+)","end":"([0-9T:+\-.Z]+)"')


def unescape(s):
    return json.loads('"' + s + '"')


def genres(description):
    """The description ends with genre lines ("Techno", "House"); links and prose come first."""
    text = re.sub(r"<[^>]+>", "\n", unescape(description))  # some descriptions are HTML
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    tags = []
    for l in reversed(lines):
        if "http" in l or "@" in l or len(l) > 28 or l.endswith((".", "!", "?")):
            break
        tags.insert(0, l)
    return tags[:4]


# Profile links in the description: Instagram, SoundCloud, Mixcloud, Bandcamp. Empty template links
# ("instagram.com/" with no name) and event pages are skipped.
PROFILE = re.compile(r"https?://(?:www\.|m\.)?(instagram\.com|soundcloud\.com|mixcloud\.com)/([A-Za-z0-9._-]{2,40})/?"
                     r"|https?://([a-z0-9-]{2,40})\.bandcamp\.com")
NOT_PROFILES = {"p", "reel", "reels", "explore", "stories", "tv", "discover", "search", "events"}
LABEL = {"instagram.com": "Instagram", "soundcloud.com": "SoundCloud", "mixcloud.com": "Mixcloud"}


def links(description):
    found, seen = [], set()
    for m in PROFILE.finditer(unescape(description)):
        site, handle, bandcamp = m.groups()
        if bandcamp:
            url, label = f"https://{bandcamp}.bandcamp.com", f"Bandcamp · {bandcamp}"
        else:
            handle = handle.rstrip(".")
            if handle.lower() in NOT_PROFILES:
                continue
            url, label = f"https://www.{site}/{handle}", f"{LABEL[site]} · {handle}"
        if url.lower() not in seen:
            seen.add(url.lower()); found.append({"label": label, "url": url})
    return found[:4]


# The page is a Next.js app: a long description can be stored once as a separate text chunk and referenced as "$43".
# The chunk is "43:T<length in hex>,<text>" in the RSC stream (the self.__next_f.push strings, joined); text chunks
# can follow each other with no separator, so the id is matched only where no hex digit precedes it.
def rsc_stream(raw):
    parts = re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', raw)
    out = []
    for p in parts:
        try:
            out.append(json.loads('"' + p + '"'))
        except ValueError:
            pass
    return "".join(out).encode("utf-8")


def resolve(desc, rsc):
    m = re.fullmatch(r"\$([0-9a-f]+)", desc or "")
    if not m:
        return desc
    c = re.search(rb"(?<![0-9a-f])" + m.group(1).encode() + rb":T([0-9a-f]+),", rsc)
    if not c:
        return ""   # an unresolved reference isn't a genre
    n = int(c.group(1), 16)
    text = rsc[c.end():c.end() + n].decode("utf-8", "replace")
    return json.dumps(text)[1:-1]   # back to the escaped form the other helpers expect


def main(out, saved=None):
    if saved:  # a saved copy of the page (for testing)
        raw = open(saved, encoding="utf-8", errors="replace").read()
    else:
        req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (radio web app schedule)"})
        raw = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    page = raw.replace('\\"', '"')
    rsc = rsc_stream(raw)
    now = datetime.datetime.now(datetime.timezone.utc)
    seen, shows = set(), []
    for m in EVENT.finditer(page):
        title, desc, start, end = m.groups()
        try:
            s = datetime.datetime.fromisoformat(start.replace("Z", "+00:00"))
            e = datetime.datetime.fromisoformat(end.replace("Z", "+00:00"))
        except ValueError:
            continue
        if e < now - datetime.timedelta(hours=1) or s > now + datetime.timedelta(hours=36) or (start, title) in seen:
            continue
        seen.add((start, title))
        desc = resolve(desc, rsc) if desc else ""
        shows.append({"title": unescape(title).strip(), "genres": genres(desc), "links": links(desc),
                      "start": s.astimezone(datetime.timezone.utc).isoformat(),
                      "end": e.astimezone(datetime.timezone.utc).isoformat()})
    shows.sort(key=lambda x: x["start"])
    if not shows:
        sys.exit("no shows found: the page layout may have changed")
    with open(out, "w") as f:
        json.dump({"updated": now.isoformat(timespec="seconds"), "shows": shows}, f, ensure_ascii=False, indent=1)
    print(f"{len(shows)} shows written to {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "lot-schedule.json", sys.argv[2] if len(sys.argv) > 2 else None)
