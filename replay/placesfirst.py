"""Places-first event grouping, for the offline replay.

Two ideas replace the keyword grouping in buzz/pipeline.py:

1. A post or article only takes part if it names a specific place (a station, street,
   neighbourhood, park, landmark) from a place list with coordinates. "London" on its own is
   not a place. Names that are also common words ("Bank", "Angel", "Victoria") or that exist
   all over the city ("High Street", "Church Road") are "vague": they are kept, but cannot
   place an item on their own.
2. Items join an event only if they are near each other (same place name, or points within
   NEAR_KM), close in time, and close in meaning, measured by a small sentence-embedding
   model. The model only says how similar two texts are; it never judges truth.

Nothing here is London-specific except the place list passed in, so the same code can run
on any city's list (the "zoom-in" layer for a place that spikes)."""
import math
import re
from collections import Counter

NEAR_KM = 1.5            # two places this close count as the same spot
WINDOW_H = 12            # an event stays open this long after its last item
SIM_MEMBER = 0.55        # cosine to the closest item already in the event
SIM_CENTROID = 0.45      # cosine to the event's average
MAX_WORDS = 6            # longest place name, in words
COMMON_ZIPF = 3.8        # single-word names at least this common in English are vague
SPREAD_KM = 4.0          # a name whose points are further apart than this is vague

URL_RE = re.compile(r"(?:https?://|www\.)\S*|\b\S+\.(?:com|co\.uk|org|net|uk|ly|be)/\S*", re.I)
TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z'’\-&\.]*|\d+")
# London's own centre point as geocoders use it: means "somewhere in London", not a place.
CITY_POINTS = [(51.5074, -0.1278), (51.5, -0.1167), (51.5085, -0.1257), (51.5072, -0.1275)]


BBOX = (51.28, 51.70, -0.52, 0.34)   # Greater London; a zoom-in list for another city has its own


def in_london(pt):
    return BBOX[0] <= pt[0] <= BBOX[1] and BBOX[2] <= pt[1] <= BBOX[3]


def km(a, b):
    dlat = math.radians(b[0] - a[0])
    dlon = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return 6371 * math.hypot(dlat, dlon)


def clean_text(item):
    t = ((item.get("title") or "") + ". " + (item.get("text") or "")).strip(". ")
    t = URL_RE.sub(" ", t)
    t = re.sub(r"#\s*(\w)", r"\1", t)             # "# london" and "#london" -> "london"
    return re.sub(r"\s+", " ", t).strip()[:400]


class Gazetteer:
    def __init__(self, places, common=None):
        """places: [{"name", "kind", "points": [[lat, lon], ...]}]; common(word) -> zipf."""
        self.by_name = {}
        for p in places:
            pts = [tuple(x) for x in p["points"]]
            spread = max((km(a, b) for a in pts for b in pts), default=0)
            vague = spread > SPREAD_KM
            words = p["name"].split()
            if len(words) == 1 and common and common(p["name"].lower()) >= COMMON_ZIPF:
                vague = True
            if p["name"].lower() in ("london", "greater london", "city", "central", "england"):
                continue
            self.by_name[p["name"]] = {"name": p["name"], "kind": p.get("kind", "area"),
                                       "points": pts, "vague": vague}

    def find(self, text):
        """Place names in text, longest first, case-sensitive (names are capitalised)."""
        toks = [(m.group(0).rstrip(".,'’"), m.start()) for m in TOKEN_RE.finditer(text)]
        out, i = [], 0
        while i < len(toks):
            hit = None
            for n in range(min(MAX_WORDS, len(toks) - i), 0, -1):
                name = " ".join(t for t, _ in toks[i:i + n])
                if name in self.by_name and name[0].isupper():
                    hit = (n, self.by_name[name])
                    break
            if hit:
                out.append(hit[1])
                i += hit[0]
            else:
                i += 1
        return out


def locate(item, gaz):
    """(specific places, vague places, points) for one item."""
    found = gaz.find((item.get("title") or "") + " . " + (item.get("text") or ""))
    specific = [p for p in found if not p["vague"]]
    vague = [p for p in found if p["vague"]]
    pts = [pt for p in specific for pt in p["points"]]
    # GDELT's own coordinates are not used: on this data they are often a guess (Essex and
    # Nigerian stories pinned to west London). A place has to be named in the text.
    return specific, vague, pts


def hours(a, b):
    from datetime import datetime
    fa = datetime.fromisoformat(a.replace("Z", "+00:00"))
    fb = datetime.fromisoformat(b.replace("Z", "+00:00"))
    return abs((fb - fa).total_seconds()) / 3600


def near(names_a, pts_a, names_b, pts_b):
    if names_a & names_b:
        return True
    return any(km(p, q) <= NEAR_KM for p in pts_a for q in pts_b)


def group(items, gaz, embed):
    """items: dicts as stored on the data branch. embed(list of str) -> unit vectors (numpy).
    Returns (events, stats). Items with no specific place are left out of events."""
    import numpy as np
    placed = []
    no_place = 0
    for it in items:
        specific, vague, pts = locate(it, gaz)
        if not pts:
            no_place += 1
            continue
        placed.append({"item": it, "names": {p["name"] for p in specific}, "pts": pts,
                       "place_names": [p["name"] for p in specific],
                       "text": clean_text(it)})
    placed.sort(key=lambda x: x["item"]["published"])
    vecs = embed([p["text"] for p in placed]) if placed else np.zeros((0, 1))
    events = []
    for k, p in enumerate(placed):
        v = vecs[k]
        best, best_sim = None, 0
        for ev in events:
            if hours(ev["last"], p["item"]["published"]) > WINDOW_H:
                continue
            if not near(p["names"], p["pts"], ev["names"], ev["pts"]):
                continue
            c = ev["sum"] / np.linalg.norm(ev["sum"])
            sc = float(c @ v)
            sm = max(float(vecs[j] @ v) for j in ev["members"])
            if sc >= SIM_CENTROID and sm >= SIM_MEMBER and sm > best_sim:
                best, best_sim = ev, sm
        if best is None:
            best = {"members": [], "names": set(), "pts": [], "sum": np.zeros_like(v),
                    "first": p["item"]["published"], "last": p["item"]["published"]}
            events.append(best)
        best["members"].append(k)
        best["names"] |= p["names"]
        best["pts"].extend(p["pts"][:3])
        best["sum"] = best["sum"] + v
        best["last"] = max(best["last"], p["item"]["published"])
    out = []
    for ev in events:
        members = [placed[j] for j in ev["members"]]
        out.append({
            "place": Counter(n for m in members for n in m["place_names"]).most_common(1)[0][0],
            "first": ev["first"], "last": ev["last"],
            "items": [m["item"] for m in members],
        })
    stats = {"items": len(items), "placed": len(placed), "no_place": no_place, "events": len(out)}
    return out, stats
