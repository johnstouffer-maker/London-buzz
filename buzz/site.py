"""Static page: buzz ranking plus one ranking per factuality pillar."""
import html
from collections import Counter

from . import config, pipeline

E = html.escape


def build_view(state, ranked, pillars, region, health, base_note, now, alerts):
    stories = []
    for r in ranked:
        s = state["stories"][r["sid"]]
        news = [i for i in s["items"] if i["kind"] == "news"]
        social = sorted((i for i in s["items"] if i["kind"] == "social"),
                        key=lambda i: (-i.get("local_score", 0), i["t"]), reverse=False)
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
            "voices": [{"handle": i.get("handle", ""), "text": i["text"], "url": i["url"], "local": i.get("local_score", 0)}
                       for i in social[:5]],
            "p1": {"checked": checked, "conflicts": conflicts},
            "p2": {"compared": len(agreement), "disagree": [a for a in agreement if not a["agree"]],
                   "factchecks": s.get("fc") or []},
            "p3_mix": dict(leans),
        })
    return {"generated": now, "runs": state.get("runs", 0), "baseline": base_note, "region": region,
            "stories": stories, "pillars": pillars, "health": health, "alerts": alerts,
            "story_count": len(state["stories"])}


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
        p2t, p2c = "numbers disputed: " + "; ".join(
            f"{pipeline.outlet_name(d['outlet'])} {d['value']} {d['unit']} vs {d['consensus']:g}" for d in p2["disagree"][:3]), "bad"
    elif p2["compared"]:
        p2t, p2c = f"numbers agree across outlets ({p2['compared']} checks)", "good"
    else:
        p2t, p2c = "not enough outlets reporting the same numbers yet", ""
    fcs = "".join(_pill(f"fact-check: {f['publisher']} rated '{f['rating']}'", "bad" if f["falsey"] else "") for f in p2["factchecks"][:3])
    mix = ", ".join(f"{v} {k}" for k, v in sorted(s["p3_mix"].items()))
    links = "".join(f'<li><a href="{E(l["url"])}">{E(l["title"])}</a> <span class="meta">{E(l["outlet"])}</span></li>' for l in s["links"])
    voices = "".join(f'<div class="voice"><a href="{E(v["url"])}">@{E(v["handle"])}</a> '
                     f'<span class="meta">local {v["local"]:.1f}</span><br>{E(v["text"])}</div>' for v in s["voices"])
    hot = " hot" if s["buzz"] >= config.STORY_ALERT_BUZZ else ""
    return f"""<div class="story"><span class="buzz{hot}">{s['buzz']:+.1f}</span><h3>{E(s['title'])}</h3>
<div class="meta">{sig['coverage']} outlets · {sig['social']} social voices · spread {sig['spread']} · velocity {sig['velocity']:+.1f} (last {config.WINDOW_HOURS}h) · first seen {s['first'][11:16]} UTC</div>
<div>{_pill('P1 ' + p1t, 'bad' if p1['conflicts'] else '')}{_pill('P2 ' + p2t, p2c)}{fcs}{_pill('P3 outlet mix: ' + (mix or 'n/a'))}</div>
<details><summary>{len(s['links'])} articles, {len(s['voices'])} local voices</summary><ul>{links}</ul>{voices or '<div class="meta">No social posts matched yet.</div>'}</details></div>"""


def _score(v):
    return "<span class='meta'>thin data</span>" if v is None else f"<b>{v}</b>"


def render(v):
    region = v["region"]
    if region and region.get("z") is not None:
        rtxt = (f"London this hour: <b>{region['count']}</b> new items vs a weekly hourly mean of {region['mean']} "
                f"(z = <b class='{'hot' if region['z'] >= config.REGION_ALERT_Z else ''}'>{region['z']:+.1f}</b>).")
    else:
        rtxt = (f"London this hour: <b>{(region or {}).get('count', 0)}</b> new items. The London-wide spike alert "
                f"switches on after {config.MIN_BASELINE_RUNS} hourly runs ({(region or {}).get('runs', 0)} so far).")
    stories = "".join(_story(s) for s in v["stories"]) or "<p class='meta'>No active stories yet.</p>"
    p = v["pillars"]
    p1 = "".join(f"<tr><td>{E(r['name'])}</td><td class='num'>{_score(r['score'])}</td><td class='num'>{r['n']}</td>"
                 f"<td class='num'>{r['bad']}</td><td class='meta'>{'<br>'.join(E(x['title'][:90]) for x in r['examples'])}</td></tr>"
                 for r in p["p1"])
    p2 = "".join(f"<tr><td>{E(r['name'])}</td><td class='num'>{_score(r['score'])}</td><td class='num'>{r['agree']}</td>"
                 f"<td class='num'>{r['disagree']}</td><td class='num'>{r['false_hits']}</td><td class='meta'>{'<br>'.join(E(x) for x in r['examples'])}</td></tr>"
                 for r in p["p2"])
    p3 = "".join(f"<tr><td>{E(r['name'])}</td><td class='num'>{r['lean']:+.1f}</td><td class='num'>{_score(r['score'])}</td>"
                 f"<td class='num'>{r['covered']['left']}/{r['stories']['left']}</td><td class='num'>{r['covered']['neutral']}/{r['stories']['neutral']}</td>"
                 f"<td class='num'>{r['covered']['right']}/{r['stories']['right']}</td><td class='meta'>{E(r['note'])}</td></tr>"
                 for r in p["p3"])
    health = "".join(f"<tr><td>{E(h['source'])}</td><td>{'ok' if h['ok'] else '<span class=err>failed</span>'}</td>"
                     f"<td class='meta'>{h.get('count', '') if h['ok'] else E(h.get('error', ''))}</td></tr>" for h in v["health"])
    alerts = "".join(f"<li>{E(a)}</li>" for a in v["alerts"]) or "<li class='meta'>none this run</li>"
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>London buzz</title><style>{CSS}</style></head><body><main>
<h1>London buzz</h1><div class="meta">Updated {v['generated'][:16].replace('T', ' ')} UTC · run {v['runs']} · {v['story_count']} stories tracked · buzz baseline: {E(v['baseline'])}</div>
<nav><a href="#stories">Stories</a><a href="#p1">Pillar 1</a><a href="#p2">Pillar 2</a><a href="#p3">Pillar 3</a><a href="#health">Sources</a></nav>
<p>{rtxt}</p><div class="meta">Alerts sent this run:</div><ul>{alerts}</ul>

<h2 id="stories">Stories by buzz</h2>
<p class="note">Buzz is a weighted z-score of outlets (wire copies counted once), distinct social voices, spread and velocity over the last {config.WINDOW_HOURS} hours, against a {config.BASELINE_DAYS}-day baseline. Each pill under a story is one factuality pillar, shown separately on purpose.</p>
{stories}

<h2 id="p1">Pillar 1: internal consistency</h2>
<p class="note">Does an article contradict itself? Rule-based: the headline's numbers (dead, injured, arrested, evacuated...) are compared with the summary's for the same thing; wording that signals an update ("toll rose to") is not a conflict. Feeds only give headline + summary, so this checks little per article for now. Score is a cautious lower bound, so sources with few checks start low.</p>
<table><tr><th>Source</th><th class="num">Score</th><th class="num">Checked</th><th class="num">Conflicts</th><th>Recent conflicts</th></tr>{p1 or "<tr><td colspan=5 class=meta>No checkable articles yet.</td></tr>"}</table>

<h2 id="p2">Pillar 2: alignment with known facts</h2>
<p class="note">(a) Each outlet's final number for a story (e.g. people injured) against the median of at least two other independent outlets. (b) Claims matched to Google Fact Check (ClaimReview) results; repeating a claim rated false counts double. No AI decides what is true.</p>
<table><tr><th>Source</th><th class="num">Score</th><th class="num">Agree</th><th class="num">Disagree</th><th class="num">Rated-false repeats</th><th>Recent misses</th></tr>{p2 or "<tr><td colspan=6 class=meta>No overlapping numeric claims yet.</td></tr>"}</table>

<h2 id="p3">Pillar 3: reports facts that cut against its own side</h2>
<p class="note">For each labelled outlet: of the corroborated London stories carried mostly by the <i>other</i> side's outlets, what share did it also report, compared with stories carried by its own side? Centre outlets are scored on balance between both. Needs history: it scores once at least {config.PILLAR3_MIN_STORIES} stories per side have accumulated (stories count after 24 hours, over {config.PILLAR3_LOOKBACK_DAYS} days). Leans are editable starting labels in <code>buzz/config.py</code>.</p>
<table><tr><th>Source</th><th class="num">Lean</th><th class="num">Score</th><th class="num">Left-carried</th><th class="num">Neutral</th><th class="num">Right-carried</th><th>Note</th></tr>{p3}</table>

<h2 id="health">Sources this run</h2><table>{health}</table>
<p class="meta">Data: <a href="latest.json">latest.json</a></p>
</main></body></html>"""
