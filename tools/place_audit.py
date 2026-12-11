#!/usr/bin/env python3
"""RealNG place audit: what the world server sees around a coordinate.

This is a read-only diagnostic for "the place is missing" reports. It prints the map cell
that owns the coordinate, the cells within the road-streaming radius, and what Overture
gives each cell (roads by class, buildings by source, named land use). A place whose
roads/buildings are present here but absent in game points at streaming/render, not data.

    .venv/bin/python tools/place_audit.py --lat 35.6047 --lon 45.4653
    .venv/bin/python tools/place_audit.py --lat 35.6109 --lon 45.4627 --radius 700 --json

Run it with the installer's venv (it needs numpy and duckdb, like the server). It reads
the same cache and Overture release as the server unless --cache / --release say otherwise.
"""
import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "server"))

DEFAULT_CACHE = os.path.join(os.path.expanduser("~"), ".cache", "beamng-earth")


def haversine_m(lat0, lon0, lat1, lon1):
    r = 6371008.8
    p0, p1 = math.radians(lat0), math.radians(lat1)
    dp = p1 - p0
    dl = math.radians(lon1 - lon0)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p0) * math.cos(p1) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def bbox_distance_m(lat, lon, bounds):
    """Distance from a point to a cell's (lon0, lat0, lon1, lat1) box, metres (0 inside)."""
    lon0, lat0, lon1, lat1 = bounds
    clat = min(max(lat, lat0), lat1)
    clon = min(max(lon, lon0), lon1)
    return haversine_m(lat, lon, clat, clon)


def values(layer, key):
    if layer is None or key not in layer.attrs:
        return ()
    return layer.attrs[key]


def count_by(layer, key):
    out = {}
    for v in values(layer, key):
        k = str(v) if v is not None and str(v) != "nan" else "(none)"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


def named(layer, keys=("name",), limit=200):
    out = []
    if layer is None:
        return out
    names = values(layer, "name")
    classes = values(layer, "class")
    subtypes = values(layer, "subtype")
    for i, name in enumerate(names):
        if not name or str(name) == "nan":
            continue
        out.append({
            "name": str(name),
            "class": str(classes[i]) if i < len(classes) else "",
            "subtype": str(subtypes[i]) if i < len(subtypes) else "",
        })
        if len(out) >= limit:
            break
    return out


def audit(lat, lon, radius, cache_dir, release, layers, query):
    import mapcells
    import mapdata
    import roads

    md = mapdata.MapData(cache_dir=cache_dir, release=release)
    owner = mapcells.cell_of(lat, lon)
    keys = [owner] + owner.neighbours()
    send_m = float(getattr(roads, "SEND_M", 640.0))
    rows = []
    for key in keys:
        dist = bbox_distance_m(lat, lon, key.bounds())
        row = {
            "cell": str(key),
            "owner": key == owner,
            "bounds": [round(v, 6) for v in key.bounds()],
            "distance_m": round(dist, 1),
            "within_send_m": dist <= send_m,
        }
        if dist <= radius:
            cell = md.cell(key, layers=layers, kind="demand")
            for name in layers:
                layer = cell.layers.get(name)
                row[name] = {
                    "features": 0 if layer is None else len(layer),
                    "classes": count_by(layer, "class") if layer is not None else {},
                    "sources": count_by(layer, "src_dataset") if layer is not None else {},
                    "named": named(layer),
                }
                if layer is not None and query:
                    q = query.casefold()
                    row[name]["matches"] = [v for v in named(layer, limit=100000)
                                            if q in v["name"].casefold()]
        rows.append(row)
    return {
        "lat": lat,
        "lon": lon,
        "radius_m": radius,
        "cache": cache_dir,
        "release": md.release,
        "send_m": send_m,
        "owner": str(owner),
        "cells": rows,
    }


def main():
    ap = argparse.ArgumentParser(description="Show what the world server sees around a coordinate.")
    ap.add_argument("--lat", type=float, required=True)
    ap.add_argument("--lon", type=float, required=True)
    ap.add_argument("--radius", type=float, default=700.0,
                    help="cells whose box is within this many metres are read (default 700)")
    ap.add_argument("--cache", default=os.environ.get("BNGE_CACHE", DEFAULT_CACHE))
    ap.add_argument("--release", default=None, help="Overture release (default: the server's)")
    ap.add_argument("--layers", default="roads,buildings,land_use",
                    help="comma separated mapdata layers (default: roads,buildings,land_use)")
    ap.add_argument("--query", default="", help="only name matches containing this text are listed")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    layers = tuple(x.strip() for x in args.layers.split(",") if x.strip())
    got = audit(args.lat, args.lon, args.radius, os.path.expanduser(args.cache), args.release,
                layers, args.query)
    if args.json:
        json.dump(got, sys.stdout, indent=1, sort_keys=True)
        print()
        return
    print(f"release {got['release']}  owner {got['owner']}  streaming radius {got['send_m']:.0f} m")
    for row in got["cells"]:
        if not row.get("within_send_m") and row["distance_m"] > args.radius:
            continue
        tag = "OWNER" if row["owner"] else "     "
        print(f"\n{tag} {row['cell']}  distance {row['distance_m']:.0f} m  "
              f"{'streamed' if row['within_send_m'] else 'outside send radius'}")
        for name in layers:
            if name not in row:
                print(f"  {name}: (not read)")
                continue
            layer = row[name]
            print(f"  {name}: {layer['features']} features  classes={layer['classes']}")
            if layer["sources"]:
                print(f"    sources={layer['sources']}")
            for item in layer["named"][:12]:
                print(f"    - {item['name']}  [{item['class']}/{item['subtype']}]")
            if layer["named"] and len(layer["named"]) > 12:
                print(f"    ... {len(layer['named']) - 12} more named")
            for item in layer.get("matches", [])[:50]:
                print(f"    MATCH {item['name']}  [{item['class']}/{item['subtype']}]")


if __name__ == "__main__":
    main()