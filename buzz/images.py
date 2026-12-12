"""Image checks (idea 3, photo provenance). Only image URLs are stored, never the images.
Each run downloads a handful of images from the top stories, checks them in memory and
keeps a 64-bit fingerprint. Checks:

  content credentials  C2PA manifest present? valid? who signed it? (c2pa-python)
  recycled photo       perceptual hash (dHash) close to a photo first seen in another
                       story more than a day earlier
  EXIF                 capture date long before the story, or GPS far from London
                       (most platforms strip EXIF, so absence means nothing)

Needs Pillow and c2pa-python (free, installed by the workflow). Without them the checks
are skipped and the page says so."""
import datetime as dt
import io
import math

from . import config, sources

try:
    from PIL import Image, ExifTags
except ImportError:                       # pragma: no cover
    Image = None
try:
    import c2pa
except Exception:                         # pragma: no cover
    c2pa = None

LONDON = (51.507, -0.128)
MAX_BYTES = 6_000_000


def available():
    return Image is not None


def dhash(img):
    g = img.convert("L").resize((9, 8))
    px = list(g.getdata())
    bits = 0
    for r in range(8):
        for c in range(8):
            bits = (bits << 1) | (px[r * 9 + c] > px[r * 9 + c + 1])
    return f"{bits:016x}"


def hamming(a, b):
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def _gps_to_deg(v, ref):
    d, m, s = (float(x) for x in v)
    deg = d + m / 60 + s / 3600
    return -deg if ref in ("S", "W") else deg


def exif_info(img):
    out = {}
    try:
        ex = img.getexif()
    except Exception:
        return out
    if not ex:
        return out
    tags = {ExifTags.TAGS.get(k, k): v for k, v in ex.items()}
    try:
        sub = ex.get_ifd(0x8769)                 # Exif sub-IFD holds DateTimeOriginal
        tags.update({ExifTags.TAGS.get(k, k): v for k, v in sub.items()})
    except Exception:
        pass
    when = tags.get("DateTimeOriginal") or tags.get("DateTime")
    if when:
        try:
            out["taken"] = dt.datetime.strptime(str(when).strip(), "%Y:%m:%d %H:%M:%S").replace(
                tzinfo=dt.timezone.utc).isoformat()
        except ValueError:
            pass
    try:
        gps = ex.get_ifd(0x8825)
        if gps and 2 in gps and 4 in gps:
            lat, lon = _gps_to_deg(gps[2], gps.get(1, "N")), _gps_to_deg(gps[4], gps.get(3, "E"))
            out["gps"] = [round(lat, 4), round(lon, 4)]
    except Exception:
        pass
    return out


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def credentials(data, mime):
    """C2PA content credentials, or None if the image has none (most don't, yet)."""
    if c2pa is None or b"c2pa" not in data:          # cheap pre-check: manifests carry a 'c2pa' label
        return None
    try:
        r = c2pa.Reader(mime, io.BytesIO(data))
        m = r.get_active_manifest() or {}
        state = r.get_validation_state() if hasattr(r, "get_validation_state") else None
        sig = (m.get("signature_info") or {}) if isinstance(m, dict) else {}
        out = {"present": True, "state": str(state or "unknown"),
               "signer": sig.get("issuer") or sig.get("common_name") or "",
               "generator": (m.get("claim_generator") or "") if isinstance(m, dict) else ""}
        r.close()
        return out
    except Exception as ex:
        return {"present": True, "state": "unreadable", "signer": "", "generator": "", "error": str(ex)[:80]}


def check_image(data, url, story_id, story_first, now, seen, fetch_note=""):
    """Run all checks on one downloaded image. `seen` is state['img_hashes'] and is updated."""
    res = {"url": url, "flags": [], "good": []}
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        res["error"] = "not a readable image"
        return res
    mime = Image.MIME.get(img.format, "image/jpeg")
    h = dhash(img)
    res["hash"] = h
    for other, meta in seen.items():
        if meta["story"] != story_id and hamming(h, other) <= config.IMAGE_HASH_DISTANCE and \
                (dt.datetime.fromisoformat(now) - dt.datetime.fromisoformat(meta["first"])).total_seconds() > 86400:
            res["flags"].append(f"photo seen before, {meta['first'][:10]}, in another story")
            break
    if h not in seen:
        seen[h] = {"first": now, "story": story_id, "url": url}
    ex = exif_info(img)
    if ex.get("taken") and ex["taken"] < (dt.datetime.fromisoformat(story_first) - dt.timedelta(days=2)).isoformat():
        res["flags"].append(f"camera date {ex['taken'][:10]}, before this story began")
    if ex.get("gps") and km(ex["gps"], LONDON) > 60:
        res["flags"].append(f"camera location {ex['gps'][0]}, {ex['gps'][1]} is {km(ex['gps'], LONDON):.0f} km from London")
    if ex.get("taken") and not res["flags"]:
        res["good"].append(f"camera date {ex['taken'][:10]} fits")
    cr = credentials(data, mime)
    if cr:
        res["c2pa"] = cr
        st = cr["state"].lower()
        if "valid" in st and "invalid" not in st or "trusted" in st:
            res["good"].append(f"content credentials {cr['state']}" + (f", signed by {cr['signer']}" if cr["signer"] else ""))
        else:
            res["flags"].append(f"content credentials present but {cr['state']}")
    return res


def run_checks(state, ranked_story_ids, now, fetch=None):
    """Check up to IMAGES_PER_RUN unchecked images from the top stories. Returns a health row."""
    if not available():
        return {"source": "Image checks", "ok": False, "error": "Pillow not installed"}
    fetch = fetch or (lambda u: sources.http(u, timeout=15))
    seen = state.setdefault("img_hashes", {})
    cut = (dt.datetime.fromisoformat(now) - dt.timedelta(days=config.IMAGE_HASH_KEEP_DAYS)).isoformat()
    for k in [k for k, v in seen.items() if v["first"] < cut]:
        del seen[k]
    done, tried = 0, 0
    for sid in ranked_story_ids:
        s = state["stories"][sid]
        checks = s.setdefault("img_checks", {})
        for it in s["items"]:
            for url in it.get("images", [])[:2]:
                if tried >= config.IMAGES_PER_RUN:
                    break
                if url in checks:
                    continue
                tried += 1
                try:
                    data = fetch(url)
                    if len(data) > MAX_BYTES:
                        raise ValueError("too large")
                except Exception as ex:
                    checks[url] = {"url": url, "flags": [], "good": [], "error": str(ex)[:60]}
                    continue
                checks[url] = check_image(data, url, sid, s["first"], now, seen)
                checks[url]["outlet"] = it["outlet"]
                done += 1
    return {"source": "Image checks (C2PA" + ("" if c2pa else " unavailable") + ", reuse, EXIF)", "ok": True,
            "count": f"{done} of {tried} images checked"}


def summary(s):
    """For the certainty label: what the photos in this story tell us."""
    checks = [c for c in (s.get("img_checks") or {}).values() if "hash" in c]
    notes, warn = [], False
    for c in checks:
        for f in c["flags"]:
            notes.append(f"photo warning: {f}")
            warn = True
        for g in c["good"]:
            notes.append(f"photo: {g}")
    if checks and not notes:
        notes.append(f"{len(checks)} photo{'s' if len(checks) != 1 else ''} checked, nothing found (most images carry no credentials or EXIF)")
    return {"checked": len(checks), "warn": warn, "notes": list(dict.fromkeys(notes))[:4]}
