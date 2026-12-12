"""RealNG local search: the map's own towns and nearby places for the world map's search box.

The outside geocoders (Photon, Nominatim, Wikipedia, Wikidata) still answer, but they are not always there
(Photon refuses the app, an offline session has none) and they often return a city's article rather than the
village or the named place the player typed. This module reads the map data the server already has:

- Overture's `divisions` towns/villages/hamlets through `placenames.PlaceNames.search`;
- Overture's `places` (POIs: restaurants, shops, service stations, and so on) in the map cells around the
  player, so a specific place is found.

`full` is the player's Enter: only then are missing cells fetched (a typing search reads what is on disk, so it
stays fast and never holds a road request). Every result has the geocode result shape plus `local: True`.
"""
import logging

import dmath
import geocode
import mapcells

log = logging.getLogger("earthd.localsearch")

ZOOM = 14                       # the map data's POI cells (one is ~1.6 km at 35 N)
TYPING_RADIUS_M = 12000.0       # a typing search: what is on disk near the player
FULL_RADIUS_M = 30000.0         # Enter: fetch the missing cells within this
TYPING_CELLS = 25               # at most this many cells read while typing
FULL_CELLS = 80                 # ... and with Enter
TOWN_LIMIT = 6
POI_LIMIT = 6


def _cells(lat, lon, radius_m, limit):
    """The ZOOM cells within radius_m of the point, the nearest `limit` of them, nearest first. Pure."""
    dlat = radius_m / 111320.0
    dlon = radius_m / (111320.0 * max(0.05, dmath.cos(dmath.radians(lat))))
    keys = mapcells.cells_for_bbox(lat - dlat, lon - dlon, lat + dlat, lon + dlon, ZOOM)
    if len(keys) <= limit:
        return keys
    # by the distance to the cell's box centre (cheap and good enough to keep the near cells)
    def centre(k):
        clat, clon = k.center()
        return (clat - lat) ** 2 + ((clon - lon) * dmath.cos(dmath.radians(lat))) ** 2
    return sorted(keys, key=centre)[:limit]


def _attr(layer, name, i, default=""):
    if layer is None or name not in layer.attrs:
        return default
    v = layer.attrs[name][i]
    try:
        if v != v:      # NaN
            return default
    except Exception:
        pass
    return str(v) if not isinstance(v, (float,)) else v


def pois(md, q, lat, lon, radius_m, limit, full, kind="demand"):
    """Overture's named places in the cells around (lat, lon) matching q: [{name, detail, kind, lat, lon, ...}]."""
    out = []
    for key in _cells(lat, lon, radius_m, TYPING_CELLS if not full else FULL_CELLS):
        if not full:
            try:
                if not md.has(key, "places"):
                    continue
            except Exception:
                continue
        try:
            layer = md.cell(key, layers=("places",), kind=kind).layers.get("places")
        except Exception as ex:
            log.debug("local search: places cell %s: %s: %s", key, type(ex).__name__, ex)
            continue
        if layer is None:
            continue
        n = len(layer)
        names = layer.attrs.get("name", [""] * n)
        brands = layer.attrs.get("brand_name", [""] * n)
        cats = layer.attrs.get("taxonomy", [""] * n)
        basics = layer.attrs.get("basic_category", [""] * n)
        status = layer.attrs.get("operating_status", [""] * n)
        lats = layer.attrs.get("cy", [None] * n)
        lons = layer.attrs.get("cx", [None] * n)
        for i in range(n):
            name = str(names[i] or "").strip()
            brand = str(brands[i] or "").strip()
            label = name or brand
            if not label:
                continue
            if str(status[i] or "").lower() in ("closed", "permanently_closed"):
                continue
            score = max(geocode.match(q, label), geocode.fuzzy(q, label))
            if score < 0.62:
                continue
            try:
                plat, plon = float(lats[i]), float(lons[i])
            except (TypeError, ValueError):
                continue
            cat = str(cats[i] or basics[i] or "place").replace("_", " ")
            dist = geocode.km(lat, lon, plat, plon) if all(v is not None for v in (lat, lon)) else None
            detail = " · ".join(v for v in (cat, (f"{dist:.1f} km" if dist is not None else "")) if v)
            out.append({"name": label, "detail": detail, "kind": "Place", "lat": plat, "lon": plon,
                        "score": score, "local": True, "distance": float("inf") if dist is None else dist})
    out.sort(key=lambda r: (-r["score"], r["distance"], r["name"]))
    seen, uniq = set(), []
    for r in out:
        k = (geocode.fold(r["name"]), round(r["lat"], 5), round(r["lon"], 5))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
        if len(uniq) >= limit:
            break
    return uniq


def search(server, q, lat, lon, full=False):
    """Local results for q around (lat, lon): towns/villages and nearby named places, best first. [] without a
    position or a query. Never raises: a cell that fails is left out (the outside sources still answer)."""
    q = (q or "").strip()
    if len(q) < geocode.MIN_CHARS or lat is None or lon is None:
        return []
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return []
    radius = FULL_RADIUS_M if full else TYPING_RADIUS_M
    out = []
    try:
        pn = server.place_names()
        out += pn.search(q, lat, lon, radius_m=radius, limit=TOWN_LIMIT, fetch=bool(full),
                         kind="demand" if full else "background")
    except Exception as ex:
        log.debug("local search: towns: %s: %s", type(ex).__name__, ex)
    try:
        md = getattr(server, "mapdata", None)
        if md is not None:
            out += pois(md, q, lat, lon, radius, POI_LIMIT, full, kind="demand" if full else "background")
    except Exception as ex:
        log.debug("local search: places: %s: %s", type(ex).__name__, ex)
    out.sort(key=lambda r: (-r["score"], r.get("distance", float("inf")), r["name"]))
    seen, uniq = set(), []
    for r in out:
        k = (geocode.fold(r["name"]), round(r["lat"], 4), round(r["lon"], 4))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
    result = uniq[:8]
    # A town the player typed must not be pushed out by eight businesses that share the prefix: keep the best town
    # in the list even when it matched a little more loosely.
    best_town = next((r for r in uniq if r.get("kind") == "Town"), None)
    if best_town is not None and best_town not in result:
        result = result[:7] + [best_town]
    return result