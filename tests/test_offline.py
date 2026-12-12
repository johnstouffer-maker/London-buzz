"""Offline tests: no network. Run with  python -m unittest discover -s tests -t .  """
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from buzz import pipeline, run, text

POOL = ("Aldgate Barbican Cheapside Dulwich Eltham Finchley Gunnersbury Highgate Ickenham Kidbrooke "
        "Leyton Mortlake Northolt Osterley Pimlico Queensway Ruislip Sydenham Tooting Uxbridge Vauxhall "
        "Wapping Yiewsley Acton Balham Charlton Deptford Edgware Feltham Greenford Hanwell Ilford Kennington "
        "Lewisham Morden Neasden Orpington Perivale Rotherhithe Southall Teddington Upminster Victoria").split()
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

    def test_internal_conflict(self):
        bad = {"title": "Two dead in Croydon tram crash", "text": "Four people were killed when a tram derailed."}
        ok = {"title": "Two dead in Croydon tram crash", "text": "Two people were killed when a tram derailed."}
        upd = {"title": "Two dead in Croydon tram crash", "text": "The death toll has now risen to four."}
        self.assertTrue(text.internal_conflicts(bad)[1])
        self.assertFalse(text.internal_conflicts(ok)[1])
        self.assertFalse(text.internal_conflicts(upd)[1])

    def test_local_score(self):
        self.assertGreater(text.local_score({"text": "I can see smoke from my window in Hackney right now"}), 0.6)
        self.assertEqual(text.local_score({"text": "Thoughts with everyone"}), 0)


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
                    n = "five" if o == "express" else "three"
                    items.append(news(o, f"Hackney tower block {verbs[j]}: {n} dead", f"{n.capitalize()} people died in the Hackney tower fire, firefighters said.", now - dt.timedelta(minutes=20)))
                items.append(news("mail", "Hackney tower block fire: two dead", "Four people were killed in the Hackney tower fire.", now))
                for a in range(12):
                    items.append(post(f"user{a}", f"Huge fire at the Hackney tower block, I can see smoke from my window #{a}", now))
            return items

        d, view = self.simulate(72, bundle)
        top = view["stories"][0]
        self.assertIn("Hackney", top["title"])
        self.assertGreaterEqual(top["signals"]["coverage"], 8)
        self.assertGreaterEqual(top["signals"]["social"], 10)
        self.assertTrue(top["voices"])
        self.assertTrue(any(d_["outlet"] == "express" for d_ in top["p2"]["disagree"]))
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
