"""One hourly run: collect -> group -> score -> write page -> alert.

    python -m buzz.run --data DIR            # live
    python -m buzz.run --data DIR --offline FILE.json --now 2026-12-12T06:00:00+00:00   # tests
"""
import argparse
import datetime as dt
import json
import os
import sys
import urllib.request
from pathlib import Path

from . import config, pipeline, site, sources


def load_json(p, default):
    try:
        return json.loads(Path(p).read_text())
    except (FileNotFoundError, ValueError):
        return default


def append_jsonl(p, rows):
    if not rows:
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        for r in rows:
            f.write(json.dumps(r, separators=(",", ":")) + "\n")


def read_jsonl(paths):
    out = []
    for p in paths:
        if p.exists():
            out += [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    return out


def notify(title, body, click=None, priority="default", tags="newspaper"):
    topic = (os.environ.get("NTFY_TOPIC") or "").strip()
    if not topic:
        print(f"[alert, no NTFY_TOPIC set] {title}: {body}")
        return False
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    h = {"Title": title.encode("ascii", "replace").decode(), "Priority": priority, "Tags": tags}
    if click:
        h["Click"] = click
    try:
        urllib.request.urlopen(urllib.request.Request(f"{server}/{topic}", data=body.encode(), headers=h), timeout=15)
        return True
    except Exception as ex:
        print("ntfy failed:", ex, file=sys.stderr)
        return False


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--offline", help="JSON file with {items, health, timeline} instead of fetching")
    ap.add_argument("--now")
    ap.add_argument("--no-alerts", action="store_true")
    a = ap.parse_args(argv)

    D = Path(a.data)
    now_dt = dt.datetime.fromisoformat(a.now) if a.now else dt.datetime.now(dt.timezone.utc)
    now = now_dt.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()
    day = now[:10]
    state = load_json(D / "state.json", {"seen": {}, "stories": {}, "alerted": {}, "next_id": 0,
                                          "region_alerted": None, "timeline": [], "runs": 0})

    # 1. collect
    if a.offline:
        bundle = load_json(a.offline, {})
        items, health, timeline = bundle.get("items", []), bundle.get("health", []), bundle.get("timeline", [])
    else:
        since = (now_dt - dt.timedelta(hours=2)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        items, health, timeline = sources.collect(now, since)
    if timeline:
        state["timeline"] = timeline

    new = []
    for it in items:
        if it["id"] in state["seen"] or not it.get("url"):
            continue
        state["seen"][it["id"]] = now
        new.append(it)
    append_jsonl(D / "items" / f"{day}-news.jsonl", [i for i in new if i["kind"] == "news"])
    append_jsonl(D / "items" / f"{day}-social.jsonl", [i for i in new if i["kind"] == "social"])

    # 2. group into stories
    pipeline.assign(state, new, now)

    # London's overall volume this hour: new items published in the last 2 hours
    # (so the first run's backlog doesn't count as a spike)
    recent_cut = (now_dt - dt.timedelta(hours=2)).astimezone(dt.timezone.utc).isoformat()
    vol = state.setdefault("volume", [])
    vol.append([now, sum(1 for i in new if i["published"] >= recent_cut)])
    vol_cut = (now_dt - dt.timedelta(days=config.BASELINE_DAYS)).isoformat()
    state["volume"] = [v for v in vol if v[0] >= vol_cut]

    # 3. buzz
    snap_files = [D / "snapshots" / f"{(now_dt - dt.timedelta(days=d)).date()}.jsonl" for d in range(config.BASELINE_DAYS)]
    base, base_note = pipeline.baseline(read_jsonl(snap_files))
    ranked, snaps = [], []
    for sid, s in state["stories"].items():
        if pipeline.hours_between(s["last"], now) > config.STORY_ACTIVE_HOURS:
            continue
        sig = pipeline.story_signals(s, now)
        if sig["coverage"] + sig["social"] == 0:
            continue
        news_outlets = {i["outlet"] for i in s["items"] if i["kind"] == "news"}
        authors = {i["author"] for i in s["items"] if i["kind"] == "social"}
        if not news_outlets and len(authors) < 3:
            continue                       # lone social chatter is not a story yet
        snaps.append(dict(sig, t=now, sid=sid))
        score, z = pipeline.buzz_score(sig, base)
        ranked.append({"sid": sid, "buzz": score, "sig": sig, "z": z})
    ranked.sort(key=lambda r: -r["buzz"])
    append_jsonl(D / "snapshots" / f"{day}.jsonl", snaps)

    # 4. fact checks for the top stories (pillar 2b), at most every 6 hours per story
    if os.environ.get("FACTCHECK_API_KEY"):
        for r in ranked[:8]:
            s = state["stories"][r["sid"]]
            if s.get("fc_checked") and pipeline.hours_between(s["fc_checked"], now) < 6:
                continue
            res = sources.search_factchecks(pipeline.factcheck_query(s))
            if res is not None:
                s["fc"], s["fc_checked"] = pipeline.attach_factchecks(s, res), now
        health.append({"source": "Google Fact Check API", "ok": True, "count": sum(len(state["stories"][r["sid"]].get("fc") or []) for r in ranked[:8])})
    else:
        health.append({"source": "Google Fact Check API", "ok": False, "error": "no key yet (FACTCHECK_API_KEY)"})

    # 5. retire quiet stories into the monthly story log; prune state
    log_dir = D / "story_log"
    for sid in list(state["stories"]):
        s = state["stories"][sid]
        quiet = pipeline.hours_between(s["last"], now)
        if quiet > config.STORY_ACTIVE_HOURS:
            news = [i for i in s["items"] if i["kind"] == "news"]
            if news:
                append_jsonl(log_dir / f"{s['last'][:7]}.jsonl", [pipeline.summarize(s)])
            del state["stories"][sid]
        elif quiet > 6 and len(s["items"]) == 1:
            del state["stories"][sid]          # one-off item that never grew into a story
        else:
            cut = (now_dt - dt.timedelta(hours=config.SOCIAL_KEEP_HOURS)).isoformat()
            s["items"] = [i for i in s["items"] if i["kind"] == "news" or i["t"] >= cut]
    seen_cut = (now_dt - dt.timedelta(days=8)).isoformat()
    state["seen"] = {k: v for k, v in state["seen"].items() if v >= seen_cut}
    raw_cut = str((now_dt - dt.timedelta(days=config.RAW_SOCIAL_KEEP_DAYS)).date())
    for p in (D / "items").glob("*-social.jsonl"):
        if p.name[:10] < raw_cut:
            p.unlink()

    # 6. factuality pillars, recomputed from scratch each run (closed + active stories)
    months = {(now_dt - dt.timedelta(days=d)).strftime("%Y-%m") for d in range(0, config.PILLAR3_LOOKBACK_DAYS + 1, 7)}
    months.add(now[:7])
    records = read_jsonl([log_dir / f"{m}.jsonl" for m in sorted(months)])
    records += [pipeline.summarize(s) for s in state["stories"].values() if any(i["kind"] == "news" for i in s["items"])]
    pillars = pipeline.pillar_rankings(records, now)
    region = pipeline.region_spike(state["volume"])

    # 7. alerts
    page_url = os.environ.get("PAGE_URL", "")
    alerts = []
    if not a.no_alerts:
        if region and region["z"] is not None and region["z"] >= config.REGION_ALERT_Z and (
                not state["region_alerted"] or pipeline.hours_between(state["region_alerted"], now) >= 6):
            alerts.append(("London is spiking", f"{region['count']} new items this hour vs ~{region['mean']:.0f} normal (z={region['z']})", "high"))
            state["region_alerted"] = now
        for r in ranked:
            if len(alerts) >= config.MAX_ALERTS_PER_RUN:
                break
            if r["buzz"] >= config.STORY_ALERT_BUZZ and r["sig"]["coverage"] >= config.STORY_ALERT_MIN_OUTLETS \
                    and r["sid"] not in state["alerted"]:
                s = state["stories"][r["sid"]]
                alerts.append((f"Buzz {r['buzz']}: {s['title'][:90]}",
                               f"{r['sig']['coverage']} outlets, {r['sig']['social']} social voices in {config.WINDOW_HOURS}h", "default"))
                state["alerted"][r["sid"]] = now
        state["alerted"] = {k: v for k, v in state["alerted"].items() if k in state["stories"]}
        if os.environ.get("TEST_ALERT") == "true":
            notify("London buzz test alert", "Alerts are working. Top story now: "
                   + (state["stories"][ranked[0]["sid"]]["title"][:100] if ranked else "none"), page_url or None)
        for title, body, prio in alerts:
            notify(title, body, page_url or None, prio)

    # 8. page
    state["runs"] = state.get("runs", 0) + 1
    out = D / "docs"
    out.mkdir(parents=True, exist_ok=True)
    view = site.build_view(state, ranked[:30], pillars, region, health, base_note, now, [t for t, _, _ in alerts])
    (out / "latest.json").write_text(json.dumps(view, indent=1))
    (out / "index.html").write_text(site.render(view))
    (D / "state.json").write_text(json.dumps(state, separators=(",", ":")))
    print(f"{now}: {len(items)} fetched, {len(new)} new, {len(ranked)} ranked stories, "
          f"{len(alerts)} alerts, baseline={base_note}")
    for h in health:
        if not h["ok"]:
            if "FACTCHECK" not in str(h.get("error")): print("  source problem:", h["source"], "-", h.get("error"))


if __name__ == "__main__":
    main()
