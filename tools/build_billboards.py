#!/usr/bin/env python3
"""Extend the bundled OSM billboard extract (server/data/billboards.npz) to more of the world.

The shipped extract covers southern California only (server/billboardsource.py), so everywhere else
has no billboards. This pulls advertising=billboard nodes and ways for a bounding box from Overpass
and merges them into the extract (a way keeps its centre and a negative id, as billboardsource reads).

    python3 tools/build_billboards.py --bbox 35.40,45.20,35.80,45.70          # south,west,north,east
    python3 tools/build_billboards.py --bbox ... --bbox ... --out /tmp/b.npz   # several boxes, other output
    python3 tools/build_billboards.py --from-json overpass.json                # no network: a saved reply

Deterministic given the same Overpass reply: points are de-duplicated by id and sorted by (lat, lon, id).
Tiles already built keep their old props: clear the road/props tile cache after extending.
Data (c) OpenStreetMap contributors, ODbL: keep server/data/billboards.NOTICE.md in step if you ship it.
"""
import argparse
import json
import os
import sys
import urllib.parse
import urllib.request

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = os.path.join(ROOT, "server", "data", "billboards.npz")
OVERPASS = "https://overpass-api.de/api/interpreter"
UA = "RealNG-billboards/1 (https://github.com/HackSucks/RealNG)"


def query(bbox):
    s, w, n, e = bbox
    return ('[out:json][timeout:180];(node["advertising"="billboard"](%s,%s,%s,%s);'
            'way["advertising"="billboard"](%s,%s,%s,%s););out center;' % ((s, w, n, e) * 2))


def fetch(bbox, url=OVERPASS):
    data = urllib.parse.urlencode({"data": query(bbox)}).encode()
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=240) as r:
        return json.load(r)


def points(reply):
    """(lat, lon, id) rows of an Overpass reply: a node by its id, a way's centre by minus its id."""
    rows = []
    for el in reply.get("elements", ()):
        kind = el.get("type")
        if kind == "node" and "lat" in el:
            rows.append((float(el["lat"]), float(el["lon"]), int(el["id"])))
        elif kind == "way" and "center" in el:
            c = el["center"]
            rows.append((float(c["lat"]), float(c["lon"]), -int(el["id"])))
    return rows


def merge(existing, rows):
    """existing: (lat, lon, id) arrays or None; rows: new points. Sorted by lat (billboardsource searchsorted)."""
    by_id = {}
    if existing is not None:
        for la, lo, i in zip(*existing):
            by_id[int(i)] = (float(la), float(lo))
    for la, lo, i in rows:
        by_id[int(i)] = (la, lo)
    order = sorted((la, lo, i) for i, (la, lo) in by_id.items())
    if not order:
        return np.zeros(0), np.zeros(0), np.zeros(0, np.int64)
    lat, lon, ids = zip(*order)
    return np.array(lat, np.float64), np.array(lon, np.float64), np.array(ids, np.int64)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bbox", action="append", default=[], help="south,west,north,east (repeatable)")
    ap.add_argument("--from-json", action="append", default=[], help="a saved Overpass JSON reply (repeatable)")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--overpass", default=OVERPASS)
    a = ap.parse_args(argv)
    if not a.bbox and not a.from_json:
        ap.error("give --bbox or --from-json")
    rows = []
    for text in a.bbox:
        bbox = tuple(float(v) for v in text.split(","))
        if len(bbox) != 4 or not (-90 <= bbox[0] < bbox[2] <= 90) or not (-180 <= bbox[1] < bbox[3] <= 180):
            ap.error("bad --bbox %r (south,west,north,east)" % text)
        got = points(fetch(bbox, a.overpass))
        print("%s: %d billboards" % (text, len(got)))
        rows += got
    for path in a.from_json:
        with open(path) as f:
            rows += points(json.load(f))
    existing = None
    if os.path.exists(a.out):
        with np.load(a.out, allow_pickle=False) as z:
            existing = (z["lat"], z["lon"], z["id"])
    lat, lon, ids = merge(existing, rows)
    np.savez(a.out, lat=lat, lon=lon, id=ids)
    print("%s: %d billboards (was %d)" % (a.out, len(ids), 0 if existing is None else len(existing[2])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
