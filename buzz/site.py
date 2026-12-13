"""Static page: buzz ranking plus one ranking per factuality pillar."""
import html
from collections import Counter

from . import config, pipeline, places, rules

E = html.escape


def build_view(state, ranked, pillars, region, health, base_note, now, alerts, flags=None, settled=0, surprise=None):
    stories = []
    for r in ranked:
        s = state["stories"][r["sid"]]
        news = [i for i in s["items"] if i["kind"] == "news"]
        social = sorted((i for i in s["items"] if i["kind"] == "social"),
                        key=lambda i: (-i.get("eye", i.get("local_score", 0)), i["t"]))
        rec = pipeline.summarize(s)
        checked = sum(o["checked"] for o in rec["outlets"].values())
        conflicts = sum(len(o["conflicts"]) for o in rec["outlets"].values())
        agreement = pipeline.numeric_agreement(rec)
        leans = Counter()
        for o in rec["outlets"]:
            L = pipeline.lean_of(o)
            leans["unlabelled" if L is None else "left" if L < 0 else "right" if L > 0 else "centre"] += 1
        stories.append({
            "id": s["id"], "title": s["title"] or (social[0]["text"][:120] if social else "(untitled)"),
            "buzz": r["buzz"], "signals": r["sig"], "z": {k: round(v, 2) for k, v in r["z"].items()},
            "first": s["first"], "outlets": sorted({pipeline.outlet_name(i["outlet"]) for i in news}),
            "links": [{"outlet": pipeline.outlet_name(i["outlet"]), "title": i["title"], "url": i["url"]}
                      for i in sorted(news, key=lambda i: i["t"], reverse=True)[:6]],
            "place": r.get("place"), "place_z": r.get("place_z"),
            "voices": [{"handle": i.get("handle", ""), "text": i["text"], "url": i["url"],
                        "local": i.get("eye", i.get("local_score", 0)), "photo": bool(i.get("images"))}
                       for i in social[:5]],
            "p1": {"checked": checked, "conflicts": conflicts},
            "p2": {"compared": len(agreement), "disagree": [a for a in agreement if not a["agree"]],
                   "factchecks": s.get("fc") or []},
            "p3_mix": dict(leans),
            "certainty": pipeline.certainty(s, now),
            "phys": s.get("phys"),
            "flags": sorted({f for o in rec["outlets"] for f in (flags or {}).get(o, [])}),
        })
    return {"generated": now, "runs": state.get("runs", 0), "baseline": base_note, "region": region,
            "stories": stories, "pillars": pillars, "health": health, "alerts": alerts,
            "story_count": len(state["stories"]), "flags": flags or {}, "settled_stories": settled,
            "secret_seed": rules.has_secret_seed(), "places": surprise or {}}


CSS = """
body{font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;margin:0;background:#fafaf7;color:#1d1d1b}
main{max-width:1000px;margin:auto;padding:16px}
h1{font-size:22px;margin:8px 0 2px} h2{font-size:18px;margin:28px 0 6px;border-bottom:1px solid #ddd;padding-bottom:4px}
.meta{color:#666;font-size:13px} nav a{margin-right:14px;font-size:14px}
table{border-collapse:collapse;width:100%;font-size:14px} td,th{padding:6px 8px;border-bottom:1px solid #eee;text-align:left;vertical-align:top}
th{font-weight:600;color:#444} .num{text-align:right;font-variant-numeric:tabular-nums}
.story{background:#fff;border:1px solid #e6e6e0;border-radius:8px;padding:10px 12px;margin:10px 0}
.story h3{font-size:16px;margin:0 0 4px} .buzz{float:right;font-weight:700;font-size:18px}
.hot{color:#b3261e} .pill{display:inline-block;font-size:12px;background:#f0efe9;border-radius:10px;padding:1px 8px;margin:2px 4px 2px 0}
.bad{background:#fbe3e1} .good{background:#e3f3e5} details{margin-top:6px} summary{cursor:pointer;color:#555;font-size:13px}
.voice{font-size:13px;border-left:3px solid #ccc;padding-left:8px;margin:6px 0} .note{font-size:13px;color:#555;background:#f3f2ec;padding:8px 10px;border-radius:6px}
.err{color:#b3261e}
"""


def _pill(text, cls=""):
    return f'<span class="pill {cls}">{E(text)}</span>'


def _story(s):
    sig = s["signals"]
    p1 = s["p1"]
    p1t = "no checkable numbers" if not p1["checked"] else (
        f"{p1['conflicts']} possible self-contradiction(s) in {p1['checked']}" if p1["conflicts"] else f"{p1['checked']} checked, consistent")
    p2 = s["p2"]
    if p2["disagree"]:
        p2t, p2c = "numbers differ (provisional, scored after the story settles): " + "; ".join(
            f"{pipeline.outlet_name(d['outlet'])} {d['value']} {d['unit']} vs {d['consensus']:g}" for d in p2["disagree"][:3]), "bad"
    elif p2["compared"]:
        p2t, p2c = f"numbers agree so far ({p2['compared']} checks, provisional)", "good"
    else:
        p2t, p2c = "not enough outlets reporting the same numbers yet", ""
    fcs = "".join(_pill(f"fact-check: {f['publisher']} rated '{f['rating']}'", "bad" if f["falsey"] else "") for f in p2["factchecks"][:3])
    mix = ", ".join(f"{v} {k}" for k, v in sorted(s["p3_mix"].items()))
    links = "".join(f'<li><a href="{E(l["url"])}">{E(l["title"])}</a> <span class="meta">{E(l["outlet"])}</span></li>' for l in s["links"])
    voices = "".join(f'<div class="voice"><a href="{E(v["url"])}">@{E(v["handle"])}</a> '
                     f'<span class="meta">eyewitness {v["local"]:.1f}{" · photo" if v.get("photo") else ""}</span><br>{E(v["text"])}</div>' for v in s["voices"])
    hot = " hot" if s["buzz"] >= config.STORY_ALERT_BUZZ else ""
    c = s["certainty"]
    cert = _pill(c["label"], {"low": "bad", "mid": "", "high": "good"}[c["level"]]) + "".join(_pill(n, "bad" if n.startswith(("photo warning", "possible coordination")) else "") for n in c["notes"])
    ph = s.get("phys")
    phys = _pill("physical check: n/a for this kind of story") if not ph else _pill(
        f"physical check ({ph['category']}): {ph['status']}. {ph['evidence']}",
        "good" if ph["status"] == "matched" else "")
    flg = "".join(_pill("watch: " + f, "bad") for f in s.get("flags", []))
    where = E(s.get("place") or "London (no borough yet)")
    if s.get("place_z") is not None:
        where += f" <span class='meta'>· borough {s['place_z']:+.1f}σ vs its normal</span>"
    return f"""<div class="story" id="{s['id']}"><span class="buzz{hot}">{s['buzz']:+.1f}</span><div class="meta"><b>{where}</b></div><h3>{E(s['title'])}</h3>
<div>{cert}</div>
<div class="meta">Last {config.WINDOW_HOURS}h: {sig['news_witnesses']} independent outlets, {sig['social_witnesses']} independent social voices (trust-weighted {sig['coverage']:.1f} / {sig['social']:.1f}) · spread {sig['spread']} · velocity {sig['velocity']:+.1f} · first seen {s['first'][11:16]} UTC</div>
<div>{phys}{flg}{_pill('P1 ' + p1t, 'bad' if p1['conflicts'] else '')}{_pill('P2 ' + p2t, p2c)}{fcs}{_pill('P3 outlet mix: ' + (mix or 'n/a'))}</div>
<details><summary>{len(s['voices'])} local voices, {len(s['links'])} articles</summary>{voices or '<div class="meta">No local posts matched yet.</div>'}<ul>{links}</ul></details></div>"""


def _xy(lat, lon):
    return 20 + (lon + 0.52) / 0.86 * 760, 20 + (51.70 - lat) / 0.40 * 520


def _map(v):
    """A plain SVG of London: borough rings for surprise, event pins for buzz and confidence."""
    parts = ['<svg viewBox="0 0 800 560" style="width:100%;background:#fff;border:1px solid #e6e6e0;border-radius:8px">']
    for name, (lat, lon) in places.BOROUGHS.items():
        x, y = _xy(lat, lon)
        z = (v.get("places", {}).get(name) or {}).get("z") or 0
        r = 14 + 6 * max(0.0, min(z, 6))
        col = "#b3261e" if z >= config.PLACE_ALERT_Z else "#999"
        parts.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r:.0f}" fill="none" stroke="{col}" stroke-opacity=".5"/>'
                     f'<text x="{x:.0f}" y="{y + r + 10:.0f}" font-size="9" text-anchor="middle" fill="#777">{E(name)}</text>')
    colours = {"high": "#2e7d32", "mid": "#e0a100", "low": "#c62828"}
    unplaced = 0
    for s in v["stories"][:25]:
        if s.get("place") in places.BOROUGHS:
            lat, lon = places.BOROUGHS[s["place"]]
            x, y = _xy(lat, lon)
            h = sum(map(ord, s["id"]))                       # stable small offset so pins don't stack
            x, y = x + (h % 13) - 6, y + (h * 7 % 13) - 6
        else:
            x, y = 770 - (unplaced % 3) * 22, 40 + (unplaced // 3) * 22
            unplaced += 1
        r = 4 + 4 * max(0.0, min(s["buzz"], 8))
        parts.append(f'<a href="#{s["id"]}"><circle cx="{x:.0f}" cy="{y:.0f}" r="{r:.0f}" fill="{colours[s["certainty"]["level"]]}" '
                     f'fill-opacity=".65"><title>{E(s["title"][:100])} ({s["buzz"]:+.1f})</title></circle></a>')
    parts.append('<text x="770" y="24" font-size="9" text-anchor="middle" fill="#777">no borough</text></svg>')
    return "".join(parts)


def _readings(v):
    rows = sorted((v.get("places") or {}).items(), key=lambda kv: -((kv[1].get("z") if kv[1].get("z") is not None else -99)))
    if not rows:
        return "<p class='meta'>No readings yet.</p>"
    body = "".join(f"<tr><td>{E(p)}</td><td class='num'>{r['count']}</td><td class='num'>"
                   f"{'' if r.get('mean') is None else r['mean']}</td><td class='num'>"
                   f"{'' if r.get('z') is None else format(r['z'], '+.1f')}</td><td class='meta'>{E(r['basis'])}</td></tr>"
                   for p, r in rows)
    return ("<table><tr><th>Borough</th><th class='num'>Voices this hour</th><th class='num'>Normal</th>"
            "<th class='num'>Surprise (σ)</th><th>Baseline</th></tr>" + body + "</table>")


def _score(v, hi=None):
    if v is None:
        return "<span class='meta'>thin data</span>"
    return f"<b>{v}</b>" + (f" <span class='meta'>({v}&ndash;{hi})</span>" if hi is not None else "")


def render(v):
    region = v["region"]
    if region and region.get("z") is not None:
        rtxt = (f"London this hour: <b>{region['count']}</b> new items vs a weekly hourly mean of {region['mean']} "
                f"(z = <b class='{'hot' if region['z'] >= config.REGION_ALERT_Z else ''}'>{region['z']:+.1f}</b>).")
    else:
        rtxt = (f"London this hour: <b>{(region or {}).get('count', 0)}</b> new items. The London-wide spike alert "
                f"switches on after {config.MIN_BASELINE_RUNS} hourly runs ({(region or {}).get('runs', 0)} so far).")
    stories = "".join(_story(s) for s in v["stories"]) or "<p class='meta'>No active events yet.</p>"
    london_map = _map(v)
    readings = _readings(v)
    p = v["pillars"]
    fl = v.get("flags", {})

    def name(r):
        f = fl.get(r["outlet"])
        return E(r["name"]) + ("".join(f"<br><span class='err'>watch: {E(x)}</span>" for x in f) if f else "")

    p1 = "".join(f"<tr><td>{name(r)}</td><td class='num'>{_score(r['score'], r.get('hi'))}</td><td class='num'>{r['n']}</td>"
                 f"<td class='num'>{r['bad']}</td><td class='meta'>{'<br>'.join(E(x) for x in r['examples'])}</td></tr>"
                 for r in p["p1"])
    p2 = "".join(f"<tr><td>{name(r)}</td><td class='num'>{_score(r['score'], r.get('hi'))}</td><td class='num'>{r['accurate']}</td>"
                 f"<td class='num'>{r['inaccurate']}</td><td class='num'>{r['early']}</td><td class='num'>{r['false_hits']}</td>"
                 f"<td class='num'>{r['phys_matched']}</td><td class='meta'>{'<br>'.join(E(x) for x in r['examples'])}</td></tr>"
                 for r in p["p2"])
    p3 = "".join(f"<tr><td>{name(r)}</td><td class='num'>{r['lean']:+.1f}</td><td class='num'>{_score(r['score'])}</td>"
                 f"<td class='num'>{r['covered']['left']}/{r['stories']['left']}</td><td class='num'>{r['covered']['neutral']}/{r['stories']['neutral']}</td>"
                 f"<td class='num'>{r['covered']['right']}/{r['stories']['right']}</td><td class='meta'>{E(r['note'])}</td></tr>"
                 for r in p["p3"])
    health = "".join(f"<tr><td>{E(h['source'])}</td><td>{'ok' if h['ok'] else '<span class=err>failed</span>'}</td>"
                     f"<td class='meta'>{h.get('count', '') if h['ok'] else E(h.get('error', ''))}</td></tr>" for h in v["health"])
    alerts = "".join(f"<li>{E(a)}</li>" for a in v["alerts"]) or "<li class='meta'>none this run</li>"
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>London buzz</title><style>{CSS}</style></head><body><main>
<h1>London buzz</h1><div class="meta">Updated {v['generated'][:16].replace('T', ' ')} UTC · run {v['runs']} · {v['story_count']} stories tracked · buzz baseline: {E(v['baseline'])}</div>
<nav><a href="#map">Map</a><a href="#events">Events</a><a href="#readings">Boroughs</a><a href="#p1">Pillar 1</a><a href="#p2">Pillar 2</a><a href="#p3">Pillar 3</a><a href="#health">Sources</a></nav>
<p>{rtxt}</p><div class="meta">Alerts sent this run:</div><ul>{alerts}</ul>

<h2 id="map">London right now</h2>
<p class="note">Each pin is an event: its size is buzz, its colour is confidence (green confirmed, amber partly, red unconfirmed). Grey rings are boroughs, and a ring grows when that borough is louder than its own normal for this hour and day of the week.</p>
{london_map}
<h2 id="events">Events by buzz</h2>
<p class="note">An event is a group of posts and articles about one thing, in one borough, at one time. Buzz is led by local voices: independent accounts, weighted by trust and by eyewitness signs (first person, present tense, a photo, a named place). News coverage confirms, and counts less. Copies and coordinated posts count once. A borough that is unusually loud for this hour lifts its events. Each pill under an event is one factuality pillar, shown separately on purpose.</p>
{stories}
<h2 id="readings">Borough readings</h2>{readings}

<h2 id="p1">Pillar 1: internal consistency</h2>
<p class="note">Does an outlet contradict itself? Three rule-based checks: (a) facts in the headline (counts of dead, injured or arrested, ages, sums of money, percentages, prison terms) looked up in the summary; (b) random full-article audits of outlets picked secretly each day, where every headline fact and quote must appear in the article; (c) silent revisions, where an outlet's own number drops in a later article with no correction or update wording. Score is a cautious lower bound with the plausible range in brackets, so sources with few checks start low.</p>
<table><tr><th>Source</th><th class="num">Score (range)</th><th class="num">Checks</th><th class="num">Problems</th><th>Recent problems</th></tr>{p1 or "<tr><td colspan=5 class=meta>No checkable articles yet.</td></tr>"}</table>

<h2 id="p2">Pillar 2: alignment with known facts</h2>
<p class="note">Accuracy, not agreement. Every number an outlet publishes is locked with a timestamp in a hash-chained ledger (<code>claims/</code> on the data branch). Once a story has been quiet for 48 hours, its settled value is the trust-weighted median of what independent owner groups said in its last {config.SETTLE_WINDOW_HOURS} hours. Each earlier claim is then judged: overstatements, or understatements made after someone already had the right figure, count as misses. Honest early low counts (tolls rise) are not penalised. Repeating a claim that Google Fact Check results rate false counts double. "Physical" counts stories that a physical feed (TfL, Environment Agency, Met Office, USGS) backed up. Settled stories so far: {v.get('settled_stories', 0)}.</p>
<table><tr><th>Source</th><th class="num">Score (range)</th><th class="num">Accurate</th><th class="num">Missed</th><th class="num">Early</th><th class="num">Rated-false</th><th class="num">Physical</th><th>Recent misses</th></tr>{p2 or "<tr><td colspan=8 class=meta>No settled stories with numbers yet. The first ones settle 48 hours after a story goes quiet.</td></tr>"}</table>

<h2 id="p3">Pillar 3: reports facts that cut against its own side</h2>
<p class="note">For each labelled outlet: of the corroborated London stories carried mostly by the <i>other</i> side's independent outlets, what share did it also report, compared with stories carried by its own side? Centre outlets are scored on balance between both. To resist token coverage, a story covered more than 12 hours late counts half, same-owner outlets can't vote on a story's side, and each day a secretly seeded random 80% of stories is used. Needs history: it scores once at least {config.PILLAR3_MIN_STORIES} stories per side have accumulated (stories count after 24 hours, over {config.PILLAR3_LOOKBACK_DAYS} days). Leans are editable starting labels in <code>buzz/config.py</code>.</p>
<table><tr><th>Source</th><th class="num">Lean</th><th class="num">Score</th><th class="num">Left-carried</th><th class="num">Neutral</th><th class="num">Right-carried</th><th>Note</th></tr>{p3}</table>

<h2 id="hardening">How it resists gaming</h2>
<p class="note">Copies, same-owner outlets and near-identical posts count as one witness. New sources and new social accounts start with little weight and earn trust over {config.TRUST_HISTORY_DAYS} days of history. Thresholds shift daily by up to 15% and audits are picked at random from a secret seed ({'set' if v.get('secret_seed') else '<span class=err>not set yet: anyone can recompute today&#39;s values from the public code</span>'}). Sudden jumps in a source's behaviour are flagged "watch". Text is compared with rules (shared word sequences), and no AI grades anything.</p>
<h2 id="health">Sources this run</h2><table>{health}</table>
<p class="meta">Data: <a href="latest.json">latest.json</a></p>
</main></body></html>"""
