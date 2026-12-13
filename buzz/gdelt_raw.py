"""GDELT from its raw 15-minute files instead of the search API.

GDELT's DOC API rate-limits GitHub's shared servers, but the raw files on
data.gdeltproject.org are plain static downloads. Every 15 minutes GDELT publishes a
Global Knowledge Graph (GKG) file of every article it read, with the URL, source,
page title, places mentioned (with coordinates) and sharing image. Each hourly run
downloads the files it hasn't seen yet (normally 4, each a few MB zipped), streams
through them and keeps English-language articles about London. Nothing else is kept."""
import datetime as dt
import io
import math
import re
import zipfile

from . import config, sources

BASE = "http://data.gdeltproject.org/gdeltv2/"
TITLE_RE = re.compile(r"<PAGE_TITLE>(.*?)</PAGE_TITLE>", re.S)
LONDON_WORD = re.compile(r"\blondon\b", re.I)
FINANCE = re.compile(r"london[- ](listed|stock exchange|metal exchange|market|shares)|\bftse\b|\blse\b", re.I)


def _km(lat, lon):
    la, lo = math.radians(lat), math.radians(lon)
    cla, clo = math.radians(51.507), math.radians(-0.128)
    h = math.sin((la - cla) / 2) ** 2 + math.cos(la) * math.cos(cla) * math.sin((lo - clo) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def london_mentions(enhanced_locations, want_spot=False):
    """How many place mentions fall within GDELT_RADIUS_KM of central London (and, with
    want_spot, the coordinates of the first one more specific than plain "London")."""
    n, spot = 0, None
    for loc in (enhanced_locations or "").split(";"):
        f = loc.split("#")
        if len(f) < 7:
            continue
        try:
            lat, lon = float(f[5]), float(f[6])
        except ValueError:
            continue
        if f[2] == "UK" and _km(lat, lon) <= config.GDELT_RADIUS_KM:
            n += 1
            if spot is None and not f[1].startswith("London,"):
                spot = (lat, lon)
    return (n, spot) if want_spot else n


def parse_gkg(raw_zip, now, boroughs=()):
    """English GKG zip bytes -> list of news items about London."""
    out = []
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as z:
        name = z.namelist()[0]
        with z.open(name) as fh:
            for line in io.TextIOWrapper(fh, encoding="utf-8", errors="replace"):
                f = line.rstrip("\n").split("\t")
                if len(f) < 27 or f[2] != "1":            # 1 = web article
                    continue
                if "London" not in f[9] and "London" not in f[10]:
                    continue                               # cheap pre-filter before parsing places
                m = TITLE_RE.search(f[26])
                title = sources.strip_html(m.group(1)) if m else ""
                if not title:
                    continue
                places, spot = london_mentions(f[10], want_spot=True)
                in_title = LONDON_WORD.search(title) or any(re.search(r"\b" + b + r"\b", title, re.I) for b in boroughs)
                if places == 0 or FINANCE.search(title):   # Ontario, or "London-listed" market news
                    continue
                if not (in_title or places >= 2):          # one passing mention isn't London news
                    continue
                domain = f[3].lower()
                pub = sources.parse_time(f[1][:8] + "T" + f[1][8:14] + "Z") if len(f[1]) >= 14 else now
                img = [f[18]] if f[18].startswith("http") else []
                it = sources.news_item("gdelt", sources.outlet_for_domain(domain), f[4], title, "",
                                       pub, now, False, img)
                if spot:
                    it["lat"], it["lon"] = spot
                out.append(it)
    return out


def stamps_since(last, latest, limit):
    """15-minute file stamps after `last` up to `latest` (YYYYMMDDHHMMSS), newest `limit` only."""
    t = dt.datetime.strptime(latest, "%Y%m%d%H%M%S")
    stop = dt.datetime.strptime(last, "%Y%m%d%H%M%S") if last else t - dt.timedelta(minutes=15 * limit)
    out = []
    while t > stop and len(out) < limit:
        out.append(t.strftime("%Y%m%d%H%M%S"))
        t -= dt.timedelta(minutes=15)
    return sorted(out)


def fetch(now, cursor, boroughs=()):
    """Returns (items, health, new_cursor)."""
    lu = sources.http(BASE + "lastupdate.txt", timeout=30).decode()
    m = re.search(r"/(\d{14})\.gkg\.csv\.zip", lu)
    if not m:
        raise RuntimeError("lastupdate.txt has no GKG file")
    latest = m.group(1)
    items, got, missing = [], 0, 0
    due = stamps_since(cursor, latest, config.GDELT_MAX_FILES)
    if not due:
        return [], [{"source": "GDELT raw files", "ok": True, "count": "no new 15-minute file since the last run"}], cursor
    for st in due:
        try:
            raw = sources.http(f"{BASE}{st}.gkg.csv.zip", timeout=90)
        except Exception:
            missing += 1                                    # GDELT occasionally skips a slot
            continue
        items += parse_gkg(raw, now, boroughs)
        got += 1
    seen, uniq = set(), []
    for i in items:
        if i["url"] not in seen:
            seen.add(i["url"])
            uniq.append(i)
    uniq.sort(key=lambda i: (i["outlet"] not in config.OUTLETS, not i["url"].split("/")[2].endswith(".uk")))
    uniq = uniq[:config.GDELT_MAX_ITEMS]
    health = {"source": "GDELT raw files", "ok": got > 0,
              "count": f"{len(uniq)} London articles from {got} files" + (f" ({missing} missing)" if missing else "")}
    if not got:
        health["error"] = f"no files downloaded ({missing} missing)"
    return uniq, [health], latest if got else cursor
