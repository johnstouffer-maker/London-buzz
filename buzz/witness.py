"""Ideas 1, 2 and 6: count independent witnesses, not volume; make trust slow to earn;
compare text with rules (word shingles), never with an AI grader.

A "witness" is a cluster of items that probably share one origin: the same owner group,
near-identical wording (wire copy, press release, copy-paste campaign), or the same author.
Each cluster counts once, weighted by the most trusted member in it."""
import datetime as dt
import re

from . import config, rules

WORD = re.compile(r"[a-z0-9']+")


def shingles(text, n=3):
    w = WORD.findall((text or "").lower())
    if len(w) < n:
        return {" ".join(w)} if w else set()
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def similarity(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))      # overlap: catches a copy embedded in a longer text


def owner_of(outlet):
    o = config.OUTLETS.get(outlet)
    return o["owner"] if o else "domain:" + outlet


class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, i):
        while self.p[i] != i:
            self.p[i] = self.p[self.p[i]]
            i = self.p[i]
        return i

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def clusters(items, now):
    """Group items into independent witnesses. Returns a list of clusters, each a dict with
    members, weight (max trust) and why they were merged."""
    if not items:
        return []
    th = rules.jitter("near_dup", config.NEAR_DUP_THRESHOLD, now)
    uf = _UF(len(items))
    sh = [shingles((i.get("title") or "") + " " + (i.get("text") or "")) for i in items]
    key = {}
    for idx, it in enumerate(items):
        k = ("owner", owner_of(it["outlet"])) if it["kind"] == "news" else ("author", it["author"])
        if k in key:
            uf.union(idx, key[k])
        else:
            key[k] = idx
    copied = set()
    for a in range(len(items)):
        for b in range(a + 1, len(items)):
            if uf.find(a) != uf.find(b) and similarity(sh[a], sh[b]) >= th:
                uf.union(a, b)
                copied.update((a, b))
    groups = {}
    for idx in range(len(items)):
        groups.setdefault(uf.find(idx), []).append(idx)
    out = []
    for members in groups.values():
        its = [items[m] for m in members]
        authors = {i["author"] for i in its}
        out.append({
            "items": its,
            "weight": max(i.get("trust", 0.2) for i in its),
            "authors": len(authors),
            "copied": any(m in copied for m in members),
            # several different accounts posting near-identical text = possible coordination
            "coordinated": len(authors) >= 3 and any(m in copied for m in members) and its[0]["kind"] == "social",
        })
    return out


# ---------------------------------------------------------------- idea 2: trust

def note_source(state, item, now):
    """Remember on which days we have seen a source, so trust can grow with history."""
    src = state.setdefault("sources", {})
    k = item["outlet"] if item["kind"] == "news" else item["author"]
    s = src.setdefault(k, {"first": now, "days": 0, "last_day": ""})
    if s["last_day"] != now[:10]:
        s["days"] += 1
        s["last_day"] = now[:10]
    return s


def trust(state, item, now):
    """0..1. Outlets: a configured outlet starts at 0.5, an unknown domain at 0.15, and both
    grow with the number of days we have seen them. Social accounts: account age on the
    platform sets the start (new accounts near zero), history in our data adds a little."""
    k = item["outlet"] if item["kind"] == "news" else item["author"]
    days = state.get("sources", {}).get(k, {}).get("days", 0)
    hist = min(1.0, days / config.TRUST_HISTORY_DAYS)
    if item["kind"] == "news":
        base = 0.5 if item["outlet"] in config.OUTLETS else 0.15
        return round(base + (1 - base) * 0.5 * hist, 3)
    created = item.get("acct_created")
    age = None
    if created:
        try:
            age = (dt.datetime.fromisoformat(now) - dt.datetime.fromisoformat(created)).days
        except ValueError:
            age = None
    base = 0.15 if age is None else 0.03 if age < 30 else 0.15 if age < 180 else 0.35 if age < 730 else 0.55
    return round(min(1.0, base + 0.3 * hist), 3)
