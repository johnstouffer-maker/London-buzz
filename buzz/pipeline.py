"""Grouping into stories, buzz, and the three factuality pillars."""
import datetime as dt
import math
import re
import statistics
from collections import Counter, defaultdict

from . import config, text


def ts(s):
    return dt.datetime.fromisoformat(s)


def hours_between(a, b):
    return (ts(b) - ts(a)).total_seconds() / 3600


def wilson_lower(success, n, z=1.28):
    """80% lower confidence bound of a proportion: few observations -> low, cautious score."""
    if n <= 0:
        return None
    p = success / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (c - m) / d)


# ---------------------------------------------------------------- grouping

def compact(item, now):
    t = item["published"]
    if t > now:
        t = now
    c = {"id": item["id"], "kind": item["kind"], "origin": item["origin"], "outlet": item["outlet"],
         "author": item["author"], "t": t, "title": item["title"][:200], "url": item["url"]}
    if item["kind"] == "news":
        c["tkey"] = text.title_key(item["title"])
        c["local"] = item.get("local", False)
        c["claims"] = text.claims(item["title"] + ". " + item["text"])
        checkable, conflicts = text.internal_conflicts(item)
        c["checkable"], c["conflicts"] = checkable, conflicts
        c["kw"] = sorted(text.keywords(item["title"] + " " + item["text"][:200]))[:40]
    else:
        c["text"] = item["text"][:280]
        c["local_score"] = text.local_score(item)
        c["handle"] = item.get("handle", "")
    return c


def assign(state, new_items, now):
    stories = state["stories"]
    index = defaultdict(set)
    for sid, s in stories.items():
        if hours_between(s["last"], now) <= config.STORY_ACTIVE_HOURS and \
                hours_between(s["first"], now) <= config.STORY_MAX_AGE_HOURS:
            for tok, _ in Counter(s["feat"]).most_common(30):
                index[tok].add(sid)
    for item in sorted(new_items, key=lambda i: i["published"]):
        f = text.features(item)
        if len(f) < 2:
            continue
        cand = Counter()
        for tok in f:
            for sid in index.get(tok, ()):
                cand[sid] += 1
        best, best_score = None, 0.0
        for sid, shared in cand.items():
            if shared < 2:
                continue
            top = set(t for t, _ in Counter(stories[sid]["feat"]).most_common(30))
            sh = f & top
            if not (any(t.startswith("E:") for t in sh) or len(sh) >= 3):
                continue
            score = len(sh) / len(f)
            if score > best_score:
                best, best_score = sid, score
        threshold = 0.25 if item["kind"] == "social" else 0.3
        c = compact(item, now)
        if best and best_score >= threshold:
            s = stories[best]
        else:
            state["next_id"] += 1
            best = f"s{state['next_id']}"
            s = stories[best] = {"id": best, "first": c["t"], "last": c["t"], "feat": {}, "title": "",
                                 "items": [], "fc": None, "fc_checked": None}
        s["items"].append(c)
        s["last"] = max(s["last"], c["t"])
        s["first"] = min(s["first"], c["t"])
        for tok in f:
            s["feat"][tok] = s["feat"].get(tok, 0) + 1
        if len(s["feat"]) > 120:
            s["feat"] = dict(Counter(s["feat"]).most_common(80))
        if item["kind"] == "news" and not s["title"]:
            s["title"] = item["title"]
        for tok, _ in Counter(s["feat"]).most_common(30):
            index[tok].add(best)


# ---------------------------------------------------------------- buzz

def signals(s, now, start_h, end_h):
    lo = (ts(now) - dt.timedelta(hours=start_h)).isoformat()
    hi = (ts(now) - dt.timedelta(hours=end_h)).isoformat()
    win = [i for i in s["items"] if lo < i["t"] <= hi]
    news = sorted([i for i in win if i["kind"] == "news"], key=lambda i: i["t"])
    by_outlet = defaultdict(list)
    for i in news:
        by_outlet[i["outlet"]].append(i)
    seen, coverage = set(), 0
    for outlet, its in by_outlet.items():       # wire copies / syndication count once
        keys = {i["tkey"] for i in its}
        if keys - seen:
            coverage += 1
        seen |= keys
    social_authors = {i["author"] for i in win if i["kind"] == "social"}
    origins = {i["origin"] for i in win}
    both = any(i.get("local") for i in news) and any(not i.get("local") for i in news)
    return {"coverage": coverage, "social": len(social_authors), "spread": len(origins) + (1 if both else 0)}


def story_signals(s, now):
    cur = signals(s, now, config.WINDOW_HOURS, 0)
    prev = signals(s, now, 2 * config.WINDOW_HOURS, config.WINDOW_HOURS)
    a, b = cur["coverage"] + cur["social"], prev["coverage"] + prev["social"]
    cur["velocity"] = round((a - b) / math.sqrt(b + 1), 3)
    return cur


def baseline(snapshots):
    if len(snapshots) < config.MIN_BASELINE_SAMPLES:
        return dict(config.PRIORS), "priors"
    out = {}
    for k in config.BUZZ_WEIGHTS:
        vals = [r[k] for r in snapshots]
        out[k] = (statistics.fmean(vals), max(statistics.pstdev(vals), 0.5))
    return out, f"{len(snapshots)} story-hours over the last {config.BASELINE_DAYS} days"


def buzz_score(sig, base):
    z = {k: max(-3.0, min(10.0, (sig[k] - base[k][0]) / base[k][1])) for k in config.BUZZ_WEIGHTS}
    return round(sum(config.BUZZ_WEIGHTS[k] * z[k] for k in z), 2), z


def region_spike(timeline):
    """London's overall outlet volume: last full hour vs each hour of the past week (GDELT)."""
    if not timeline:
        return None
    hourly = defaultdict(int)
    for p in timeline:
        if p["t"]:
            hourly[p["t"][:13]] += p["n"]
    hours = sorted(hourly)
    if len(hours) < 30:
        return None
    last, past = hours[-2], [hourly[h] for h in hours[:-2]]   # [-1] is the hour still filling
    mean, sd = statistics.fmean(past), max(statistics.pstdev(past), 1.0)
    return {"hour": last, "count": hourly[last], "mean": round(mean, 1), "z": round((hourly[last] - mean) / sd, 2),
            "series": [[h, hourly[h]] for h in hours[-48:]]}


# ---------------------------------------------------------------- story summaries (feed the pillars)

def summarize(s):
    """Compact per-outlet record of a story, kept in the story log after the story goes quiet."""
    outlets = {}
    for i in sorted((i for i in s["items"] if i["kind"] == "news"), key=lambda i: i["t"]):
        o = outlets.setdefault(i["outlet"], {"n": 0, "checked": 0, "conflicts": [], "final": {}, "tkeys": []})
        o["n"] += 1
        if i.get("checkable"):
            o["checked"] += 1
            if i["conflicts"]:
                o["conflicts"].append({"title": i["title"], "url": i["url"], "detail": i["conflicts"]})
        for unit, nums in (i.get("claims") or {}).items():
            o["final"][unit] = nums[-1]
        if i["tkey"] not in o["tkeys"]:
            o["tkeys"].append(i["tkey"])
    false_hits = Counter()
    for fc in (s.get("fc") or []):
        for o in fc.get("false_hits", []):
            false_hits[o] += 1
    return {"id": s["id"], "first": s["first"], "last": s["last"], "title": s["title"],
            "outlets": outlets, "social_authors": len({i["author"] for i in s["items"] if i["kind"] == "social"}),
            "factchecks": s.get("fc") or [], "false_hits": dict(false_hits)}


def independent_outlets(rec):
    """Outlets that did not just run the same (syndicated) headline as an earlier one."""
    seen, out = set(), []
    for o, d in rec["outlets"].items():
        keys = set(d["tkeys"])
        if keys - seen:
            out.append(o)
        seen |= keys
    return out


def numeric_agreement(rec):
    """Pillar 2a: each outlet's final number for a thing (dead, injured, arrested...) versus the
    median of the other independent outlets that reported the same thing."""
    indep = independent_outlets(rec)
    results = []
    units = {u for o in indep for u in rec["outlets"][o]["final"]}
    for u in units:
        reporters = [o for o in indep if u in rec["outlets"][o]["final"]]
        if len(reporters) < 3:
            continue
        for o in reporters:
            others = [rec["outlets"][x]["final"][u] for x in reporters if x != o]
            med = statistics.median(others)
            n = rec["outlets"][o]["final"][u]
            agree = abs(n - med) <= max(1, 0.15 * med)
            results.append({"outlet": o, "unit": u, "value": n, "consensus": med, "agree": agree})
    return results


# ---------------------------------------------------------------- pillar rankings

def lean_of(outlet):
    o = config.OUTLETS.get(outlet)
    return None if not o else o["lean"]


def outlet_name(outlet):
    o = config.OUTLETS.get(outlet)
    return o["name"] if o else outlet


def pillar_rankings(records, now):
    p1 = defaultdict(lambda: {"checked": 0, "conflicts": 0, "examples": []})
    p2 = defaultdict(lambda: {"agree": 0, "disagree": 0, "false_hits": 0, "examples": []})
    for rec in records:
        for o, d in rec["outlets"].items():
            p1[o]["checked"] += d["checked"]
            p1[o]["conflicts"] += len(d["conflicts"])
            p1[o]["examples"] += d["conflicts"][:2]
        for r in numeric_agreement(rec):
            k = "agree" if r["agree"] else "disagree"
            p2[r["outlet"]][k] += 1
            if not r["agree"]:
                p2[r["outlet"]]["examples"].append(
                    f"{rec['title'][:80]}: said {r['value']} {r['unit']}, others {r['consensus']:g}")
        for o, n in rec.get("false_hits", {}).items():
            p2[o]["false_hits"] += n
            p2[o]["examples"].append(f"{rec['title'][:80]}: repeated a claim fact-checkers rated false")

    def rank(rows):
        return sorted(rows, key=lambda r: (r["score"] is None, -(r["score"] or 0), -r["n"]))

    r1 = rank([{"outlet": o, "name": outlet_name(o), "n": d["checked"], "bad": d["conflicts"],
                "score": None if d["checked"] == 0 else round(100 * wilson_lower(d["checked"] - d["conflicts"], d["checked"])),
                "examples": d["examples"][-3:]} for o, d in p1.items() if d["checked"] > 0])
    r2 = []
    for o, d in p2.items():
        n = d["agree"] + d["disagree"] + d["false_hits"]
        fails = d["disagree"] + 2 * d["false_hits"]
        r2.append({"outlet": o, "name": outlet_name(o), "n": n, "agree": d["agree"], "disagree": d["disagree"],
                   "false_hits": d["false_hits"],
                   "score": round(100 * wilson_lower(max(0, n - fails), n + d["false_hits"])),
                   "examples": d["examples"][-3:]})
    return {"p1": r1, "p2": rank(r2), "p3": pillar3(records, now)}


def pillar3(records, now):
    """Does a source report corroborated stories that the *other* side's outlets are carrying,
    as readily as stories its own side carries? A story's side is the mean lean of the other
    labelled outlets covering it (the source itself is left out, to avoid circularity)."""
    cutoff = (ts(now) - dt.timedelta(days=config.PILLAR3_LOOKBACK_DAYS)).isoformat()
    done = (ts(now) - dt.timedelta(hours=24)).isoformat()
    recs = [r for r in records if r["first"] >= cutoff and r["first"] <= done]
    rows = []
    for o, meta in config.OUTLETS.items():
        L = meta["lean"]
        if L is None:
            continue
        sides = {"left": [0, 0], "right": [0, 0], "neutral": [0, 0]}   # [stories, covered by o]
        for r in recs:
            others = [x for x in independent_outlets(r) if x != o]
            leans = [lean_of(x) for x in others if lean_of(x) is not None]
            if len(others) < 2 or not leans:
                continue
            m = statistics.fmean(leans)
            side = "left" if m <= -0.34 else "right" if m >= 0.34 else "neutral"
            sides[side][0] += 1
            sides[side][1] += 1 if o in r["outlets"] else 0
        rate = {k: (v[1] / v[0] if v[0] else None) for k, v in sides.items()}
        row = {"outlet": o, "name": meta["name"], "lean": L,
               "stories": {k: v[0] for k, v in sides.items()}, "covered": {k: v[1] for k, v in sides.items()},
               "score": None, "note": ""}
        if L == 0:
            a, b = rate["left"], rate["right"]
            need = min(sides["left"][0], sides["right"][0])
            if need >= config.PILLAR3_MIN_STORIES and max(a, b) > 0:
                row["score"] = round(100 * min(a, b) / max(a, b))
            row["note"] = "centre: balance between left- and right-carried stories"
        else:
            own, opp = ("left", "right") if L < 0 else ("right", "left")
            need = min(sides[opp][0], sides[own][0])
            if need >= config.PILLAR3_MIN_STORIES and sides[own][0] and rate[own]:
                row["score"] = round(100 * min(1.0, rate[opp] / rate[own]))
            row["note"] = f"covers {opp}-carried stories vs {own}-carried"
        if row["score"] is None:
            row["note"] = (f"collecting: {need} of {config.PILLAR3_MIN_STORIES} stories per side so far"
                           if need < config.PILLAR3_MIN_STORIES else
                           "has not covered any of these stories yet" if L == 0 else "no stories covered on its own side yet")
        rows.append(row)
    return sorted(rows, key=lambda r: (r["score"] is None, -(r["score"] or 0)))


# ---------------------------------------------------------------- fact checks (pillar 2b)

FALSEY = re.compile(r"\b(false|fake|misleading|incorrect|wrong|fabricated|not true|no evidence|pants on fire|inaccurate|untrue)\b", re.I)
DEBUNK = re.compile(r"\b(fact.?check|debunk|false claim|hoax|misinformation|no evidence|untrue)\b", re.I)


def attach_factchecks(s, results):
    feats = {t for t in s["feat"] if not t.startswith("E:")}
    out = []
    for r in results or []:
        kw = text.keywords(r["claim"])
        if len(kw & feats) < 3:
            continue
        entry = dict(r, falsey=bool(FALSEY.search(r["rating"])), false_hits=[])
        if entry["falsey"]:
            for i in s["items"]:
                if i["kind"] == "news" and len(set(i.get("kw", [])) & kw) >= 3 and not DEBUNK.search(i["title"]):
                    if i["outlet"] not in entry["false_hits"]:
                        entry["false_hits"].append(i["outlet"])
        out.append(entry)
    return out


def factcheck_query(s):
    top = [t for t, _ in Counter(s["feat"]).most_common(12)]
    ents = [t[2:] for t in top if t.startswith("E:")][:3]
    words = [t for t in top if not t.startswith("E:")][:3]
    return " ".join(ents + words)
