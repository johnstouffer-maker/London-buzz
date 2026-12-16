"""Build a London place list from OpenStreetMap (Overpass API): neighbourhoods, stations,
parks, landmarks and named streets, each with coordinates.

Run once (in GitHub Actions, which can reach Overpass) and commit the output:
    python3 -m replay.gazetteer replay/london_places.json

The output has the same shape a global list would have (name, lat, lon, kind, region), so a
city list such as GeoNames can be added later without changing the matcher."""
import json
import sys
import urllib.parse
import urllib.request

OVERPASS = "https://overpass-api.de/api/interpreter"

QUERY = """
[out:json][timeout:180];
area["name"="Greater London"]["boundary"="administrative"]->.a;
(
  node["place"~"^(suburb|neighbourhood|quarter|village|hamlet|locality|town)$"]["name"](area.a);
  node["railway"="station"]["name"](area.a);
  node["station"]["name"](area.a);
  nwr["leisure"~"^(park|common|stadium)$"]["name"](area.a);
  nwr["tourism"~"^(attraction|museum)$"]["name"](area.a);
  nwr["amenity"~"^(hospital|university|marketplace)$"]["name"](area.a);
  way["highway"~"^(primary|secondary|tertiary|pedestrian|residential|unclassified)$"]["name"](area.a);
  nwr["building"="stadium"]["name"](area.a);
);
out center tags;
"""

KIND = [("place", "area"), ("railway", "station"), ("station", "station"), ("leisure", "park"),
        ("tourism", "landmark"), ("amenity", "landmark"), ("building", "landmark"), ("highway", "street")]


def kind_of(tags):
    for k, v in KIND:
        if k in tags:
            return v
    return "other"


def main(out_path):
    data = urllib.parse.urlencode({"data": QUERY}).encode()
    req = urllib.request.Request(OVERPASS, data=data, headers={"User-Agent": "london-buzz-replay/0.1"})
    with urllib.request.urlopen(req, timeout=300) as r:
        elements = json.load(r)["elements"]
    by_name = {}
    for e in elements:
        tags = e.get("tags", {})
        name = tags.get("name", "").strip()
        if not name or len(name) < 4:
            continue
        lat = e.get("lat") or (e.get("center") or {}).get("lat")
        lon = e.get("lon") or (e.get("center") or {}).get("lon")
        if lat is None:
            continue
        kind = kind_of(tags)
        if kind == "station" and not name.lower().endswith("station"):
            names = [name, name + " station"]
        else:
            names = [name]
        for n in names:
            p = by_name.setdefault(n, {"name": n, "kind": kind, "points": []})
            pt = [round(lat, 4), round(lon, 4)]
            # one street is many OSM ways: keep points at least ~1 km apart
            if all(abs(pt[0] - q[0]) + abs(pt[1] - q[1]) > 0.012 for q in p["points"]):
                p["points"].append(pt)
            if kind != "street" and p["kind"] == "street":
                p["kind"] = kind
    places = sorted(by_name.values(), key=lambda p: p["name"])
    for p in places:
        p["region"] = "London"
    with open(out_path, "w") as f:
        json.dump(places, f, separators=(",", ":"))
    kinds = {}
    for p in places:
        kinds[p["kind"]] = kinds.get(p["kind"], 0) + 1
    print(f"{len(places)} names from {len(elements)} OSM elements: {kinds}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "replay/london_places.json")
