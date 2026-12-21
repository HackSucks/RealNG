"""Per-building look overrides: make a particular building (your apartment complex) look like itself.

The generic procedural look comes from Overture's attributes (facade colour and material, roof shape, floors). Where
they are missing or wrong, a JSON file of overrides sets them for the buildings you name. Matching is by a point
inside the footprint (lat/lon), by a radius around a point (a whole complex), or by feature id.

  BNE_BUILDING_LOOKS=<path>     the file (default: building_looks.json in the repo root; none = no overrides)

File: {"looks": [ {"name": "my complex", "lat": 35.6, "lon": 45.45, "radius_m": 60,      # or "id": "..."
                   "set": {"facade_color": "#d8c3a5", "facade_material": "plaster", "roof_color": "#8a3b2e",
                           "roof_shape": "flat", "num_floors": 9, "height": 30.0}} ]}
tools/building_look.py writes entries, and can read the wall and roof colours from a photo. The file's content is in the
buildings' cache keys (identity()): editing it rebuilds only the tiles that draw buildings, once.
"""
import hashlib
import json
import logging
import os

import numpy as np

import dnp
import streetlooks

log = logging.getLogger("earthd.buildinglooks")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(ROOT, "building_looks.json")
TEXT_KEYS = ("facade_color", "roof_color", "facade_material", "roof_material", "roof_shape", "class", "subtype",
             "name", "roof_orientation")
NUM_KEYS = ("num_floors", "height", "min_height", "roof_height")
ALLOWED = TEXT_KEYS + NUM_KEYS

_memo = {}


def path():
    p = os.environ.get("BNE_BUILDING_LOOKS")
    if p is not None and p.strip().lower() in ("none", "off", ""):
        return None
    return os.path.abspath(os.path.expanduser(p)) if p else DEFAULT_PATH


def _clean(entry):
    """One entry, validated: {name, lat, lon, radius_m, id, set} or None."""
    if not isinstance(entry, dict) or not isinstance(entry.get("set"), dict):
        return None
    sets = {}
    for k, v in entry["set"].items():
        if k in TEXT_KEYS and isinstance(v, str) and v.strip():
            sets[k] = v.strip()
        elif k in NUM_KEYS:
            try:
                f = float(v)
            except (TypeError, ValueError):
                continue
            if np.isfinite(f) and f >= 0:
                sets[k] = f
    if not sets:
        return None
    out = {"name": str(entry.get("name", "")), "set": sets, "id": str(entry["id"]) if entry.get("id") else None}
    try:
        out["lat"], out["lon"] = float(entry["lat"]), float(entry["lon"])
        out["radius_m"] = max(0.0, float(entry.get("radius_m", 0.0)))
    except (KeyError, TypeError, ValueError):
        out["lat"] = out["lon"] = None
        out["radius_m"] = 0.0
    if out["id"] is None and out["lat"] is None:
        return None
    return out


def load():
    """(entries, digest) of the file; ([], None) when there is none. Re-read when the file changes."""
    p = path()
    if p is None or not os.path.isfile(p):
        return [], None
    st = os.stat(p)
    hit = _memo.get(p)
    if hit and hit[0] == (st.st_mtime_ns, st.st_size):
        return hit[1], hit[2]
    try:
        with open(p, "rb") as f:
            raw = f.read()
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as ex:
        log.warning("building looks: %s unreadable (%s: %s)", p, type(ex).__name__, ex)
        _memo[p] = ((st.st_mtime_ns, st.st_size), [], None)
        return [], None
    items = doc.get("looks", []) if isinstance(doc, dict) else doc
    entries = [e for e in (_clean(x) for x in items if isinstance(x, (dict,))) if e is not None]
    digest = hashlib.blake2b(json.dumps(entries, sort_keys=True).encode(), digest_size=8).hexdigest() if entries else None
    _memo[p] = ((st.st_mtime_ns, st.st_size), entries, digest)
    return entries, digest


def identity():
    """The cache-key entry: a digest of the valid entries, or None without any (every other key unchanged)."""
    return load()[1]


def _colour(v):
    """Is v a colour value (a non-empty string; Overture's missing ones are None / NaN)?"""
    return isinstance(v, str) and bool(v.strip())


def _inside(e, n, x, y):
    """Is (x, y) inside the ring (e, n) (closed or open)? Ray casting."""
    xs, ys = np.asarray(e, np.float64), np.asarray(n, np.float64)
    x2, y2 = np.roll(xs, -1), np.roll(ys, -1)
    cross = (ys > y) != (y2 > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = xs + (y - ys) * (x2 - xs) / (y2 - ys)
    return bool(np.count_nonzero(cross & (x < xi)) % 2)


def _points(frame, entries):
    """[(entry, x, y)] in frame for the entries with a location (memo per frame)."""
    memo = _memo.setdefault("_pts", {})
    key = (frame.lat0, frame.lon0, frame.h0, id(entries))
    got = memo.get(key)
    if got is None:
        got = []
        for ent in entries:
            if ent["lat"] is None:
                got.append((ent, None, None))
                continue
            x, y, _ = frame.geodetic_to_enu(ent["lat"], ent["lon"], 0.0)
            got.append((ent, float(x), float(y)))
        if len(memo) > 8:
            memo.clear()
        memo[key] = got
    return got


def apply(at, frame, e, n, ids=(), origin=(0.0, 0.0)):
    """at (a building's attribute dict) with the matching entries' values set; ids: the feature's ids (id, source
    record). A later entry wins over an earlier one. at is returned unchanged when nothing matches."""
    entries, _digest = load()
    ids = [str(i) for i in ids if i is not None]
    out = None
    street = None
    if streetlooks.MODE_ON and ids:
        # Street photos provide a real facade crop as well as a colour. The mapped
        # colour remains useful on roofs, side walls and photo-less buildings.
        street = streetlooks.lookup(ids[0])
        info = streetlooks.photo_info(ids[0])
        if info is None and streetlooks.ON:
            streetlooks.want(ids[0], frame, e, n)
    else:
        info = None
    if not entries and street is None and info is None:
        return at
    ids = set(ids)
    cx, cy = float(np.mean(e[:-1])), float(np.mean(n[:-1]))
    if street is not None and not _colour(at.get("facade_color")):
        out = dict(at)
        out["facade_color"] = street
        out["_look"] = "street photos"
    if info is not None:
        if out is None:
            out = dict(at)
        cx, cy, _ = frame.geodetic_to_enu(info["camera"][0], info["camera"][1], 0.0)
        out["_street_photo_slot"] = info["slot"]
        out["_street_photo_camera"] = (float(cx) - float(origin[0]), float(cy) - float(origin[1]))
        out["_street_photo_heading"] = info["heading"]
        out.setdefault("_look", "street photos")
    for ent, x, y in _points(frame, entries):
        hit = bool(ent["id"] and ent["id"] in ids)
        if not hit and x is not None:
            if ent["radius_m"] > 0:
                hit = dnp.sq(cx - x) + dnp.sq(cy - y) <= dnp.sq(ent["radius_m"])
            else:
                hit = _inside(e, n, x, y)
        if hit:
            out = dict(at) if out is None else out
            out.update(ent["set"])
            out.pop("_street_photo_slot", None)
            out.pop("_street_photo_camera", None)
            out.pop("_street_photo_heading", None)
            out["_look"] = ent["name"] or "override"
    return at if out is None else out
