"""Grouping into stories, buzz, and the three factuality pillars."""
import datetime as dt
import math
import re
import statistics
from collections import Counter, defaultdict

from . import config, images, places, rules, text, witness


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
         "author": item["author"], "t": t, "title": item["title"][:200], "url": item["url"],
         "trust": item.get("trust", 0.2), "place": item.get("place")}
    if item.get("images"):
        c["images"] = item["images"][:2]
    if item["kind"] == "news":
        c["tkey"] = text.title_key(item["title"])
        c["local"] = item.get("local", False)
        c["claims"] = text.claims(item["title"] + ". " + item["text"])
        checkable, conflicts = text.internal_conflicts(item)
        c["checkable"], c["conflicts"] = checkable, conflicts
        c["text"] = item["text"][:240]                 # kept for near-duplicate detection
        c["update_words"] = bool(text.UPDATE_RE.search(item["title"] + " " + item["text"]))
        if item.get("audit"):
            c["audit"] = item["audit"]
        c["kw"] = sorted(text.keywords(item["title"] + " " + item["text"][:200]))[:40]
    else:
        c["text"] = item["text"][:280]
        c["local_score"] = text.local_score(item)
        c["eye"] = eyewitness(item)
        c["handle"] = item.get("handle", "")
        c["acct_created"] = item.get("acct_created")
    return c


def eyewitness(item):
    """0..1: how much a post looks like it comes from someone there, now. First-hand wording,
    a London place in the text or profile, an attached photo, a borough we could place it in."""
    e = text.local_score(item)
    if item.get("images"):
        e += 0.2
    if item.get("place"):
        e += 0.1
    return round(min(1.0, e), 2)


def event_place(s):
    c = Counter(i.get("place") for i in s["items"] if i.get("place"))
    return c.most_common(1)[0][0] if c else None


# Place names say where, not what: two posts that both mention Hackney are not one story.
PLACE_TOKENS = {"E:" + n.lower() for n in places.LOOKUP} | \
    {text.stem(n) for n in places.LOOKUP if " " not in n}


def topical(f):
    """The words of a feature set that say what happened (place names and the place tag removed)."""
    return {t for t in f if not t.startswith("E:place:") and t not in PLACE_TOKENS}


def item_features(c):
    """Topical features of a stored item (older items did not keep them)."""
    if "f" in c:
        return set(c["f"])
    return topical(text.features({"title": c.get("title") or "", "text": c.get("text") or ""}))


def related(fa, fb):
    """Do two items tell the same story? At least two shared topic words, one of them a name
    (person, group, venue), or three shared topic words."""
    sh = fa & fb
    return len(sh) >= 2 and (any(t.startswith("E:") for t in sh) or len(sh) >= 3)


def assign(state, new_items, now):
    """Group items into events. Place and time only narrow the search: an item joins an event
    only if it shares topic words with the event as a whole AND with at least one item in it,
    so unrelated posts from the same borough stay apart."""
    stories = state["stories"]
    index = defaultdict(set)
    for sid, s in stories.items():
        if hours_between(s["last"], now) <= config.STORY_ACTIVE_HOURS and \
                hours_between(s["first"], now) <= config.STORY_MAX_AGE_HOURS:
            for tok, _ in Counter(s["feat"]).most_common(30):
                index[tok].add(sid)
    for item in sorted(new_items, key=lambda i: i["published"]):
        item["place"] = places.place_for_item(item)
        f = topical(text.features(item))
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
            sp = stories[sid].get("place")
            if item["place"] and sp and sp != item["place"]:
                continue                                  # a different borough is a different event
            top = set(t for t, _ in Counter(stories[sid]["feat"]).most_common(30))
            sh = f & top
            if not related(f, top):
                continue
            if not any(related(f, item_features(i)) for i in stories[sid]["items"][-40:]):
                continue                                  # matches the pile, but no single item in it
            score = len(sh) / len(f)
            if score > best_score:
                best, best_score = sid, score
        threshold = 0.25 if item["kind"] == "social" else 0.3
        c = compact(item, now)
        c["f"] = sorted(f)[:40]
        if best and best_score >= threshold:
            s = stories[best]
        else:
            state["next_id"] += 1
            best = f"s{state['next_id']}"
            s = stories[best] = {"id": best, "first": c["t"], "last": c["t"], "feat": {}, "title": "",
                                 "items": [], "fc": None, "fc_checked": None}
        s["items"].append(c)
        item["_sid"] = best
        s["place"] = event_place(s)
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


def split_unrelated(state):
    """One-off repair for events grouped by the old, looser rule: inside each event, items that
    are not linked by shared topic words (directly or through other items) become their own
    events. The biggest group keeps the event's id, alerts and checks."""
    for sid in list(state["stories"]):
        s = state["stories"][sid]
        items = s["items"]
        if len(items) < 2:
            continue
        feats = [item_features(i) for i in items]
        parent = list(range(len(items)))

        def root(k):
            while parent[k] != k:
                parent[k] = parent[parent[k]]
                k = parent[k]
            return k
        for a in range(len(items)):
            for b in range(a + 1, len(items)):
                if related(feats[a], feats[b]):
                    parent[root(a)] = root(b)
        groups = defaultdict(list)
        for k in range(len(items)):
            groups[root(k)].append(k)
        if len(groups) == 1:
            continue
        ordered = sorted(groups.values(), key=lambda g: (-len(g), g[0]))
        for n, g in enumerate(ordered):
            if n == 0:
                tgt = s
            else:
                state["next_id"] += 1
                nid = f"s{state['next_id']}"
                tgt = state["stories"][nid] = {"id": nid, "title": "", "fc": None, "fc_checked": None}
            tgt["items"] = [items[k] for k in g]
            tgt["feat"] = dict(Counter(t for k in g for t in feats[k]))
            tgt["first"] = min(i["t"] for i in tgt["items"])
            tgt["last"] = max(i["t"] for i in tgt["items"])
            tgt["place"] = event_place(tgt)
            news = [i for i in tgt["items"] if i["kind"] == "news" and i.get("title")]
            tgt["title"] = news[0]["title"] if news else ""


# ---------------------------------------------------------------- buzz

def signals(s, now, start_h, end_h):
    """Buzz inputs for one time window, counted in independent witnesses (idea 1),
    each weighted by how much trust it has earned (idea 2)."""
    lo = (ts(now) - dt.timedelta(hours=start_h)).isoformat()
    hi = (ts(now) - dt.timedelta(hours=end_h)).isoformat()
    win = [i for i in s["items"] if lo < i["t"] <= hi]
    news = [i for i in win if i["kind"] == "news"]
    social = [i for i in win if i["kind"] == "social"]
    nc, sc = witness.clusters(news, now), witness.clusters(social, now)
    origins = {i["origin"] for i in win}
    both = any(i.get("local") for i in news) and any(not i.get("local") for i in news)
    # local voices: each independent voice weighted by trust and by how much it looks like an
    # eyewitness (first person, present tense, photo, placed in a borough)
    local = sum(c["weight"] * (0.5 + max(i.get("eye", 0) for i in c["items"])) for c in sc)
    return {"coverage": round(sum(c["weight"] for c in nc) / 0.6, 3),      # a trusted outlet ~ 1
            "social": round(local / 0.4, 3),                                # an established local eyewitness ~ 1.5
            "spread": len(origins) + (1 if both else 0),
            "news_witnesses": len(nc), "social_witnesses": len(sc),
            "coordinated": sum(c["authors"] for c in sc if c["coordinated"])}


def story_signals(s, now):
    cur = signals(s, now, config.WINDOW_HOURS, 0)
    prev = signals(s, now, 2 * config.WINDOW_HOURS, config.WINDOW_HOURS)
    a, b = cur["news_witnesses"] + cur["social_witnesses"], prev["news_witnesses"] + prev["social_witnesses"]
    cur["velocity"] = round((a - b) / math.sqrt(b + 1), 3)
    return cur


def baseline(snapshots):
    runs = len({r["t"] for r in snapshots})
    if runs < config.MIN_BASELINE_RUNS or len(snapshots) < config.MIN_BASELINE_SAMPLES:
        return dict(config.PRIORS), f"fixed priors until {config.MIN_BASELINE_RUNS} hourly runs exist ({runs} so far)"
    out = {}
    for k in config.BUZZ_WEIGHTS:
        vals = [r[k] for r in snapshots if k in r]
        out[k] = (statistics.fmean(vals), max(statistics.pstdev(vals), 0.5))
    return out, f"{len(snapshots)} story-hours over the last {config.BASELINE_DAYS} days"


def buzz_score(sig, base):
    z = {k: max(-3.0, min(10.0, (sig[k] - base[k][0]) / base[k][1])) for k in config.BUZZ_WEIGHTS}
    return round(sum(config.BUZZ_WEIGHTS[k] * z[k] for k in z), 2), z


def region_spike(volume):
    """London's overall volume (new news + social items per run) vs the past week of runs."""
    if len(volume) < config.MIN_BASELINE_RUNS:
        return {"count": volume[-1][1] if volume else 0, "runs": len(volume), "z": None}
    past = [n for _, n in volume[:-1]]
    mean, sd = statistics.fmean(past), max(statistics.pstdev(past), 3.0)
    return {"count": volume[-1][1], "runs": len(volume), "mean": round(mean, 1),
            "z": round((volume[-1][1] - mean) / sd, 2)}


def certainty(s, now):
    """Idea 7: a plain-language confidence label instead of a bare number."""
    news = [i for i in s["items"] if i["kind"] == "news"]
    social = [i for i in s["items"] if i["kind"] == "social"]
    nc, sc = witness.clusters(news, now), witness.clusters(social, now)
    nw, sw = len(nc), len(sc)
    coord = sum(c["authors"] for c in sc if c["coordinated"])
    copied = sum(len(c["items"]) - 1 for c in nc if c["copied"])
    if nw == 0:
        label, level = f"unconfirmed: no outlets, {sw} independent social voice{'s' if sw != 1 else ''}", "low"
    elif nw == 1:
        label, level = "unconfirmed: 1 independent outlet", "low"
    elif nw == 2:
        label, level = "partly confirmed: 2 independent outlets", "mid"
    else:
        label, level = f"confirmed by {nw} independent outlets", "high"
    notes = []
    if copied:
        notes.append(f"{copied} copied or same-owner article{'s' if copied != 1 else ''} counted once")
    if coord:
        notes.append(f"possible coordination: {coord} accounts posting near-identical text, counted as one")
    img = images.summary(s)
    if img["warn"] and level == "high":
        level = "mid"                     # a recycled or misdated photo lowers confidence
    notes += img["notes"]
    return {"label": label, "level": level, "news_witnesses": nw, "social_witnesses": sw, "notes": notes,
            "photo_warning": img["warn"]}


# ---------------------------------------------------------------- story summaries (feed the pillars)

def summarize(s):
    """Compact per-outlet record of a story, kept in the story log after the story goes quiet."""
    outlets = {}
    for i in sorted((i for i in s["items"] if i["kind"] == "news"), key=lambda i: i["t"]):
        o = outlets.setdefault(i["outlet"], {"n": 0, "checked": 0, "conflicts": [], "final": {}, "tkeys": [],
                                             "claims": [], "first_t": i["t"], "trust": i.get("trust", 0.3),
                                             "owner": witness.owner_of(i["outlet"]), "revisions": [],
                                             "audited": 0, "audit_conflicts": []})
        o["n"] += 1
        if i.get("checkable"):
            o["checked"] += 1
            if i["conflicts"]:
                o["conflicts"].append({"title": i["title"], "url": i["url"], "detail": i["conflicts"]})
        a = i.get("audit")
        if a and a.get("checked"):
            o["audited"] += 1
            if a["conflicts"]:
                o["audit_conflicts"].append({"title": i["title"], "url": i["url"], "detail": a["conflicts"]})
        for unit, nums in (i.get("claims") or {}).items():
            prev = o["final"].get(unit)
            # silent revision: the outlet's own number goes down later with no update wording
            if prev is not None and nums[-1] < prev and not i.get("update_words"):
                o["revisions"].append({"title": i["title"], "unit": unit, "from": prev, "to": nums[-1]})
            o["final"][unit] = nums[-1]
            o["claims"].append([i["t"], unit, nums[-1]])
        if i["tkey"] not in o["tkeys"]:
            o["tkeys"].append(i["tkey"])
    false_hits = Counter()
    for fc in (s.get("fc") or []):
        for o in fc.get("false_hits", []):
            false_hits[o] += 1
    return {"id": s["id"], "first": s["first"], "last": s["last"], "title": s["title"],
            "outlets": outlets, "social_authors": len({i["author"] for i in s["items"] if i["kind"] == "social"}),
            "factchecks": s.get("fc") or [], "false_hits": dict(false_hits), "phys": s.get("phys"),
            "phys_matched": s.get("phys_matched", False)}


def independent_outlets(rec):
    """One outlet per owner group, and none that only ran an earlier outlet's headline."""
    seen_keys, seen_owner, out = set(), set(), []
    for o, d in sorted(rec["outlets"].items(), key=lambda kv: kv[1].get("first_t", "")):
        owner = d.get("owner") or witness.owner_of(o)
        keys = set(d["tkeys"])
        if owner in seen_owner or not (keys - seen_keys):
            seen_keys |= keys
            continue
        out.append(o)
        seen_owner.add(owner)
        seen_keys |= keys
    return out


def settled_accuracy(rec):
    """Idea 4: every number an outlet published was locked with its timestamp. Once the story
    has gone quiet, the settled value is the trust-weighted median of the latest numbers from
    independent owner groups near the end of the story. Each earlier claim is then scored:
      accurate      within tolerance of the settled value
      inaccurate    an overstatement, or an understatement made after an independent outlet
                    already had the settled figure
      early         an understatement before anyone had the full figure (not counted: tolls rise)
    So an outlet is judged on being right, not on agreeing with the crowd at the time."""
    indep = independent_outlets(rec)
    if len(indep) < 2:
        return []
    window_h = config.SETTLE_WINDOW_HOURS
    results = []
    units = {c[1] for o in indep for c in rec["outlets"][o].get("claims", [])}
    for u in units:
        all_claims = [(c[0], o, c[2]) for o in rec["outlets"] for c in rec["outlets"][o].get("claims", []) if c[1] == u]
        if not all_claims:
            continue
        last_t = max(c[0] for c in all_claims)
        late = {}
        for t, o, v in sorted(all_claims):
            if o in indep and hours_between(t, last_t) <= window_h:
                late[o] = v
        if len(late) < 2:
            continue
        settled = weighted_median([(v, rec["outlets"][o].get("trust", 0.3)) for o, v in late.items()])
        tol = max(1, 0.1 * settled)
        first_full = min((t for t, o, v in all_claims if o in indep and abs(v - settled) <= tol), default=None)
        seen = set()
        for t, o, v in sorted(all_claims):
            if (o, v) in seen:
                continue
            seen.add((o, v))
            if abs(v - settled) <= tol:
                verdict = "accurate"
            elif v < settled and (first_full is None or t < first_full):
                verdict = "early"
            else:
                verdict = "inaccurate"
            results.append({"outlet": o, "unit": u, "value": v, "settled": settled, "t": t, "verdict": verdict})
    return results


def weighted_median(pairs):
    pairs = sorted(pairs)
    total = sum(w for _, w in pairs)
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= total / 2:
            return v
    return pairs[-1][0]


def numeric_agreement(rec):
    """Live, provisional view for an active story: does each independent outlet's latest number
    match the others? Shown on the story; NOT used for source scores (those wait for settlement)."""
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
            results.append({"outlet": o, "unit": u, "value": n, "consensus": med,
                            "agree": abs(n - med) <= max(1, 0.15 * med)})
    return results


# ---------------------------------------------------------------- pillar rankings

def lean_of(outlet):
    o = config.OUTLETS.get(outlet)
    return None if not o else o["lean"]


def outlet_name(outlet):
    o = config.OUTLETS.get(outlet)
    if o:
        return o["name"]
    return f"Telegram: {outlet[3:]}" if outlet.startswith("tg:") else outlet


def interval(success, n):
    if n <= 0:
        return None, None
    return round(100 * wilson_lower(success, n)), round(100 * (1 - wilson_lower(n - success, n)))


def pillar_rankings(closed, active, now):
    """closed: summaries of stories that have settled. active: summaries of live stories.
    Pillar 1 uses both (a self-contradiction doesn't need to wait); pillar 2 waits for settlement."""
    p1 = defaultdict(lambda: {"checked": 0, "bad": 0, "examples": []})
    for rec in closed + active:
        for o, d in rec["outlets"].items():
            revs = d.get("revisions", [])
            p1[o]["checked"] += d["checked"] + d.get("audited", 0) + (1 if d.get("claims") and len(d["claims"]) > 1 else 0)
            p1[o]["bad"] += len(d["conflicts"]) + len(d.get("audit_conflicts", [])) + (1 if revs else 0)
            p1[o]["examples"] += [f"{x['title'][:80]} (headline vs summary)" for x in d["conflicts"][:1]]
            p1[o]["examples"] += [f"{x['title'][:80]} (full-article audit)" for x in d.get("audit_conflicts", [])[:1]]
            p1[o]["examples"] += [f"{x['title'][:70]}: {x['unit']} went {x['from']} to {x['to']} with no correction note"
                                  for x in revs[:1]]
    p2 = defaultdict(lambda: {"accurate": 0, "inaccurate": 0, "early": 0, "false_hits": 0, "phys_matched": 0,
                              "examples": []})
    for rec in closed:
        for r in settled_accuracy(rec):
            p2[r["outlet"]][r["verdict"]] += 1
            if r["verdict"] == "inaccurate":
                p2[r["outlet"]]["examples"].append(
                    f"{rec['title'][:70]}: said {r['value']} {r['unit']}, settled at {r['settled']:g}")
        for o, n in rec.get("false_hits", {}).items():
            p2[o]["false_hits"] += n
            p2[o]["examples"].append(f"{rec['title'][:80]}: repeated a claim fact-checkers rated false")
        if rec.get("phys_matched"):
            for o in rec["outlets"]:
                p2[o]["phys_matched"] += 1

    def rank(rows):
        return sorted(rows, key=lambda r: (r["score"] is None, -(r["score"] or 0), -r["n"]))

    r1 = []
    for o, d in p1.items():
        if d["checked"] == 0:
            continue
        lo, hi = interval(d["checked"] - d["bad"], d["checked"])
        r1.append({"outlet": o, "name": outlet_name(o), "n": d["checked"], "bad": d["bad"], "score": lo, "hi": hi,
                   "examples": d["examples"][-3:]})
    r2 = []
    for o, d in p2.items():
        n = d["accurate"] + d["inaccurate"] + 2 * d["false_hits"]
        if n == 0 and not d["phys_matched"]:
            continue
        lo, hi = interval(d["accurate"], n) if n else (None, None)
        r2.append({"outlet": o, "name": outlet_name(o), "n": n, "accurate": d["accurate"],
                   "inaccurate": d["inaccurate"], "early": d["early"], "false_hits": d["false_hits"],
                   "phys_matched": d["phys_matched"], "score": lo, "hi": hi, "examples": d["examples"][-3:]})
    return {"p1": rank(r1), "p2": rank(r2), "p3": pillar3(closed + active, now)}


def pillar3(records, now):
    """Does a source report corroborated stories that the *other* side's outlets are carrying,
    as readily as stories its own side carries? A story's side is the mean lean of the other
    independent labelled outlets covering it (the source itself is left out).
    Hardening: only independent owner groups decide a story's side; coverage counts fully only
    if it came within 12 hours of the first report (late token coverage counts half); and each
    day a secret-seeded random 80% of stories is used, so the exact set can't be targeted."""
    cutoff = (ts(now) - dt.timedelta(days=config.PILLAR3_LOOKBACK_DAYS)).isoformat()
    done = (ts(now) - dt.timedelta(hours=24)).isoformat()
    recs = [r for r in records if cutoff <= r["first"] <= done and rules.sampled("p3", r["id"], now, 0.8)]
    rows = []
    for o, meta in config.OUTLETS.items():
        L = meta["lean"]
        if L is None:
            continue
        sides = {"left": [0, 0.0], "right": [0, 0.0], "neutral": [0, 0.0]}   # [stories, coverage credit]
        for r in recs:
            others = [x for x in independent_outlets(r) if x != o and witness.owner_of(x) != meta["owner"]]
            leans = [lean_of(x) for x in others if lean_of(x) is not None]
            if len(others) < 2 or not leans:
                continue
            m = statistics.fmean(leans)
            side = "left" if m <= -0.34 else "right" if m >= 0.34 else "neutral"
            sides[side][0] += 1
            d = r["outlets"].get(o)
            if d:
                late = hours_between(r["first"], d.get("first_t", r["first"])) > 12
                sides[side][1] += 0.5 if late else 1.0
        rate = {k: (v[1] / v[0] if v[0] else None) for k, v in sides.items()}
        row = {"outlet": o, "name": meta["name"], "lean": L,
               "stories": {k: v[0] for k, v in sides.items()}, "covered": {k: round(v[1], 1) for k, v in sides.items()},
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
            if need >= config.PILLAR3_MIN_STORIES and rate[own]:
                row["score"] = round(100 * min(1.0, rate[opp] / rate[own]))
            row["note"] = f"covers {opp}-carried stories vs {own}-carried"
        if row["score"] is None:
            row["note"] = (f"collecting: {need} of {config.PILLAR3_MIN_STORIES} stories per side so far"
                           if need < config.PILLAR3_MIN_STORIES else
                           "has not covered any of these stories yet" if L == 0 else "no stories covered on its own side yet")
        rows.append(row)
    return sorted(rows, key=lambda r: (r["score"] is None, -(r["score"] or 0)))


def behaviour_flags(state, pillars, now):
    """Idea 5, second half: watch for sudden changes in a source's behaviour. A pillar 3 score
    that jumps 25+ points within a week, or an outlet suddenly publishing 3x its usual London
    volume, gets flagged on the page."""
    flags = {}
    hist = state.setdefault("p3_hist", {})
    for r in pillars["p3"]:
        h = hist.setdefault(r["outlet"], [])
        if r["score"] is not None and (not h or h[-1][0] != now[:10]):
            h.append([now[:10], r["score"]])
        del h[:-14]
        week = [x[1] for x in h[-8:-1]]
        if r["score"] is not None and week and abs(r["score"] - statistics.fmean(week)) >= 25:
            flags.setdefault(r["outlet"], []).append(f"pillar 3 moved {r['score'] - statistics.fmean(week):+.0f} points in a week")
    daily = state.setdefault("daily_items", {})
    for o, days in daily.items():
        for d in sorted(days)[:-21]:
            del days[d]
        past = [n for d, n in days.items() if d < now[:10]]
        today = days.get(now[:10], 0)
        if len(past) >= 7 and today >= 10 and today > 3 * statistics.fmean(past):
            flags.setdefault(o, []).append(f"publishing {today} London items today vs ~{statistics.fmean(past):.0f} usual")
    return flags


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


# ---------------------------------------------------------------- surprise per place

def record_place_counts(state, new_items, now):
    """Per run, how many independent voices (authors or outlets) spoke about each borough.
    Kept for 8 weeks so each borough gets its own hour-of-week baseline."""
    by_place = defaultdict(list)
    recent = (ts(now) - dt.timedelta(hours=2)).isoformat()
    for it in new_items:
        if it.get("place") and it["published"] >= recent:
            by_place[it["place"]].append(it)
    # independent voices: copies, same-owner outlets and coordinated posts count once
    voices = {p: len(witness.clusters([dict(i, kind=i.get("kind", "social"), outlet=i.get("outlet", ""),
                                                   title=i.get("title", ""), text=i.get("text", ""))
                                              for i in its], now))
              for p, its in by_place.items()}
    runs = state.setdefault("place_runs", [])
    counts = state.setdefault("place_counts", {})
    runs.append(now)
    for p in places.BOROUGHS:
        counts.setdefault(p, [0] * (len(runs) - 1)).append(voices.get(p, 0))
    keep = 24 * 7 * 8
    if len(runs) > keep:
        del runs[:-keep]
        for p in counts:
            del counts[p][:-keep]


def place_surprise(state, now):
    """Each borough's latest count against its own normal: same hour of the week if we have 3+
    weeks of it, else the same hour of day over the last 2 weeks, else every hour of the last
    week. The spread is floored (Poisson-like) so a quiet borough going from 0 to 1 isn't a quake."""
    runs = state.get("place_runs", [])
    out = {}
    if len(runs) < 2:
        return out
    t_now = ts(runs[-1])
    how = [(ts(r).weekday() * 24 + ts(r).hour) for r in runs]
    hod = [ts(r).hour for r in runs]
    for p, series in state.get("place_counts", {}).items():
        cur = series[-1]
        past = list(zip(runs[:-1], how[:-1], hod[:-1], series[:-1]))
        same_how = [c for r, w, h, c in past if w == how[-1]]
        same_hod = [c for r, w, h, c in past if h == hod[-1] and (t_now - ts(r)).days < 14]
        week = [c for r, w, h, c in past if (t_now - ts(r)).days < 7]
        if len(same_how) >= 3:
            sample, basis = same_how, "same hour of the week"
        elif len(same_hod) >= 5:
            sample, basis = same_hod, "same hour of day, last 2 weeks"
        elif len(week) >= config.MIN_BASELINE_RUNS:
            sample, basis = week, "all hours, last week"
        else:
            out[p] = {"count": cur, "z": None, "basis": f"warming up ({len(week)} of {config.MIN_BASELINE_RUNS} runs)"}
            continue
        mean = statistics.fmean(sample)
        sd = max(statistics.pstdev(sample), math.sqrt(mean) + 1.0)
        out[p] = {"count": cur, "mean": round(mean, 2), "z": round((cur - mean) / sd, 2), "basis": basis}
    return out
