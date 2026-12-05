#!/usr/bin/env python3
"""Writes radiocult-schedule.json: the next 36 hours of shows for the Radiocult stations (Worldwide FM, Subtle),
as {station key: [{title, start, end}]}. Radiocult's schedule API only answers its own site, so the hourly
GitHub Action collects it and publishes it next to the web app. A station that fails is left out."""
import datetime
import json
import sys
import urllib.parse
import urllib.request

STATIONS = ["worldwide-fm", "subtle-radio-dd2656d9"]


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def main(out):
    now = datetime.datetime.now(datetime.timezone.utc)
    q = urllib.parse.urlencode({"startDate": iso(now - datetime.timedelta(hours=3)),
                                "endDate": iso(now + datetime.timedelta(hours=36))})
    result = {}
    for key in STATIONS:
        url = f"https://api.radiocult.fm/api/station/{key}/schedule?{q}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (radio web app schedule)"})
            data = json.load(urllib.request.urlopen(req, timeout=30))
        except Exception as e:  # noqa: BLE001 - one station failing shouldn't sink the other
            print(f"{key}: {e}", file=sys.stderr)
            continue
        shows = [{"title": (s.get("title") or "").strip(), "start": s["startDateUtc"], "end": s["endDateUtc"]}
                 for s in data.get("schedules", []) if s.get("title") and s.get("startDateUtc") and s.get("endDateUtc")]
        result[key] = sorted(shows, key=lambda x: x["start"])
        print(f"{key}: {len(shows)} shows")
    with open(out, "w") as f:
        json.dump({"updated": now.isoformat(timespec="seconds"), "stations": result}, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "radiocult-schedule.json")
