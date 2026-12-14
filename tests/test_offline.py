"""Offline tests: no network. Run with  python -m unittest discover -s tests -t .  """
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from buzz import physical, pipeline, rules, run, text, witness

POOL = ("Aldgate Barbican Cheapside Dulwich Eltham Finchley Gunnersbury Highgate Ickenham Kidbrooke "
        "Leyton Mortlake Northolt Osterley Pimlico Queensway Ruislip Sydenham Tooting Uxbridge Vauxhall "
        "Wapping Yiewsley Acton Balham Charlton Deptford Edgware Feltham Greenford Hanwell Ilford Kennington "
        "Lewisham Morden Neasden Orpington Perivale Rotherhithe Southall Teddington Upminster Victoria").split()
SUMMARIES = ["{N} people died as flames tore through a block of flats in east London.",
             "Firefighters battled the blaze overnight; {n} residents are confirmed dead.",
             "{N} people were killed, London Fire Brigade said, with dozens evacuated.",
             "Emergency crews found {n} dead after the fire spread across several floors.",
             "Police said {n} people died and an investigation into the cause has begun.",
             "Neighbours described screams as smoke filled the stairwell. {N} people died.",
             "The fire, which broke out after midnight, left {n} dead according to officials.",
             "{N} dead in what the mayor called a devastating night for Hackney.",
             "Residents were evacuated from the tower where {n} people lost their lives."]
T0 = dt.datetime(2026, 12, 10, 0, 0, tzinfo=dt.timezone.utc)


def iso(d):
    return d.replace(microsecond=0).isoformat()


def news(outlet, title, summary, t, local=False, origin="rss"):
    url = f"https://{outlet}.example/{abs(hash((outlet, title, iso(t))))}"
    return {"id": text.title_key(outlet + title + url)[:40] + str(abs(hash(url)))[:6], "kind": "news",
            "origin": origin, "outlet": outlet, "author": outlet, "url": url, "title": title,
            "text": summary, "published": iso(t), "fetched": iso(t), "local": local}


def post(author, body, t, handle=None):
    return {"id": "p" + str(abs(hash((author, body))))[:12], "kind": "social", "origin": "bluesky",
            "outlet": "bluesky", "author": author, "url": "https://bsky.app/x", "title": "", "text": body,
            "published": iso(t), "fetched": iso(t), "local": False, "handle": handle or author}


class ClaimsTest(unittest.TestCase):
    def test_numbers(self):
        c = text.claims("Three people killed and 12 injured after crash in Hackney")
        self.assertEqual(c["dead"], [3])
        self.assertEqual(c["injured"], [12])
        self.assertEqual(text.claims("The death toll rose to 7")["dead"], [7])
        self.assertEqual(text.claims("Man, 24, arrested after attempted abduction"), {})
        self.assertEqual(text.claims("A man in his 40s was arrested"), {})
        self.assertEqual(text.claims("Two men arrested after Mile End shooting")["arrested"], [2])

    def test_internal_conflict(self):
        bad = {"title": "Two dead in Croydon tram crash", "text": "Four people were killed when a tram derailed."}
        ok = {"title": "Two dead in Croydon tram crash", "text": "Two people were killed when a tram derailed."}
        upd = {"title": "Two dead in Croydon tram crash", "text": "The death toll has now risen to four."}
        self.assertTrue(text.internal_conflicts(bad)[1])
        self.assertFalse(text.internal_conflicts(ok)[1])
        self.assertFalse(text.internal_conflicts(upd)[1])
        age = {"title": "Man, 24, arrested over Streatham attempted kidnapping", "text": "A 25-year-old man was held."}
        self.assertEqual(text.internal_conflicts(age), (False, []))                 # summary: support only
        self.assertEqual(text.internal_conflicts(age, full_article=True)[1][0]["unit"], "age")
        ok_age = {"title": "Man, 24, arrested", "text": "Police arrested a 24-year-old man on Friday."}
        self.assertEqual(text.internal_conflicts(ok_age), (True, []))
        money = {"title": "Council fined £2.5m over flats", "text": "The council was fined £2.5 million."}
        self.assertEqual(text.internal_conflicts(money), (True, []))
        quote = {"title": "Mayor says plan is 'a disaster for commuters'", "text": "The mayor said it was bad news."}
        self.assertTrue(text.internal_conflicts(quote, full_article=True)[1])
        self.assertFalse(text.internal_conflicts(quote)[0])      # summaries are short: quotes not checked

    def test_local_score(self):
        self.assertGreater(text.local_score({"text": "I can see smoke from my window in Hackney right now"}), 0.6)
        self.assertEqual(text.local_score({"text": "Thoughts with everyone"}), 0)


class HardeningTest(unittest.TestCase):
    def test_trust_new_accounts_start_low(self):
        now = "2026-12-12T12:00:00+00:00"
        old = {"kind": "social", "outlet": "bluesky", "author": "a", "acct_created": "2020-01-01T00:00:00+00:00"}
        new = {"kind": "social", "outlet": "bluesky", "author": "b", "acct_created": "2026-12-10T00:00:00+00:00"}
        self.assertGreater(witness.trust({}, old, now), 5 * witness.trust({}, new, now))
        self.assertGreater(witness.trust({}, {"kind": "news", "outlet": "bbc"}, now),
                           witness.trust({}, {"kind": "news", "outlet": "random-blog.example"}, now))

    def test_settled_accuracy(self):
        def o(owner, claims, first, trust=0.6):
            return {"owner": owner, "tkeys": [owner], "first_t": first, "trust": trust,
                    "claims": [[t, "dead", v] for t, v in claims], "final": {}}
        rec = {"title": "x", "outlets": {
            "bbc": o("BBC", [("2026-12-12T01:00:00+00:00", 2), ("2026-12-12T09:00:00+00:00", 4)], "2026-12-12T01:00:00+00:00"),
            "sky": o("Comcast", [("2026-12-12T08:00:00+00:00", 4)], "2026-12-12T08:00:00+00:00"),
            "mail": o("DMGT", [("2026-12-12T08:30:00+00:00", 9)], "2026-12-12T08:30:00+00:00"),
            "guardian": o("GMG", [("2026-12-12T08:45:00+00:00", 2)], "2026-12-12T08:45:00+00:00"),
        }}
        v = {(r["outlet"], r["value"]): r["verdict"] for r in pipeline.settled_accuracy(rec)}
        self.assertEqual(v[("bbc", 2)], "early")          # honest early low count
        self.assertEqual(v[("bbc", 4)], "accurate")
        self.assertEqual(v[("mail", 9)], "inaccurate")    # overstatement
        self.assertEqual(v[("guardian", 2)], "inaccurate")  # understated after others had 4

    def test_jitter_is_bounded_and_daily(self):
        a = rules.jitter("x", 10, "2026-12-12T01:00:00")
        self.assertTrue(8.5 <= a <= 11.5)
        self.assertEqual(a, rules.jitter("x", 10, "2026-12-12T23:00:00"))

    def test_physical_check(self):
        sig = [{"source": "TfL", "category": "transport", "text": "Central: Severe Delays. Signal failure", "t": ""}]
        ok = {"TfL line status": True}
        self.assertEqual(physical.check("Central line chaos at rush hour", sig, ok)["status"], "matched")
        self.assertEqual(physical.check("Jubilee line suspended", sig, ok)["status"], "no match")
        self.assertIsNone(physical.check("Man arrested in Croydon", sig, ok))


class ImageTest(unittest.TestCase):
    def setUp(self):
        from buzz import images
        if not images.available():
            self.skipTest("Pillow not installed")
        self.images = images

    def jpeg(self, seed, exif_date=None, gps=None):
        import io
        import random
        from PIL import Image
        rnd = random.Random(seed)
        img = Image.new("RGB", (64, 48))
        img.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(64 * 48)])
        img = img.resize((640, 480))
        ex = Image.Exif()
        if exif_date:
            ex[306] = exif_date
        if gps:
            ex[0x8825] = {1: "N", 2: (gps[0], 0.0, 0.0), 3: "E", 4: (gps[1], 0.0, 0.0)}
        b = io.BytesIO()
        img.save(b, "JPEG", exif=ex)
        return b.getvalue()

    def test_recycled_photo_and_exif(self):
        seen, now = {}, "2026-12-12T12:00:00+00:00"
        first = self.images.check_image(self.jpeg(1), "u1", "s1", "2026-12-01T00:00:00+00:00",
                                        "2026-12-01T00:00:00+00:00", seen)
        self.assertEqual(first["flags"], [])
        again = self.images.check_image(self.jpeg(1), "u2", "s2", now, now, seen)       # same photo, new story
        self.assertTrue(any("seen before" in f for f in again["flags"]))
        other = self.images.check_image(self.jpeg(2), "u3", "s3", now, now, seen)       # a different photo
        self.assertEqual(other["flags"], [])
        old = self.images.check_image(self.jpeg(3, exif_date="2019:05:01 10:00:00"), "u4", "s4", now, now, seen)
        self.assertTrue(any("camera date 2019" in f for f in old["flags"]))
        far = self.images.check_image(self.jpeg(4, gps=(40, 74)), "u5", "s5", now, now, seen)
        self.assertTrue(any("km from London" in f for f in far["flags"]))
        self.assertNotIn("c2pa", other)                                                  # no credentials


    def test_content_credentials(self):
        if self.images.c2pa is None:
            self.skipTest("c2pa-python not installed")
        data = (Path(__file__).parent / "fixtures" / "c2pa_sample.jpg").read_bytes()
        r = self.images.check_image(data, "u", "s", "2026-12-12T00:00:00+00:00", "2026-12-12T12:00:00+00:00", {})
        self.assertTrue(any("content credentials Valid" in g for g in r["good"]))


class PlaceTest(unittest.TestCase):
    def test_surprise_per_borough(self):
        state = {}
        t = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)
        for h in range(24 * 7):          # a week: Hackney usually has 1 voice an hour, Croydon 6
            now = iso(t + dt.timedelta(hours=h))
            items = [{"place": "Hackney", "author": "a", "published": now},
                     *[{"place": "Croydon", "author": f"c{k}", "published": now} for k in range(6)]]
            pipeline.record_place_counts(state, items, now)
        now = iso(t + dt.timedelta(hours=24 * 7))
        items = [*[{"place": "Hackney", "author": f"h{k}", "published": now} for k in range(8)],
                 *[{"place": "Croydon", "author": f"c{k}", "published": now} for k in range(8)]]
        pipeline.record_place_counts(state, items, now)
        s = pipeline.place_surprise(state, now)
        self.assertGreater(s["Hackney"]["z"], 3)          # quiet borough, 8x its normal: a quake
        self.assertLess(s["Croydon"]["z"], 1)             # busy borough, slightly up: not much

    def test_places(self):
        from buzz import places
        self.assertEqual(places.place_of("Stabbing near Elephant and Castle station"), "Southwark")
        self.assertIsNone(places.place_of("Fulham FC beat Chelsea 2-1 in the Premier League"))

    def test_same_borough_unrelated_posts_stay_apart(self):
        now = dt.datetime(2026, 12, 14, 20, tzinfo=dt.timezone.utc)
        state = {"stories": {}, "next_id": 0}
        posts = [
            post("a", "Next week I'm planning a bit of walk around Clapton in Hackney - I'll be sure to assess things on my trek!", now),
            post("b", "I'll have migrated North for the winter but if you are in London this weekend, there are "
                      "some great lineups for standup gigs at EartH. All proceeds to Hackney foodbank.", now),
            post("c", "I'm picking my copy up when I get to London next week!", now),
            post("d", "Standup comedy at EartH in Hackney tonight raising money for the Hackney foodbank", now),
            post("e", "Off to the EartH standup night for the foodbank in Dalston", now),
        ]
        pipeline.assign(state, posts, iso(now))
        by_author = {i["author"]: sid for sid, s in state["stories"].items() for i in s["items"]}
        self.assertNotEqual(by_author["a"], by_author["b"])    # walk vs fundraiser: same borough only
        self.assertNotEqual(by_author["a"], by_author["c"])    # "I'm", "next week": chat glue
        self.assertEqual(by_author["b"], by_author["d"])       # the fundraiser posts still group
        self.assertEqual(by_author["d"], by_author["e"])
        # the one-off repair splits an event glued together by the old rule
        glued = {"stories": {"s1": {"id": "s1", "title": "", "items": [
            dict(i, f=None) for s in state["stories"].values() for i in s["items"]]}}, "next_id": 9}
        for i in glued["stories"]["s1"]["items"]:
            del i["f"]
        pipeline.split_unrelated(glued)
        self.assertEqual(len(glued["stories"]), 3)


class GdeltRawTest(unittest.TestCase):
    def test_parse_gkg(self):
        import io
        import zipfile
        from buzz import gdelt_raw

        def row(url, domain, title, locs):
            f = [""] * 27
            f[1], f[2], f[3], f[4] = "20261213021500", "1", domain, url
            f[9] = ";".join(l.split("#", 4)[0] + "#" + l.split("#")[1] for l in locs) or ""
            f[10] = ";".join(locs)
            f[18] = "https://img.example/x.jpg"
            f[26] = f"<PAGE_TITLE>{title}</PAGE_TITLE>"
            return "\t".join(f)
        ldn = "4#London, London, City of, United Kingdom#UK#UKH9#12345#51.5#-0.12#-2601889#100"
        ont = "4#London, Ontario, Canada#CA#CA08#0#42.98#-81.24#-123#50"
        rows = [row("https://bbc.co.uk/a", "bbc.co.uk", "Tube strike hits London commuters", [ldn]),
                row("https://x.com/b", "x.com", "Shares rise in London-listed miners", [ldn]),     # passing mention
                row("https://y.ca/c", "y.ca", "London Knights win again", [ont]),                  # wrong London
                row("https://z.co.uk/d", "z.co.uk", "Hackney council approves new homes", [ldn, ldn])]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("x.gkg.csv", "\n".join(rows) + "\n")
        items = gdelt_raw.parse_gkg(buf.getvalue(), "2026-12-13T02:30:00+00:00", text.BOROUGHS)
        urls = [i["url"] for i in items]
        self.assertIn("https://bbc.co.uk/a", urls)
        self.assertIn("https://z.co.uk/d", urls)
        self.assertNotIn("https://y.ca/c", urls)
        self.assertNotIn("https://x.com/b", urls)
        self.assertEqual(items[0]["outlet"], "bbc")
        self.assertEqual(items[0]["published"], "2026-12-13T02:15:00+00:00")

    def test_stamps(self):
        from buzz import gdelt_raw
        self.assertEqual(gdelt_raw.stamps_since("20261213013000", "20261213021500", 8),
                         ["20261213014500", "20261213020000", "20261213021500"])
        self.assertEqual(len(gdelt_raw.stamps_since(None, "20261213021500", 4)), 4)


class TelegramTest(unittest.TestCase):
    def test_parse_preview(self):
        import re as _re
        from buzz import sources
        page = ('<div class="tgme_widget_message" data-post="LondonClub/101"><a class="tgme_widget_message_photo_wrap" '
                'style="width:1px;background-image:url(\'https://cdn.example/p.jpg\')"></a>'
                '<div class="tgme_widget_message_text js-message_text" dir="auto">Huge fire in Hackney tonight.<br/>'
                'Crews on scene.</div><time datetime="2026-12-13T01:00:00+00:00" class="time">01:00</time></div>'
                '<div class="tgme_widget_message" data-post="LondonClub/102"><div class="tgme_widget_message_text '
                'js-message_text" dir="auto">Football scores from Madrid</div></div>')
        items = sources.parse_telegram(page, "LondonClub", "2026-12-13T02:00:00+00:00", _re.compile(r"\b(london|hackney)\b", _re.I))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Huge fire in Hackney tonight.")
        self.assertEqual(items[0]["outlet"], "tg:londonclub")
        self.assertEqual(items[0]["url"], "https://t.me/LondonClub/101")
        self.assertEqual(items[0]["images"], ["https://cdn.example/p.jpg"])
        self.assertEqual(items[0]["published"], "2026-12-13T01:00:00+00:00")


class PipelineTest(unittest.TestCase):
    def simulate(self, hours, bundle_for_hour):
        d = Path(tempfile.mkdtemp())
        for h in range(hours):
            now = T0 + dt.timedelta(hours=h)
            items = bundle_for_hour(h, now)
            f = d / "bundle.json"
            f.write_text(json.dumps({"items": items, "health": [{"source": "test", "ok": True, "count": len(items)}]}))
            run.main(["--data", str(d), "--offline", str(f), "--now", iso(now)])
        return d, json.loads((d / "docs" / "latest.json").read_text())

    def test_spike_and_pillars(self):
        outlets = ["bbc", "guardian", "telegraph", "mail", "sky", "independent", "mirror", "express", "standard"]
        filler_topics = ["bus route change in Bromley", "council budget vote in Camden", "Tate Modern exhibition opens",
                         "Arsenal training update", "Thames Water pipe repair Lambeth", "new cafe Peckham review"]

        def bundle(h, now):
            items = []
            # steady background: one outlet per hour on a rotating topic
            topic = filler_topics[h % len(filler_topics)]
            items.append(news(outlets[h % len(outlets)], f"{topic.capitalize()} #{h}", f"Details on {topic}.", now))
            # pillar 3 history: left-carried and right-carried stories with different coverage habits
            if h % 3 == 0 and h < 60:
                k = h // 3
                w = [POOL[j] + chr(97 + k) + chr(97 + j) for j in range(6)]   # unique made-up names = a distinct story
                L = f"{w[0]} {w[1]} {w[2]}"
                R = f"{w[3]} {w[4]} {w[5]}"
                items.append(news("guardian", f"{L} claims", "x", now))
                items.append(news("mirror", f"{L} warning", "x", now))
                items.append(news("bbc", f"{L} explained", "x", now))
                items.append(news("telegraph", f"{R} claims", "x", now))
                items.append(news("mail", f"{R} warning", "x", now))
                items.append(news("express", f"{R} reaction", "x", now))
                items.append(news("bbc", f"{R} explained", "x", now))
                if k % 2 == 0:   # guardian covers only half the right-carried stories
                    items.append(news("guardian", f"{R} analysis", "x", now))
            # the spike: a fire in Hackney at hour 70
            if h == 70:
                verbs = ["blaze", "inferno", "flames", "fire", "tragedy", "horror", "emergency", "disaster", "smoke"]
                for j, o in enumerate(outlets):
                    n = "five" if o == "telegraph" else "three"
                    items.append(news(o, f"Hackney tower block {verbs[j]}: {n} dead", SUMMARIES[j].format(n=n, N=n.capitalize()), now - dt.timedelta(minutes=20)))
                items.append(news("mail", "Hackney tower block fire: two dead", "Four people were killed in the Hackney tower fire.", now))
                for a in range(12):
                    items.append(post(f"user{a}", f"Huge fire at the Hackney tower block, I can see smoke from my window #{a}", now))
            return items

        d, view = self.simulate(72, bundle)
        top = view["stories"][0]
        self.assertIn("Hackney", top["title"])
        # 9 outlets, but Mirror+Express (Reach) and Independent+Standard share owners: 7 witnesses
        self.assertEqual(top["signals"]["news_witnesses"], 7)
        # 12 accounts posted near-identical text: possible coordination, counted as one voice
        self.assertEqual(top["signals"]["social_witnesses"], 1)
        self.assertTrue(any("coordination" in n for n in top["certainty"]["notes"]))
        self.assertIn("confirmed by", top["certainty"]["label"])
        self.assertEqual(top["place"], "Hackney")
        self.assertGreater(top["voices"][0]["local"], 0.5)          # "I can see smoke from my window"
        self.assertIn("<svg", (d / "docs" / "index.html").read_text())
        self.assertTrue(top["voices"])
        self.assertTrue(top["p2"]["disagree"])
        p1 = {r["outlet"]: r for r in view["pillars"]["p1"]}
        self.assertEqual(p1["mail"]["bad"], 1)
        p3 = {r["outlet"]: r for r in view["pillars"]["p3"]}
        self.assertIsNotNone(p3["guardian"]["score"])
        self.assertLess(p3["guardian"]["score"], 80)
        self.assertGreater(p3["bbc"]["score"], 80)
        self.assertTrue((d / "docs" / "index.html").exists())
        print("\nTop stories:", [(s["title"][:40], s["buzz"]) for s in view["stories"][:3]])
        print("P3:", [(r["name"], r["score"], r["note"]) for r in view["pillars"]["p3"]])


if __name__ == "__main__":
    unittest.main()
