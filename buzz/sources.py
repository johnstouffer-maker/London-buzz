"""Fetchers. Each returns (items, health) and never raises: a source that fails
is reported on the page and skipped for that hour."""
import datetime as dt
import email.utils
import hashlib
import html
import json
import os
import re
import time
import urllib.parse
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

from . import config

UA = "london-buzz/0.1 (personal research prototype)"
TAG_RE = re.compile(r"<[^>]+>")
LONDON_RE = re.compile(r"\blondon", re.I)


def http(url, headers=None, data=None, timeout=25):
    h = {"User-Agent": UA}
    h.update(headers or {})
    req = urllib.request.Request(url, headers=h, data=data)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
    if body[:2] == b"\x1f\x8b":            # some feeds send gzip even when not asked
        import gzip
        body = gzip.decompress(body)
    return body


def strip_html(s):
    return re.sub(r"\s+", " ", html.unescape(TAG_RE.sub(" ", s or ""))).strip()


def iso(d):
    return d.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()


def parse_time(s):
    if not s:
        return None
    s = s.strip()
    try:
        return iso(email.utils.parsedate_to_datetime(s))
    except Exception:
        pass
    try:
        if re.fullmatch(r"\d{8}T\d{6}Z", s):  # GDELT
            return iso(dt.datetime.strptime(s, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc))
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return iso(d)
    except Exception:
        return None


def item_id(*parts):
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def outlet_for_domain(domain):
    domain = (domain or "").lower()
    for key, o in config.OUTLETS.items():
        if any(domain == d or domain.endswith("." + d) for d in o["domains"]):
            return key
    return domain or "unknown"


def news_item(origin, outlet, url, title, text, published, now, local, images=None):
    return {"images": images or [],
        "id": item_id("news", url),
        "kind": "news", "origin": origin, "outlet": outlet, "author": outlet,
        "url": url, "title": title.strip(), "text": text[:600],
        "published": published or now, "fetched": now, "local": local,
    }


def social_item(origin, author, url, uri, text, published, now, extra=None):
    it = {
        "id": item_id("social", uri),
        "kind": "social", "origin": origin, "outlet": origin, "author": author,
        "url": url, "title": "", "text": text[:500],
        "published": published or now, "fetched": now, "local": False,
    }
    it.update(extra or {})
    return it


# ---------------------------------------------------------------- RSS

def parse_feed(raw):
    for end in (b"</rss>", b"</feed>", b"</rdf:RDF>"):     # some feeds append junk after the document
        k = raw.rfind(end)
        if k != -1:
            raw = raw[:k + len(end)]
            break
    root = ET.fromstring(raw)
    out = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        f = {"images": []}
        for c in el:
            ct = c.tag.split("}")[-1]
            if ct in ("content", "thumbnail") and c.get("url") and (c.get("medium") in (None, "image") or ct == "thumbnail"):
                f["images"].append(c.get("url"))
            elif ct == "enclosure" and c.get("url") and (c.get("type") or "").startswith("image"):
                f["images"].append(c.get("url"))
            elif ct == "link":
                f.setdefault("link", c.get("href") or (c.text or "").strip())
            elif ct in ("title", "description", "summary", "pubDate", "published", "updated", "date"):
                f.setdefault(ct, c.text or "")
        out.append({
            "title": strip_html(f.get("title")),
            "summary": strip_html(f.get("description") or f.get("summary")),
            "link": f.get("link", ""),
            "published": parse_time(f.get("pubDate") or f.get("published") or f.get("date") or f.get("updated")),
            "images": list(dict.fromkeys(f["images"]))[:2],
        })
    return out


def fetch_rss(now):
    items, health = [], []
    for feed in config.RSS_FEEDS:
        name = f"RSS {config.OUTLETS[feed['outlet']]['name']}{'' if feed['local'] else ' (national)'}"
        try:
            entries = parse_feed(http(feed["url"]))
            kept = 0
            for e in entries:
                if not e["link"] or not e["title"]:
                    continue
                if not feed["local"] and not LONDON_RE.search(e["title"] + " " + e["summary"]):
                    continue
                items.append(news_item("rss", feed["outlet"], e["link"], e["title"], e["summary"],
                                       e["published"], now, feed["local"], e["images"]))
                kept += 1
            health.append({"source": name, "ok": True, "count": kept})
        except urllib.error.HTTPError as ex:
            if ex.code == 304:                          # "not modified": nothing new this hour
                health.append({"source": name, "ok": True, "count": 0})
            else:
                health.append({"source": name, "ok": False, "error": str(ex)[:160]})
        except Exception as ex:
            health.append({"source": name, "ok": False, "error": str(ex)[:160]})
    return items, health


# ---------------------------------------------------------------- GDELT

GDELT = "https://api.gdeltproject.org/api/v2/doc/doc?"


def _gdelt(params):
    """GDELT rate-limits busy shared IPs (like GitHub's runners), so back off and retry."""
    for wait in (0, 15, 45):
        time.sleep(wait)
        try:
            raw = http(GDELT + urllib.parse.urlencode(params), timeout=40)
            break
        except urllib.error.HTTPError as ex:
            if ex.code != 429 or wait == 45:
                raise
    try:
        return json.loads(raw)
    except ValueError:
        raise RuntimeError("GDELT returned non-JSON: " + raw[:120].decode("utf-8", "replace"))


def fetch_gdelt(now, timeline_too=True):
    items, health, timeline = [], [], []
    try:
        data = _gdelt({"query": config.GDELT_QUERY, "mode": "ArtList", "format": "json",
                       "maxrecords": "250", "timespan": "2h", "sort": "DateDesc"})
        for a in data.get("articles", []):
            outlet = outlet_for_domain(a.get("domain"))
            items.append(news_item("gdelt", outlet, a.get("url", ""), a.get("title", ""), "",
                                   parse_time(a.get("seendate")), now, False,
                                   [a["socialimage"]] if a.get("socialimage") else []))
        health.append({"source": "GDELT articles", "ok": True, "count": len(items)})
    except Exception as ex:
        health.append({"source": "GDELT articles", "ok": False, "error": str(ex)[:160]})
    if not timeline_too:
        return items, health, timeline
    time.sleep(6)  # GDELT asks for one request every 5 seconds
    try:
        data = _gdelt({"query": config.GDELT_QUERY, "mode": "TimelineVolRaw", "format": "json",
                       "timespan": f"{config.BASELINE_DAYS}d"})
        for series in data.get("timeline", []):
            for p in series.get("data", []):
                timeline.append({"t": parse_time(p["date"]), "n": p.get("value", 0)})
            break
        health.append({"source": "GDELT volume timeline", "ok": True, "count": len(timeline)})
    except Exception as ex:
        health.append({"source": "GDELT volume timeline", "ok": False, "error": str(ex)[:160]})
    return items, health, timeline


# ---------------------------------------------------------------- Bluesky

def fetch_bluesky(now, since):
    handle, pw = os.environ.get("BSKY_HANDLE"), os.environ.get("BSKY_APP_PASSWORD")
    try:
        if handle and pw:
            sess = json.loads(http("https://bsky.social/xrpc/com.atproto.server.createSession",
                                   {"Content-Type": "application/json"},
                                   json.dumps({"identifier": handle, "password": pw}).encode()))
            base, hdr = "https://bsky.social/xrpc/", {"Authorization": "Bearer " + sess["accessJwt"]}
        else:
            base, hdr = "https://api.bsky.app/xrpc/", {}
        posts, failed = {}, 0
        for query in [config.BLUESKY_QUERY] + config.BLUESKY_PLACE_QUERIES:
            q = {"q": query, "limit": "100" if query == config.BLUESKY_QUERY else "40",
                 "sort": "latest", "lang": "en", "since": since}
            try:
                data = json.loads(http(base + "app.bsky.feed.searchPosts?" + urllib.parse.urlencode(q), hdr))
            except Exception:
                failed += 1
                continue
            for p in data.get("posts", []):
                posts[p["uri"]] = p
        if failed and not posts:
            raise RuntimeError(f"all {failed} searches failed")
        items = []
        for p in posts.values():
            rec, author = p.get("record", {}), p.get("author", {})
            rkey = p["uri"].rsplit("/", 1)[-1]
            url = f"https://bsky.app/profile/{author.get('handle')}/post/{rkey}"
            items.append(social_item("bluesky", "bsky:" + author.get("did", author.get("handle", "?")), url,
                                     p["uri"], rec.get("text", ""), parse_time(rec.get("createdAt")), now,
                                     {"handle": author.get("handle", ""), "images": _bsky_images(p.get("embed")),
                                      "acct_created": parse_time(author.get("createdAt")),
                                      "engagement": p.get("likeCount", 0) + p.get("repostCount", 0)}))
        return items, [{"source": "Bluesky" + ("" if handle else " (no login)"), "ok": True,
                        "count": f"{len(items)} posts from {1 + len(config.BLUESKY_PLACE_QUERIES) - failed} searches"}]
    except Exception as ex:
        hint = "" if handle else " (set BSKY_HANDLE and BSKY_APP_PASSWORD)"
        return [], [{"source": "Bluesky", "ok": False, "error": str(ex)[:140] + hint}]


def _bsky_images(embed):
    if not embed:
        return []
    imgs = embed.get("images") or (embed.get("media") or {}).get("images") or []
    return [i["fullsize"] for i in imgs if i.get("fullsize")][:2]


# ---------------------------------------------------------------- Telegram

TG_POST = re.compile(r'data-post="([^"/]+/\d+)"')
TG_TEXT = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
TG_TIME = re.compile(r'<time[^>]*datetime="([^"]+)"')
TG_IMG = re.compile(r"tgme_widget_message_photo_wrap[^>]*background-image:url\('([^']+)'\)")
SENT_END = re.compile(r"(?<=[.!?])\s")


def parse_telegram(html_text, channel, now, london_re):
    """Posts from a t.me/s/<channel> preview page that mention London or a borough."""
    items = []
    chunks = TG_POST.split(html_text)
    for k in range(1, len(chunks) - 1, 2):
        post, body = chunks[k], chunks[k + 1]
        m = TG_TEXT.search(body)
        if not m:
            continue
        txt = strip_html(m.group(1).replace("<br/>", " ").replace("<br>", " "))
        if not txt or not london_re.search(txt):
            continue
        parts = SENT_END.split(txt, 1)
        title = parts[0][:160]
        rest = parts[1] if len(parts) > 1 else ""
        t = TG_TIME.search(body)
        img = TG_IMG.search(body)
        it = news_item("telegram", "tg:" + channel.lower(), f"https://t.me/{post}", title, rest,
                       parse_time(t.group(1)) if t else now, now, False, [img.group(1)] if img else [])
        items.append(it)
    return items


def fetch_telegram(now):
    from . import text
    london_re = re.compile(r"\b(london|" + "|".join(text.BOROUGHS) + r")\b", re.I)
    items, health = [], []
    for ch in config.TELEGRAM_CHANNELS:
        try:
            got = parse_telegram(http(f"https://t.me/s/{ch}").decode("utf-8", "replace"), ch, now, london_re)
            items += got
            health.append({"source": f"Telegram {ch}", "ok": True, "count": len(got)})
        except Exception as ex:
            health.append({"source": f"Telegram {ch}", "ok": False, "error": str(ex)[:160]})
    return items, health


# ---------------------------------------------------------------- Mastodon

def fetch_mastodon(now):
    items, health, seen = [], [], set()
    for inst in config.MASTODON_INSTANCES:
        for tag in config.MASTODON_TAGS:
            try:
                data = json.loads(http(f"https://{inst}/api/v1/timelines/tag/{tag}?limit=40"))
                n = 0
                for s in data:
                    if s.get("reblog") or s.get("uri") in seen:
                        continue
                    if s.get("language") not in (None, "en"):
                        continue
                    seen.add(s["uri"])
                    acct = s.get("account", {})
                    items.append(social_item(
                        "mastodon", "masto:" + acct.get("url", acct.get("acct", "?")), s.get("url") or s["uri"],
                        s["uri"], strip_html(s.get("content")), parse_time(s.get("created_at")), now,
                        {"handle": acct.get("acct", ""), "bio": strip_html(acct.get("note"))[:200],
                         "acct_created": parse_time(acct.get("created_at")),
                         "images": [m["url"] for m in s.get("media_attachments", []) if m.get("type") == "image" and m.get("url")][:2],
                         "engagement": s.get("favourites_count", 0) + s.get("reblogs_count", 0)}))
                    n += 1
                health.append({"source": f"Mastodon {inst} #{tag}", "ok": True, "count": n})
            except Exception as ex:
                health.append({"source": f"Mastodon {inst} #{tag}", "ok": False, "error": str(ex)[:160]})
    return items, health


# ---------------------------------------------------------------- Fact checks (pillar 2)

def search_factchecks(query):
    key = os.environ.get("FACTCHECK_API_KEY")
    if not key:
        return None
    url = "https://factchecktools.googleapis.com/v1alpha1/claims:search?" + urllib.parse.urlencode(
        {"query": query, "languageCode": "en", "maxAgeDays": "30", "pageSize": "10", "key": key})
    try:
        data = json.loads(http(url))
    except Exception:
        return None
    out = []
    for c in data.get("claims", []):
        for r in c.get("claimReview", [])[:1]:
            out.append({"claim": c.get("text", ""), "rating": r.get("textualRating", ""),
                        "publisher": r.get("publisher", {}).get("name", ""), "url": r.get("url", "")})
    return out


def collect(now, since, gdelt_cursor=None):
    from . import gdelt_raw, text
    items, health, timeline = [], [], []
    for fn in (fetch_rss, fetch_mastodon, fetch_telegram):
        i, h = fn(now)
        items += i
        health += h
    try:
        i, h, gdelt_cursor = gdelt_raw.fetch(now, gdelt_cursor, text.BOROUGHS)
        items += i
        health += h
        raw_ok = h[0]["ok"]
    except Exception as ex:
        health.append({"source": "GDELT raw files", "ok": False, "error": str(ex)[:160]})
        raw_ok = False
    if not raw_ok:                                   # fall back to the (often rate-limited) search API
        i, h, timeline = fetch_gdelt(now, timeline_too=False)
        items += i
        health += h
    i, h = fetch_bluesky(now, since)
    items += i
    health += h
    return items, health, timeline, gdelt_cursor


PARA = re.compile(r"<p[^>]*>(.*?)</p>", re.S | re.I)


def fetch_article_text(url):
    """Paragraph text of an article page, for random full-article audits."""
    raw = http(url, timeout=20)[:1500000].decode("utf-8", "replace")
    paras = [strip_html(p) for p in PARA.findall(raw)]
    return " ".join(p for p in paras if len(p) > 40)[:12000]
