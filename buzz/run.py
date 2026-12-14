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

import hashlib

from . import config, images, physical, pipeline, places, rules, site, sources, text, witness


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

    # re-run pillar 1 on stored articles when its rules change (P1_VERSION in text.py)
    if state.get("p1_version") != text.P1_VERSION:
        raw = {r["id"]: r for r in read_jsonl(sorted((D / "items").glob("*-news.jsonl"))[-4:])}
        for st in state["stories"].values():
            for i in st["items"]:
                body = (raw.get(i["id"]) or {}).get("text") or i.get("text")
                if i["kind"] == "news" and body:
                    i["text"] = body[:240]
                    i["checkable"], i["conflicts"] = text.internal_conflicts({"title": i["title"], "text": body})
        state["p1_version"] = text.P1_VERSION

    # when the mix of sources changes, old volume baselines no longer compare: start them again
    if state.get("sources_version") != config.SOURCES_VERSION:
        state["volume"] = []
        for f in (D / "snapshots").glob("*.jsonl"):
            f.unlink()
        state["sources_version"] = config.SOURCES_VERSION

    # events rework: give stored items a borough so existing events land on the map
    if not state.get("placed_v1"):
        for st in state["stories"].values():
            for i in st["items"]:
                if not i.get("place"):
                    i["place"] = places.place_of((i.get("title") or "") + " " + (i.get("text") or ""))
            st["place"] = pipeline.event_place(st)
        state["placed_v1"] = True

    # stricter grouping: split events that the old rule glued together by place alone
    if not state.get("split_v1"):
        pipeline.split_unrelated(state)
        state["split_v1"] = True

    # 1. collect
    if a.offline:
        bundle = load_json(a.offline, {})
        items, health, timeline = bundle.get("items", []), bundle.get("health", []), bundle.get("timeline", [])
        phys_signals, phys_health = bundle.get("physical", []), bundle.get("physical_health", [])
        articles = bundle.get("articles", {})
        image_bytes = {k: bytes.fromhex(v) for k, v in bundle.get("images", {}).items()}
        get_image = lambda url: image_bytes[url]  # noqa: E731
        get_article = lambda url: articles.get(url, "")  # noqa: E731
    else:
        since = (now_dt - dt.timedelta(hours=2)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        items, health, timeline, state["gdelt_cursor"] = sources.collect(now, since, state.get("gdelt_cursor"))
        phys_signals, phys_health = physical.fetch(now)
        get_article = sources.fetch_article_text
        get_image = None
    health += phys_health
    if timeline:
        state["timeline"] = timeline

    new = []
    for it in items:
        if it["id"] in state["seen"] or not it.get("url"):
            continue
        state["seen"][it["id"]] = now
        new.append(it)

    # ideas 1-2: remember each source's history and give every new item a trust weight
    for it in new:
        witness.note_source(state, it, now)
        it["trust"] = witness.trust(state, it, now)
        if it["kind"] == "news":
            dd = state.setdefault("daily_items", {}).setdefault(it["outlet"], {})
            dd[day] = dd.get(day, 0) + 1

    # idea 5: random full-article audits of outlets picked secretly each day (pillar 1)
    recent = (now_dt - dt.timedelta(hours=24)).astimezone(dt.timezone.utc).isoformat()
    # today's secretly picked outlets go first; any other recent article fills the remaining slots
    cands = [i for i in new if i["kind"] == "news" and i["published"] >= recent and i.get("title")]
    cands.sort(key=lambda i: (not rules.sampled("audit", i["outlet"], now, config.AUDIT_OUTLET_FRACTION),
                              rules.unit("audit-pick", i["id"], now)))
    audited, tried = 0, 0
    for it in cands[:config.AUDITS_PER_RUN]:
        tried += 1
        try:
            body = get_article(it["url"])
        except Exception:
            body = ""
        if len(body) > 200:
            checkable, conflicts = text.internal_conflicts({"title": it["title"], "text": body}, full_article=True)
            it["audit"] = {"checked": checkable, "conflicts": conflicts}
            audited += 1
    health.append({"source": "Random full-article audits", "ok": True, "count": f"{audited} of {tried} articles readable"})
    append_jsonl(D / "items" / f"{day}-news.jsonl", [i for i in new if i["kind"] == "news"])
    append_jsonl(D / "items" / f"{day}-social.jsonl", [i for i in new if i["kind"] == "social"])

    # 2. group into stories
    pipeline.assign(state, new, now)
    pipeline.record_place_counts(state, new, now)
    surprise = pipeline.place_surprise(state, now)

    # idea 4: lock every numeric claim with its timestamp in an append-only, hash-chained ledger
    rows, head = [], state.get("ledger_head", "")
    for it in new:
        if it["kind"] != "news" or not it.get("_sid"):
            continue
        for unit, nums in text.claims(it["title"] + ". " + it["text"]).items():
            row = {"t": it["published"], "locked": now, "item": it["id"], "outlet": it["outlet"],
                   "story": it["_sid"], "unit": unit, "value": nums[-1], "url": it["url"], "prev": head}
            head = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()[:16]
            row["hash"] = head
            rows.append(row)
    append_jsonl(D / "claims" / f"{now[:7]}.jsonl", rows)
    state["ledger_head"] = head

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
        if sig["news_witnesses"] + sig["social_witnesses"] == 0:
            continue
        news_outlets = {i["outlet"] for i in s["items"] if i["kind"] == "news"}
        authors = {i["author"] for i in s["items"] if i["kind"] == "social"}
        if not news_outlets and len(authors) < 3:
            continue                       # lone social chatter is not a story yet
        snaps.append(dict(sig, t=now, sid=sid))
        score, z = pipeline.buzz_score(sig, base)
        place = s.get("place")
        pz = (surprise.get(place) or {}).get("z") if place else None
        # an event in a borough that is unusually loud for this hour gets a lift
        score = round(score + 0.5 * max(0.0, pz or 0.0), 2)
        ranked.append({"sid": sid, "buzz": score, "sig": sig, "z": z, "place": place, "place_z": pz})
    ranked.sort(key=lambda r: -r["buzz"])
    append_jsonl(D / "snapshots" / f"{day}.jsonl", snaps)

    # photo provenance for the top stories (content credentials, recycled photos, EXIF)
    health.append(images.run_checks(state, [r["sid"] for r in ranked[:10]], now, get_image))

    # idea 3: check active stories against physical feeds
    feeds_ok = {h["source"]: h["ok"] for h in phys_health}
    for r in ranked[:40]:
        s = state["stories"][r["sid"]]
        story_text = " ".join([s["title"]] + [i["title"] or i.get("text", "")[:200] for i in s["items"]][-12:])
        s["phys"] = physical.check(story_text, phys_signals, feeds_ok, s.get("place"))
        if s["phys"] and s["phys"]["status"] == "matched":
            s["phys_matched"] = True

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
    closed = read_jsonl([log_dir / f"{m}.jsonl" for m in sorted(months)])
    active = [pipeline.summarize(s) for s in state["stories"].values() if any(i["kind"] == "news" for i in s["items"])]
    pillars = pipeline.pillar_rankings(closed, active, now)
    flags = pipeline.behaviour_flags(state, pillars, now)
    region = pipeline.region_spike(state["volume"])

    # 7. alerts
    page_url = os.environ.get("PAGE_URL", "")
    alerts = []
    if not a.no_alerts:
        if region and region["z"] is not None and region["z"] >= config.REGION_ALERT_Z and (
                not state["region_alerted"] or pipeline.hours_between(state["region_alerted"], now) >= 6):
            alerts.append(("London is spiking", f"{region['count']} new items this hour vs ~{region['mean']:.0f} normal (z={region['z']})", "high"))
            state["region_alerted"] = now
        pa = state.setdefault("place_alerted", {})
        for p, r in sorted(surprise.items(), key=lambda kv: -(kv[1].get("z") or 0)):
            if len(alerts) >= config.MAX_ALERTS_PER_RUN:
                break
            if r.get("z") is not None and r["z"] >= rules.jitter("place_alert", config.PLACE_ALERT_Z, now) \
                    and r["count"] >= config.PLACE_ALERT_MIN_VOICES \
                    and (p not in pa or pipeline.hours_between(pa[p], now) >= 6):
                alerts.append((f"{p} is unusually loud",
                               f"{r['count']} independent voices this hour vs ~{r['mean']:.1f} normal ({r['basis']})", "high"))
                pa[p] = now
        for r in ranked:
            if len(alerts) >= config.MAX_ALERTS_PER_RUN:
                break
            if r["buzz"] >= rules.jitter("story_alert", config.STORY_ALERT_BUZZ, now) \
                    and r["sig"]["news_witnesses"] >= config.STORY_ALERT_MIN_OUTLETS \
                    and r["sid"] not in state["alerted"]:
                s = state["stories"][r["sid"]]
                alerts.append((f"{r['place'] or 'London'}: {s['title'][:90]}",
                               f"{r['sig']['news_witnesses']} independent outlets, {r['sig']['social_witnesses']} independent social voices in {config.WINDOW_HOURS}h", "default"))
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
    view = site.build_view(state, ranked[:30], pillars, region, health, base_note, now, [t for t, _, _ in alerts],
                           flags, len(closed), surprise)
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
