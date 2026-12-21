"""Security gates at the entrances of gated residential areas (BNE_COMMUNITY_GATES).

drivefeat draws a gate only where one is mapped as an infrastructure point. Most gated apartment complexes and
compounds are mapped as a residential polygon with access=private (or gated=yes), with no gate node at the road
that enters it, so they had no gate at all. Here, where a driveable road crosses the boundary of such a polygon,
a boom gate (barrier=lift_gate, the yellow cabinet and striped boom) is made at the crossing and handed to
drivefeat.barrier_rows with the mapped points: the same road test, the same edge placement, the same models. Open
by default (the boom raised): a gate across a road the AI drives is never closed, and a player is not locked out of
a complex either. Residential complexes commonly have vehicle boom barriers rather than double-leaf gates; mapped
residential gates (barrier=gate / swing_gate) still get the pillars and wrought-iron leaves.

  BNE_COMMUNITY_GATES=off      none (the upstream behaviour)
  BNE_COMMUNITY_GATES=on       polygons tagged as gated: gated=yes, residential=gated_community, or
                               landuse=residential with access private / permit / residents
  BNE_COMMUNITY_GATES=names    on, and residential polygons whose name says compound, gated, residence, heights ...
  BNE_COMMUNITY_GATES=closed   like names, the boom down on a road the AI does not drive (driveways, service roads)

A mapped gate within MAPPED_NEAR_M of a crossing is kept as the only one. A polygon edge made by cutting the layer
at a map cell's border is not a boundary (the layer is clipped): crossings there are ignored.
"""
import json
import logging
import os

import numpy as np

import dnp
import mapgeom

log = logging.getLogger("earthd.communitygates")

_MODE = os.environ.get("BNE_COMMUNITY_GATES", "off").strip().lower()
ON = _MODE in ("on", "1", "true", "yes", "names", "closed")
NAMES = _MODE in ("names", "closed")
CLOSED = _MODE == "closed"

ROAD_CLASSES = ("residential", "service", "unclassified", "living_street", "tertiary")
GATED_ACCESS = ("private", "permit", "residents")
GATED_RESIDENTIAL = ("gated_community", "gated", "compound")
NAME_WORDS = ("compound", "gated", "residence", "residences", "residential complex", "heights", "villas", "villa city",
              "apartments", "towers", "community", "mujamma", "mujama", "مجمع", "کۆمەڵگە", "کۆمەلگە")
MIN_AREA_M2 = 2000.0
MAX_AREA_M2 = 4.0e6
MAPPED_NEAR_M = 20.0
MERGE_M = 12.0
CLIP_TOL_DEG = 2e-6
GATE_CLASSES = ("gate", "lift_gate", "swing_gate")


def gated(tags):
    """Does a residential feature's source tags (lower-case dict) say it is a gated area? Pure."""
    if not isinstance(tags, dict):
        return False
    if str(tags.get("gated", "")).lower() in ("yes", "true", "1"):
        return True
    res = str(tags.get("residential", "")).lower()
    if res in GATED_RESIDENTIAL:
        return True
    landuse = str(tags.get("landuse", "")).lower()
    if landuse == "residential" and str(tags.get("access", "")).lower() in GATED_ACCESS:
        return True
    if NAMES and landuse == "residential":
        name = " ".join(str(tags.get(k, "")) for k in ("name", "name:en", "alt_name")).lower()
        return any(w in name for w in NAME_WORDS)
    return False


def _tags_of(feats, i):
    col = feats.attrs.get("tags")
    if col is None or i >= len(col):
        return {}
    try:
        got = json.loads(str(col[i]))
    except (TypeError, ValueError):
        return {}
    return {str(k).lower(): v for k, v in got.items()} if isinstance(got, dict) else {}


def _is_residential(feats, i, tags):
    cls = feats.attrs.get("class")
    c = str(cls[i]).strip().lower() if cls is not None and i < len(cls) else ""
    return c == "residential" or str(tags.get("landuse", "")).lower() == "residential" or bool(tags.get("gated"))


def _edges(feats, frame, i, bounds):
    """(a (n, 2), b (n, 2)) ENU edges of polygon i's outer rings, without the edges cut by the cell border."""
    a_all, b_all = [], []
    lon0, lat0, lon1, lat1 = bounds
    for part in feats.parts(int(i)):
        if not part:
            continue
        ring = np.asarray(part[0], np.float64)
        if len(ring) < 4:
            continue
        e, n = mapgeom.enu_xy(feats, frame, ring)
        xy = np.column_stack([np.asarray(e, np.float64), np.asarray(n, np.float64)])
        a, b = xy[:-1], xy[1:]
        lo, la = ring[:, 0], ring[:, 1]
        cut = np.zeros(len(ring) - 1, bool)
        for v in (lon0, lon1):
            cut |= (np.abs(lo[:-1] - v) < CLIP_TOL_DEG) & (np.abs(lo[1:] - v) < CLIP_TOL_DEG)
        for v in (lat0, lat1):
            cut |= (np.abs(la[:-1] - v) < CLIP_TOL_DEG) & (np.abs(la[1:] - v) < CLIP_TOL_DEG)
        a_all.append(a[~cut])
        b_all.append(b[~cut])
    if not a_all:
        return None
    return np.concatenate(a_all), np.concatenate(b_all)


def _area(a, b):
    return abs(float(np.sum(a[:, 0] * b[:, 1] - b[:, 0] * a[:, 1]))) * 0.5


def gated_edges(md, frame, keys):
    """[(fid, a (n, 2), b (n, 2), box)] of the gated polygons' boundary edges in the cells (each id's pieces joined)."""
    pieces = {}
    for key in keys:
        try:
            feats = md.cell(key, layers=("land_use",), kind="demand").layers.get("land_use")
        except Exception:
            continue
        if feats is None or not len(getattr(feats, "kind", ())):
            continue
        bounds = key.bounds()
        ids = getattr(feats, "ids", None)
        for i in range(len(feats.kind)):
            if int(feats.kind[i]) != mapgeom.POLYGON:
                continue
            tags = _tags_of(feats, i)
            if not _is_residential(feats, i, tags) or not gated(tags):
                continue
            ed = _edges(feats, frame, i, bounds)
            if ed is None:
                continue
            fid = str(ids[i]) if ids is not None else f"land_use:{i}"
            pieces.setdefault(fid, []).append(ed)
    out = []
    for fid in sorted(pieces):
        a = np.concatenate([p[0] for p in pieces[fid]])
        b = np.concatenate([p[1] for p in pieces[fid]])
        if len(pieces[fid]) == 1 and not MIN_AREA_M2 <= _area(a, b) <= MAX_AREA_M2:
            continue        # (a whole polygon too small or too big to be a complex; clipped pieces are not whole)
        pts = np.concatenate([a, b])
        out.append((fid, a, b, (pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max())))
    return out


def crossings(line, a, b):
    """[(x, y)] where the polyline (k, >= 2) crosses the edges a -> b, in order along the line."""
    p = np.asarray(line, np.float64)[:, :2]
    if len(p) < 2 or len(a) == 0:
        return []
    p0, r = p[:-1][:, None, :], (p[1:] - p[:-1])[:, None, :]
    e0, s = a[None, :, :], (b - a)[None, :, :]
    den = r[..., 0] * s[..., 1] - r[..., 1] * s[..., 0]
    qp = e0 - p0
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (qp[..., 0] * s[..., 1] - qp[..., 1] * s[..., 0]) / den
        u = (qp[..., 0] * r[..., 1] - qp[..., 1] * r[..., 0]) / den
    hit = (den != 0) & (t >= 0) & (t <= 1) & (u >= 0) & (u <= 1)
    out = []
    for i, j in zip(*np.nonzero(hit)):
        out.append((float(t[i, j]) + int(i), float(p0[i, 0, 0] + t[i, j] * r[i, 0, 0]),
                    float(p0[i, 0, 1] + t[i, j] * r[i, 0, 1])))
    out.sort()
    return [(x, y) for _k, x, y in out]


def gate_points(md, frame, keys, roads, mapped=()):
    """drivefeat.infra_points-shaped [(x, y, "lift_gate", tags, id)] of the boom gates at gated areas' road entrances.
    roads: build_tile's roads_out rows (fid, spec, pts, lon); mapped: the mapped infra points (a gate near a
    crossing is theirs)."""
    if not ON or not roads:
        return []
    polys = gated_edges(md, frame, keys)
    if not polys:
        return []
    fixed = [(p[0], p[1]) for p in mapped if p[2] in GATE_CLASSES]
    found = []
    for rid, spec, pts, _lon in roads:
        if str(getattr(spec, "cls", "")) not in ROAD_CLASSES or len(pts) < 2:
            continue
        xy = np.asarray(pts, np.float64)[:, :2]
        rbox = (xy[:, 0].min(), xy[:, 1].min(), xy[:, 0].max(), xy[:, 1].max())
        for pid, a, b, box in polys:
            if rbox[0] > box[2] or rbox[2] < box[0] or rbox[1] > box[3] or rbox[3] < box[1]:
                continue
            for x, y in crossings(xy, a, b):
                found.append((pid, x, y))
    out, kept = [], []
    for pid, x, y in sorted(found, key=lambda f: (f[0], round(f[1], 1), round(f[2], 1))):
        if any(dnp.sq(x - fx) + dnp.sq(y - fy) < dnp.sq(MAPPED_NEAR_M) for fx, fy in fixed):
            continue
        if any(dnp.sq(x - kx) + dnp.sq(y - ky) < dnp.sq(MERGE_M) for kx, ky in kept):
            continue
        kept.append((x, y))
        tags = {"access": "private"} if CLOSED else {}
        out.append((x, y, "lift_gate", tags,
                    f"community-gate-{pid}-{int(round(x * 10))}-{int(round(y * 10))}"))
    return out
