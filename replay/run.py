"""Offline replay: run today's keyword grouping and the places-first grouping on the same
saved posts and articles, and write a blind sample of events for hand-labelling.

    python3 -m replay.run --data DATA_DIR --day 2026-12-15 --out replay/out

DATA_DIR is a checkout of the data branch. Nothing live is touched: no fetching, no alerts,
no page, no state written back."""
import argparse
import hashlib
import json
import os
import random
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from buzz import pipeline, places, text
from replay import placesfirst

HERE = os.path.dirname(__file__)


# ---------------------------------------------------------------- inputs

def load_items(data_dir, days):
    items = []
    for day, kind in ((d, k) for d in days.split(",") for k in ("news", "social")):
        path = os.path.join(data_dir, "items", f"{day}-{kind}.jsonl")
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line:
                    it = json.loads(line)
                    it.setdefault("kind", kind)
                    it.setdefault("title", "")
                    it.setdefault("text", "")
                    items.append(it)
    seen, out = set(), []
    for it in items:
        if it["id"] not in seen:
            seen.add(it["id"])
            out.append(it)
    return out


def load_gazetteer():
    path = os.path.join(HERE, "london_places.json")
    if os.path.exists(path):
        with open(path) as f:
            plist, source = json.load(f), "OpenStreetMap place list"
    else:   # fallback for local runs: today's borough and neighbourhood names
        plist = [{"name": n, "kind": "area", "points": [places.BOROUGHS[b]]}
                 for n, b in places.LOOKUP.items()]
        plist += [{"name": b, "kind": "area", "points": [c]} for b, c in places.BOROUGHS.items()]
        source = "borough names only (fallback)"
    try:
        from wordfreq import zipf_frequency
        common = lambda w: zipf_frequency(w, "en")   # noqa: E731
    except ImportError:
        common = None
    return placesfirst.Gazetteer(plist, common), source, len(plist)


def load_embedder():
    import numpy as np
    try:
        from fastembed import TextEmbedding
        model = TextEmbedding("sentence-transformers/all-MiniLM-L6-v2")

        def embed(texts):
            v = np.array(list(model.embed(texts, batch_size=64)), dtype=np.float32)
            return v / np.linalg.norm(v, axis=1, keepdims=True)
        return embed, "all-MiniLM-L6-v2 sentence embeddings"
    except Exception as e:   # no model download possible: hashed word counts, for testing only
        def embed(texts):
            v = np.zeros((len(texts), 4096), dtype=np.float32)
            for i, t in enumerate(texts):
                for w in re.findall(r"[a-z]{3,}", t.lower()):
                    v[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % 4096] += 1
            v += 1e-6
            return v / np.linalg.norm(v, axis=1, keepdims=True)
        return embed, f"hashed word counts (fallback: {type(e).__name__})"


# ---------------------------------------------------------------- old grouping

def old_grouping(items):
    """Today's pipeline.assign, fed in the batches the hourly runs saw (by fetch time)."""
    state = {"stories": {}, "next_id": 0}
    batches = {}
    for it in items:
        batches.setdefault(it.get("fetched") or it["published"], []).append(dict(it))
    for fetched in sorted(batches):
        pipeline.assign(state, batches[fetched], fetched)
    by_id = {it["id"]: it for it in items}
    events = []
    for s in state["stories"].values():
        its = [by_id[c["id"]] for c in s["items"] if c["id"] in by_id]
        events.append({"place": s.get("place") or "(no borough)", "first": s["first"],
                       "last": s["last"], "items": its})
    return events


# ---------------------------------------------------------------- output

def sources(ev):
    """Distinct voices: one per social account, one per distinct headline (the same article
    syndicated to 40 local papers is one voice)."""
    return len(voice_keys(ev["items"]))


def voice_keys(items):
    """Items that repeat the same opening words (syndicated articles, bots that repost a
    headline) are one voice; so is one account posting several times."""
    parent = {}

    def root(k):
        while parent.setdefault(k, k) != k:
            k = parent[k]
        return k
    for i in items:
        keys = [("t", text.title_key(placesfirst.clean_text(i))[:50])]
        if i["kind"] == "social":
            keys.append(("a", i["author"]))
        else:
            keys.append(("t", text.title_key(i.get("title") or "")[:50]))
        for k in keys[1:]:
            parent[root(k)] = root(keys[0])
        root(keys[0])
    return {root(("t", text.title_key(placesfirst.clean_text(i))[:50])) for i in items}


def show_item(it):
    t = (it.get("title") or "")
    body = it.get("text") or ""
    if t and body and not body.startswith(t[:40]):
        t = t + " | " + body
    elif not t:
        t = body
    who = it["outlet"] if it["kind"] == "news" else (it.get("handle") or it["author"])
    return {"kind": it["kind"], "who": who, "text": re.sub(r"\s+", " ", t)[:280], "url": it["url"],
            "t": it["published"][:16].replace("T", " ")}


def summarise(name, events):
    multi = [e for e in events if sources(e) >= 2]
    sizes = Counter(min(sources(e), 6) for e in events)
    return {"grouping": name, "events": len(events), "events_with_2plus_voices": len(multi),
            "largest": max((sources(e) for e in events), default=0),
            "voices_histogram": {("6+" if k == 6 else str(k)): v for k, v in sorted(sizes.items())}}


def top(events, n):
    multi = [e for e in events if sources(e) >= 2]
    multi.sort(key=lambda e: (-sources(e), e["first"]))
    return multi[:n]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--day", required=True, help="one day or several, comma-separated")
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    ap.add_argument("--per-side", type=int, default=25)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    items = load_items(a.data, a.day)
    gaz, gaz_source, gaz_n = load_gazetteer()
    embed, embed_source = load_embedder()

    old = old_grouping(items)
    new, new_stats = placesfirst.group(items, gaz, embed)

    summary = {"day": a.day, "items": len(items),
               "social": sum(i["kind"] == "social" for i in items),
               "news": sum(i["kind"] == "news" for i in items),
               "place_list": f"{gaz_source} ({gaz_n} names)", "similarity": embed_source,
               "new_placed_items": new_stats["placed"], "new_unplaced_items": new_stats["no_place"],
               "old": summarise("today's keyword grouping", old),
               "new": summarise("places-first grouping", new)}

    sample = [("old", e) for e in top(old, a.per_side)] + [("new", e) for e in top(new, a.per_side)]
    random.Random(a.day).shuffle(sample)
    blind, key = [], {}
    for n, (side, e) in enumerate(sample, 1):
        eid = f"E{n:02d}"
        key[eid] = side
        its = sorted(e["items"], key=lambda i: i["published"])
        blind.append({"id": eid, "voices": sources(e), "first": e["first"][:16].replace("T", " "),
                      "items": [show_item(i) for i in its[:8]], "more": max(0, len(its) - 8)})

    with open(os.path.join(a.out, "summary.json"), "w") as f:
        json.dump(summary, f, indent=1)
    with open(os.path.join(a.out, "sample.json"), "w") as f:
        json.dump(blind, f, indent=1, ensure_ascii=False)
    with open(os.path.join(a.out, "key.json"), "w") as f:
        json.dump(key, f, indent=1)
    for side, evs in (("old", old), ("new", new)):
        with open(os.path.join(a.out, f"top_{side}.txt"), "w") as f:
            for e in top(evs, 60):
                f.write(f"== {sources(e)} voices | {e['place']} | {e['first'][:16]}\n")
                for i in sorted(e["items"], key=lambda i: i["published"])[:6]:
                    s = show_item(i)
                    f.write(f"   [{s['kind'][0]}] {s['who'][:20]:20} {s['text'][:150]}\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
