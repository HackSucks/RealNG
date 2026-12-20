"""RealNG local search: the map's own towns and nearby places for the world map's search box.

The outside geocoders (Photon, Nominatim, Wikipedia, Wikidata) still answer, but they are not always there
(Photon refuses the app, an offline session has none) and they often return a city's article rather than the
village or the named place the player typed. This module reads the map data the server already has:

- Overture's `divisions` towns/villages/hamlets through `placenames.PlaceNames.search`;
- Overture's `places` (POIs: restaurants, shops, service stations, and so on) in the map cells around the
  player, so a specific place is found;
- Overture's `land_use` named areas (neighbourhoods, construction sites, parks, industrial and residential
  areas), so a named area such as a district is found even when it is not a POI.

`full` is the player's Enter: only then are missing cells fetched (a typing search reads what is on disk, so it
stays fast and never holds a road request). Every result has the geocode result shape plus `local: True`.
"""
import logging
import re

import dmath
import dnp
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
AREA_LIMIT = 6
NAME_MIN_SCORE = 0.62           # (a local name in another spelling: Silêmanî / Sulaimani / Sulaymaniah)
_ALIAS_SPLIT = re.compile(r"\s+[-–—|/;·]\s+|[()]")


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
        return dnp.sq(clat - lat) + dnp.sq((clon - lon) * dmath.cos(dmath.radians(lat)))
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


def name_score(q, name):
    """How well q matches a map name or one of its language / branch parts, 0..1. Overture names often carry
    a second language after " - " or a branch in parentheses; matching each part keeps the first language from
    diluting the score of a query in the other. Pure."""
    best = 0.0
    for part in [str(name or "")] + _ALIAS_SPLIT.split(str(name or "")):
        part = part.strip()
        if len(part) < geocode.MIN_CHARS:
            continue
        score = max(geocode.match(q, part), geocode.fuzzy(q, part))
        if score > best:
            best = score
    return best


def _area_label(cls, subtype):
    """Readable kind of a land-use area, e.g. "construction area" or "park". Pure."""
    cls = str(cls or "").strip().replace("_", " ")
    subtype = str(subtype or "").strip().replace("_", " ")
    word = cls or subtype or "area"
    if word in ("construction", "residential", "commercial", "industrial", "retail", "institutional",
                "recreation", "recreation ground", "urban", "rural"):
        word += " area"
    return word


def _cell_layers(md, key, layers, full, kind):
    """The asked layers of one cell: while typing only layers already on disk (never fetch); on Enter missing ones
    are fetched (kind). A failing layer is left out without losing the others."""
    if not full:
        have = []
        for layer in layers:
            try:
                if md.has(key, layer):
                    have.append(layer)
            except Exception:
                pass
        layers = tuple(have)
        if not layers:
            return {}
    try:
        cell = md.cell(key, layers=layers, kind=kind)
        return cell.layers or {}
    except Exception as ex:
        log.debug("local search: cell %s %s: %s: %s", key, ",".join(layers), type(ex).__name__, ex)
        if len(layers) == 1:
            return {}
    out = {}
    for layer in layers:
        try:
            out[layer] = md.cell(key, layers=(layer,), kind=kind).layers.get(layer)
        except Exception as ex:
            log.debug("local search: cell %s %s: %s: %s", key, layer, type(ex).__name__, ex)
    return out


def _valid_point(plat, plon):
    try:
        plat, plon = float(plat), float(plon)
    except (TypeError, ValueError):
        return None
    if plat != plat or plon != plon or not (-90.0 <= plat <= 90.0 and -180.0 <= plon <= 180.0):
        return None
    return plat, plon


def areas(md, q, lat, lon, radius_m, limit, full, kind="demand"):
    """Overture's named land-use areas around (lat, lon) matching q: [{name, detail, kind: "Area", ...}]."""
    out = []
    for key in _cells(lat, lon, radius_m, TYPING_CELLS if not full else FULL_CELLS):
        layer = _cell_layers(md, key, ("land_use",), full, kind).get("land_use")
        if layer is None:
            continue
        n = len(layer)
        attrs = layer.attrs
        names = attrs.get("name", [""] * n)
        cxs = attrs.get("cx", [None] * n)
        cys = attrs.get("cy", [None] * n)
        classes = attrs.get("class", [""] * n)
        subtypes = attrs.get("subtype", [""] * n)
        for i in range(n):
            name = str(names[i] or "").strip() if names[i] == names[i] else ""
            if not name:
                continue
            score = name_score(q, name)
            if score < NAME_MIN_SCORE:
                continue
            point = _valid_point(cys[i], cxs[i])
            if point is None:
                continue
            plat, plon = point
            dist = geocode.km(lat, lon, plat, plon)
            label = _area_label(classes[i], subtypes[i])
            detail = " · ".join(v for v in (label, f"{dist:.1f} km") if v)
            out.append({"name": name, "detail": detail, "kind": "Area", "lat": plat, "lon": plon,
                        "score": score, "local": True, "distance": float(dist)})
    out.sort(key=lambda r: (-r["score"], r["distance"], r["name"]))
    seen, uniq = set(), []
    for r in out:               # (two polygons of one named area: the nearest one)
        key = geocode.fold(r["name"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
        if len(uniq) >= limit:
            break
    return uniq


def pois(md, q, lat, lon, radius_m, limit, full, kind="demand"):
    """Overture's named places in the cells around (lat, lon) matching q: [{name, detail, kind, lat, lon, ...}]."""
    out = []
    for key in _cells(lat, lon, radius_m, TYPING_CELLS if not full else FULL_CELLS):
        layer = _cell_layers(md, key, ("places",), full, kind).get("places")
        if layer is None:
            continue
        n = len(layer)
        attrs = layer.attrs
        names = attrs.get("name", [""] * n)
        brands = attrs.get("brand_name", [""] * n)
        cats = attrs.get("taxonomy", [""] * n)
        basics = attrs.get("basic_category", [""] * n)
        status = attrs.get("operating_status", [""] * n)
        lats = attrs.get("cy", [None] * n)
        lons = attrs.get("cx", [None] * n)
        for i in range(n):
            name = str(names[i] or "").strip()
            brand = str(brands[i] or "").strip()
            label = name or brand
            if not label:
                continue
            if str(status[i] or "").lower() in ("closed", "permanently_closed"):
                continue
            score = max(name_score(q, name), name_score(q, brand))
            if score < NAME_MIN_SCORE:
                continue
            point = _valid_point(lats[i], lons[i])
            if point is None:
                continue
            plat, plon = point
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
    try:
        md = getattr(server, "mapdata", None)
        if md is not None:
            out += areas(md, q, lat, lon, radius, AREA_LIMIT, full, kind="demand" if full else "background")
    except Exception as ex:
        log.debug("local search: areas: %s: %s", type(ex).__name__, ex)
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