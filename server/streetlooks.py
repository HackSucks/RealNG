"""Wall colours of buildings from street-level photos (Mapillary), automatically (BNE_STREET_LOOKS).

Overture and OSM carry a facade colour for few buildings. For the rest, photos taken from the street near a building
show what its wall looks like. While tiles build, a background thread asks Mapillary for the photos around the
buildings that have no colour, picks those taken 8-60 m away and facing a building, cuts the part of each photo where
the building stands (above the horizon, below the sky), drops sky and foliage, and keeps the most common wall colour
(the median of up to three photos). The colours are kept on disk per 0.01 degree cell (<cache>/streetlooks), and
buildinglooks.apply puts one in a building's facade_color only where no colour is mapped (Overture's, OSM's and your
building_looks.json entries always win).

Cache keys: the set of colours is read once when the server starts (configure) and its digest is the buildings' key
(identity()): a run is deterministic, buildings sampled during it show from the next start, which rebuilds the tiles
that draw buildings once. Nothing is fetched offline.

  BNE_STREET_LOOKS=on|off      (RealNG's launcher sets on; it does nothing without a token)
  MAPILLARY_TOKEN              a free client token (mapillary.com/dashboard/developers), or the first line of
                               ~/.config/realng/mapillary_token

Approximate by nature: trees, parked vehicles, a nearer building in front, and the light of the day shift a colour.
Photos (c) their Mapillary contributors, CC BY-SA 4.0; only a colour per building is kept, never an image.
"""
import hashlib
import io
import json
import logging
import math
import os
import threading
import time

import numpy as np

log = logging.getLogger("earthd.streetlooks")

MODE_ON = os.environ.get("BNE_STREET_LOOKS", "off").strip().lower() in ("on", "1", "true", "yes")
API = "https://graph.mapillary.com/images"
LANE = "mapillary"
CELL_DEG = 0.01
QUERY_DEG = 0.004               # one photo query's box (the API refuses large ones)
HFOV_DEG = 64.0                 # a phone / dashcam's horizontal view, as the photos' metadata has none
NEAR_M, FAR_M = 8.0, 60.0
MAX_OFF_AXIS_DEG = 28.0
MAX_PHOTOS = 3
MIN_FOOTPRINT_M2 = 40.0
BATCH = 40
RETRY_S = 30 * 86400            # a building with no usable photo is asked again after this long
MIN_YEAR = 2014
TOKEN_FILE = os.path.join("~", ".config", "realng", "mapillary_token")

_lock = threading.Lock()
_dir = None
_fetcher = None
_snap = {}                      # id -> "#rrggbb", frozen at configure
_digest = None
_queue = {}                     # id -> (lat, lon, ring (k, 2) lat/lon)
_seen = set()
_thread = None
ON = False


def token():
    t = os.environ.get("MAPILLARY_TOKEN", "").strip()
    if t:
        return t
    try:
        with open(os.path.expanduser(TOKEN_FILE), encoding="utf-8") as f:
            return f.readline().strip()
    except OSError:
        return ""


def _cell_of(lat, lon):
    return int(math.floor(lat / CELL_DEG)), int(math.floor(lon / CELL_DEG))


def _path(cell):
    return os.path.join(_dir, "%d_%d.json" % cell)


def _read(cell):
    try:
        with open(_path(cell), encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) and isinstance(doc.get("c"), dict) else {"v": 1, "c": {}}
    except (OSError, ValueError):
        return {"v": 1, "c": {}}


def _write(cell, doc):
    os.makedirs(_dir, exist_ok=True)
    tmp = _path(cell) + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, sort_keys=True)
    os.replace(tmp, _path(cell))


def configure(cache_dir, fetcher=None):
    """Read the kept colours (frozen for this process) and turn the sampler on when a token is there."""
    global _dir, _fetcher, _snap, _digest, ON
    _dir = os.path.join(cache_dir, "streetlooks")
    _fetcher = fetcher
    snap = {}
    if os.path.isdir(_dir):
        for name in sorted(os.listdir(_dir)):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(_dir, name), encoding="utf-8") as f:
                    doc = json.load(f)
            except (OSError, ValueError):
                continue
            for k, v in (doc.get("c") or {}).items():
                if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                    snap[k] = v[0]
    _snap = snap
    _digest = hashlib.blake2b(json.dumps(sorted(snap.items())).encode(), digest_size=8).hexdigest() if snap else None
    ON = bool(MODE_ON and token())
    if MODE_ON and not ON:
        log.warning("street looks: BNE_STREET_LOOKS is on but there is no Mapillary token (MAPILLARY_TOKEN or %s): "
                    "no wall colours from photos", TOKEN_FILE)
    return ON


def identity():
    """The buildings' cache-key entry: a digest of the colours read at start, None without any."""
    return _digest


def lookup(bid):
    return _snap.get(str(bid))


def want(bid, frame, e, n):
    """Ask for the colour of building bid (ring e, n in frame): queued once, sampled in the background."""
    global _thread
    bid = str(bid)
    if not ON or bid in _snap or bid in _seen:
        return
    e, n = np.asarray(e, np.float64), np.asarray(n, np.float64)
    if len(e) < 4 or abs(float(np.sum(e[:-1] * n[1:] - e[1:] * n[:-1]))) * 0.5 < MIN_FOOTPRINT_M2:
        return
    lat, lon, _ = frame.enu_to_geodetic(e, n, 0.0)
    ring = np.column_stack([np.asarray(lat, np.float64), np.asarray(lon, np.float64)])
    with _lock:
        _seen.add(bid)
        _queue[bid] = (float(ring[:, 0].mean()), float(ring[:, 1].mean()), ring)
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_run, name="streetlooks", daemon=True)
            _thread.start()


# --- geometry and colour (pure) ---------------------------------------------------------------------------------------
def _local(lat0, lon0, lat, lon):
    k = 111320.0
    return (np.asarray(lon) - lon0) * k * math.cos(math.radians(lat0)), (np.asarray(lat) - lat0) * k


def _wrap(a):
    return (a + 180.0) % 360.0 - 180.0


def pick_photos(photos, lat, lon, ring):
    """The photos [(dict, dist, off-axis deg)] taken NEAR_M..FAR_M from the building's centre with its centre within
    MAX_OFF_AXIS_DEG of the camera's heading, nearest first, at most MAX_PHOTOS. photos: {lat, lon, heading, pano}."""
    cx_, cy_ = _local(lat, lon, ring[:, 0], ring[:, 1])
    r_b = float(np.max(np.hypot(cx_, cy_)))
    out = []
    for p in photos:
        if p.get("pano") or p.get("heading") is None:
            continue
        px, py = _local(lat, lon, p["lat"], p["lon"])
        px, py = float(px), float(py)
        d = math.hypot(px, py)
        if not (NEAR_M + 0.5 * r_b <= d <= FAR_M + r_b):
            continue
        bearing = math.degrees(math.atan2(-px, -py)) % 360.0       # camera -> building centre, clockwise from north
        off = _wrap(bearing - float(p["heading"]))
        if abs(off) > MAX_OFF_AXIS_DEG:
            continue
        out.append((p, d, off, r_b))
    out.sort(key=lambda t: (t[1], t[0].get("id", "")))
    return out[:MAX_PHOTOS]


def crop_box(width, height, dist, off_deg, r_b):
    """(x0, y0, x1, y1) pixels of the building's wall in a photo: across at its bearing and apparent size, from a
    little above the horizon to a little below the sky's usual edge."""
    f = 2.0 * math.tan(math.radians(HFOV_DEG / 2))
    xc = 0.5 + math.tan(math.radians(off_deg)) / f
    hw = min(0.35, max(0.06, math.tan(math.atan2(0.6 * r_b, dist)) / f))
    x0, x1 = max(0.0, xc - hw), min(1.0, xc + hw)
    return int(x0 * width), int(0.30 * height), max(int(x0 * width) + 2, int(x1 * width)), int(0.52 * height)


def wall_colour(px):
    """(r, g, b) of the most common wall-like colour of px (n, 3) uint8, or None: sky (bright and bluish), foliage
    (green, saturated), and near-black (shadow, glass) are dropped; needs a quarter of the pixels left."""
    p = np.asarray(px, np.int32).reshape(-1, 3)
    if len(p) < 16:
        return None
    r, g, b = p[:, 0], p[:, 1], p[:, 2]
    mx, mn = p.max(axis=1), p.min(axis=1)
    val = mx / 255.0
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0.0)
    sky = (b >= r + 8) & (b >= g) & (val > 0.55) & (sat > 0.06)
    leaf = (g > r + 6) & (g > b + 6) & (sat > 0.18)
    dark = val < 0.16
    keep = p[~(sky | leaf | dark)]
    if len(keep) < 0.25 * len(p):
        return None
    q = keep >> 4
    code = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    top = np.bincount(code).argmax()
    rgb = keep[code == top].mean(axis=0)
    return tuple(int(round(v)) for v in rgb)


def combine(colours):
    """The median colour '#rrggbb' of the photos' colours (None when none)."""
    cs = [c for c in colours if c is not None]
    if not cs:
        return None
    m = np.median(np.array(cs, np.float64), axis=0)
    return "#%02x%02x%02x" % tuple(int(round(v)) for v in m)


def parse_images(doc):
    """[{id, lat, lon, heading, pano, url, year}] of a Mapillary images reply (the usable ones)."""
    out = []
    for it in (doc or {}).get("data", ()) if isinstance(doc, dict) else ():
        try:
            lon, lat = it["computed_geometry"]["coordinates"][:2]
            heading = it.get("computed_compass_angle", it.get("compass_angle"))
            url = it.get("thumb_256_url") or it.get("thumb_1024_url")
            if heading is None or not url:
                continue
            ms = it.get("captured_at")
            year = time.gmtime(float(ms) / 1000.0).tm_year if ms else None
            if year is not None and year < MIN_YEAR:
                continue
            out.append({"id": str(it.get("id", "")), "lat": float(lat), "lon": float(lon), "heading": float(heading),
                        "pano": bool(it.get("is_pano")), "url": str(url), "year": year})
        except (KeyError, TypeError, ValueError, IndexError):
            continue
    return out


# --- the network (background) -----------------------------------------------------------------------------------------
def _get(url):
    if _fetcher is not None:
        return _fetcher.get(url, kind="background", lane=LANE).body
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "RealNG"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def _photos_in(box):
    s, w, n, e = box
    url = "%s?access_token=%s&fields=id,computed_geometry,computed_compass_angle,compass_angle,thumb_256_url," \
          "is_pano,captured_at&bbox=%.6f,%.6f,%.6f,%.6f&limit=2000" % (API, token(), w, s, e, n)
    return parse_images(json.loads(_get(url).decode("utf-8")))


def _pixels(url, box_fn):
    from PIL import Image
    img = Image.open(io.BytesIO(_get(url))).convert("RGB")
    w, h = img.size
    x0, y0, x1, y1 = box_fn(w, h)
    return np.asarray(img.crop((x0, y0, x1, y1)), np.uint8)


def colour_of(photos_all, lat, lon, ring, fetch_pixels=None):
    """'#rrggbb' of the building from the photos around it, or None."""
    fetch_pixels = fetch_pixels or _pixels
    cols = []
    for p, d, off, r_b in pick_photos(photos_all, lat, lon, ring):
        try:
            px = fetch_pixels(p["url"], lambda w, h, d=d, off=off, r_b=r_b: crop_box(w, h, d, off, r_b))
        except Exception as ex:
            log.debug("street looks: photo %s: %s: %s", p.get("id"), type(ex).__name__, ex)
            continue
        cols.append(wall_colour(px))
    return combine(cols)


def _run():
    while True:
        with _lock:
            batch = list(_queue.items())[:BATCH]
            for k, _v in batch:
                _queue.pop(k, None)
        if not batch:
            return
        by_cell = {}
        for bid, (lat, lon, ring) in batch:
            by_cell.setdefault(_cell_of(lat, lon), []).append((bid, lat, lon, ring))
        for cell, items in by_cell.items():
            try:
                doc = _read(cell)
                now = time.time()
                todo = [it for it in items if not (it[0] in doc["c"] and (doc["c"][it[0]][0] or now - doc["c"][it[0]][1] < RETRY_S))]
                if not todo:
                    continue
                photos = {}
                for it in todo:        # the photos of the query boxes the buildings lie in (each box once)
                    qb = (math.floor(it[1] / QUERY_DEG), math.floor(it[2] / QUERY_DEG))
                    if qb not in photos:
                        s, w = qb[0] * QUERY_DEG, qb[1] * QUERY_DEG
                        photos[qb] = _photos_in((s - 0.0006, w - 0.0006, s + QUERY_DEG + 0.0006, w + QUERY_DEG + 0.0006))
                for bid, lat, lon, ring in todo:
                    qb = (math.floor(lat / QUERY_DEG), math.floor(lon / QUERY_DEG))
                    doc["c"][bid] = [colour_of(photos[qb], lat, lon, ring), now]
                _write(cell, doc)
            except Exception as ex:
                log.warning("street looks: cell %s: %s: %s", cell, type(ex).__name__, ex)
        time.sleep(0.5)
