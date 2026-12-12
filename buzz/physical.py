"""Idea 3: check stories against physical reality, using free feeds that need no key.

  TfL line status          tube, DLR, Overground, Elizabeth line disruptions
  Environment Agency       flood alerts and warnings within 40 km of central London
  Met Office               weather warnings for London & South East England
  USGS                     earthquakes within 300 km

A story is only checked when it is about something one of these feeds can see. Fires,
crime and protests have no free real-time physical feed here yet (NASA FIRMS satellite
fire data needs a free key), so those stories show "no physical check available"."""
import datetime as dt
import json
import re
import urllib.parse

from . import sources

CATEGORIES = {
    "transport": re.compile(r"\b(tube|underground|overground|dlr|elizabeth line|tfl|signal failure|line (closed|suspended)|"
                            r"(bakerloo|central|circle|district|hammersmith|jubilee|metropolitan|northern|piccadilly|victoria|"
                            r"waterloo) line|tube strike|rail strike)\b", re.I),
    "flood": re.compile(r"\b(flood|flooding|flooded|burst water main)\b", re.I),
    "weather": re.compile(r"\b(storm \w+|gale|snow|ice warning|heatwave|thunderstorm|weather warning|amber warning|yellow warning|fog)\b", re.I),
    "quake": re.compile(r"\b(earthquake|tremor)\b", re.I),
}
LINES = ["bakerloo", "central", "circle", "district", "hammersmith", "jubilee", "metropolitan", "northern",
         "piccadilly", "victoria", "waterloo", "dlr", "overground", "elizabeth", "mildmay", "suffragette",
         "weaver", "windrush", "lioness", "liberty"]


def fetch(now):
    """Returns (signals, health). A signal: {source, category, text, t}."""
    sig, health = [], []

    def run(name, fn):
        try:
            got = fn()
            sig.extend(got)
            health.append({"source": name, "ok": True, "count": len(got)})
        except Exception as ex:
            health.append({"source": name, "ok": False, "error": str(ex)[:160]})

    def tfl():
        data = json.loads(sources.http("https://api.tfl.gov.uk/Line/Mode/tube,dlr,overground,elizabeth-line/Status"))
        out = []
        for line in data:
            for st in line.get("lineStatuses", []):
                if st.get("statusSeverity", 10) < 10:     # 10 = Good Service
                    out.append({"source": "TfL", "category": "transport",
                                "text": f"{line.get('name')}: {st.get('statusSeverityDescription')}. {st.get('reason') or ''}"[:300],
                                "t": now})
        return out

    def ea():
        data = json.loads(sources.http("https://environment.data.gov.uk/flood-monitoring/id/floods?lat=51.507&long=-0.128&dist=40"))
        return [{"source": "Environment Agency", "category": "flood",
                 "text": f"{f.get('severity')}: {f.get('description')}"[:300], "t": now} for f in data.get("items", [])]

    def met():
        items = sources.parse_feed(sources.http("https://www.metoffice.gov.uk/public/data/PWSCache/WarningsRSS/Region/se"))
        return [{"source": "Met Office", "category": "weather", "text": (e["title"] + ". " + e["summary"])[:300],
                 "t": now} for e in items]

    def usgs():
        start = (dt.datetime.fromisoformat(now) - dt.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
        q = urllib.parse.urlencode({"format": "geojson", "latitude": 51.507, "longitude": -0.128,
                                    "maxradiuskm": 300, "starttime": start, "minmagnitude": 1.5})
        data = json.loads(sources.http("https://earthquake.usgs.gov/fdsnws/event/1/query?" + q))
        return [{"source": "USGS", "category": "quake",
                 "text": f"M{f['properties'].get('mag')} {f['properties'].get('place')}", "t": now}
                for f in data.get("features", [])]

    for name, fn in (("TfL line status", tfl), ("Environment Agency floods", ea),
                     ("Met Office warnings", met), ("USGS earthquakes", usgs)):
        run(name, fn)
    return sig, health


def check(story_text, signals, feeds_ok):
    """Returns {category, status, evidence} or None if no physical feed covers this story.
    status: 'matched' | 'no match' | 'feed down'."""
    for cat, pat in CATEGORIES.items():
        if not pat.search(story_text):
            continue
        source_for = {"transport": "TfL line status", "flood": "Environment Agency floods",
                      "weather": "Met Office warnings", "quake": "USGS earthquakes"}[cat]
        if not feeds_ok.get(source_for):
            return {"category": cat, "status": "feed down", "evidence": source_for + " unavailable this run"}
        cands = [s for s in signals if s["category"] == cat]
        if cat == "transport":
            named = [l for l in LINES if re.search(r"\b" + l + r"\b", story_text, re.I)]
            if named:
                cands = [s for s in cands if any(re.search(r"\b" + l + r"\b", s["text"], re.I) for l in named)]
        if cands:
            return {"category": cat, "status": "matched", "evidence": f"{cands[0]['source']}: {cands[0]['text'][:140]}"}
        return {"category": cat, "status": "no match",
                "evidence": f"{source_for} shows nothing matching right now (the story may be about the past or the future)"}
    return None
