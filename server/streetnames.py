"""Street-name signs for every country (RealNG).

The French street plaques in `frstreets.py` are a surveyed, France-only path. This module is
the general one: at a junction whose arms have different mapped names, it puts a small blade
on the driver's right (or on a suitable wall) with the street's name. It reads only the road
names already in the map cell and uses the shared `signmesh` alphabet, so no texture or
material is made per street.

    BNE_STREET_NAMES=on   (RealNG's launcher/start.py set it on; a hand-set value wins)

The module is scenery, not collision: it returns a mesh for the road tile's `signs` list and
the poles for its props, exactly as `townsigns.place` does. Placement is deterministic: junction
order, arm order and the name's hash choose the board; no time, thread or load order matters.
"""
import logging
import os

import numpy as np

import dmath
import dnp
import geotiles
import signmesh

log = logging.getLogger("earthd.streetnames")

ON = os.environ.get("BNE_STREET_NAMES", "off").strip().lower() in ("on", "1", "true", "yes")
CLASSES = {"residential", "tertiary", "secondary", "unclassified", "living_street"}
MAX_SIGNS = 12
WIDTH_MIN, WIDTH_MAX = 0.95, 2.70
HEIGHT = 0.24
CENTRE_Z = 2.30


def enabled():
    return ON


def _name(names, fid):
    value = names.get(fid) if names else None
    name = str(value or "").strip()
    return "" if name in ("", "None", "null") else name


def _post(line, spec, width, available, paved, obstacles):
    import furniture as f
    from signplacement import span

    length = f._arclen(line)[-1]
    for s in (8.0, 10.0, 14.0, 18.0, 22.0):
        if s + 1.0 > length:
            break
        pts, tangents = f._at(line, np.array([s, s + 12.0, s - 12.0]))
        u = tangents[0]
        normal = np.array([-u[1], u[0]])
        for offset in (1.2, 1.8, 2.5):
            for side in (1.0, -1.0):
                q = pts[0].copy()
                q[:2] += normal * side * (spec.width / 2 + offset)
                if not available(q):
                    continue
                a, _, b = span(q, u, width)
                if paved.visible(a, b, 0.30) and obstacles.post(q, u, width, pts[1:, :2]):
                    return q, u
    return None, None


def place(frame, roads, box, ground=None, obstacles=None, decks=(), names=None, bands=None):
    """(mesh, posts, records) for a road tile, or (None, [], []).

    roads: [(feature id, spec, line, ...)] as roads.build_tile has them; box: the tile's ENU box;
    names: {feature id: street name}; obstacles: signplacement.Context (ground is set on it);
    decks: [(line, half width)] to keep the posts off bridge decks; bands: a mesh exclusion band.
    """
    import furniture as f
    from signplacement import Context, arm_line, pavement

    obstacles = obstacles if obstacles is not None else Context()
    obstacles.ground = ground
    mesh = signmesh.Mesh((box[0], box[1], 0), bands)
    posts, records, corners = [], [], []
    used = set()
    lines = {}
    for fid, _spec, line, *_rest in roads:
        if len(line) > 1:
            lines.setdefault(fid, []).append(np.asarray(line))
    if not lines:
        return None, [], []

    def available(p):
        return (geotiles.box_owns(box, *p[:2])
                and not any(dnp.norm(p[:2] - other) < 3.0 for other in corners))

    paved = None
    for arms in f._arms(roads).values():
        if len({str(a[0]) for a in arms}) < 2:
            continue
        arm_names = {str(a[0]): _name(names, a[0]) for a in arms}
        if len({v.casefold() for v in arm_names.values() if v}) < 2:
            continue
        c = arms[0][3]
        if not geotiles.box_owns(box, *c[:2]):
            continue
        for arm in sorted(arms, key=lambda a: str(a[0])):
            fid, spec, u, c, *_rest = arm
            name = _name(names, fid)
            if (not name or spec.cls not in CLASSES or spec.link or not spec.urban):
                continue
            key = (round(float(c[0]), 1), round(float(c[1]), 1), name.casefold())
            if key in used:
                continue
            used.add(key)
            line = arm_line(lines, arm)
            if line is None:
                continue
            if paved is None:
                paved = pavement([(sp.width / 2, ln) for _fid, sp, ln, *_r in roads]
                                 + [(h, ln) for ln, h in decks])
            width = max(WIDTH_MIN, min(WIDTH_MAX, float(signmesh.advance(name, "din")) * 0.17 + 0.30))
            point, tangent = _post(line, spec, width, available, paved, obstacles)
            if point is None or mesh.excluded(point, width):
                continue
            point[2] = obstacles.z(point, point[2])
            # One board body at the post, lettered on both faces (a driver reaches it from either direction).
            mesh.transform(point, -tangent)
            mesh.panel_body(width, HEIGHT, CENTRE_Z, 0.045)
            for direction in (-tangent, tangent):
                mesh.transform(point, direction)
                mesh.rect(signmesh.BLUE, width, HEIGHT, CENTRE_Z, -0.028)
                mesh.text(name, CENTRE_Z, -0.032, HEIGHT * 0.70, width - 0.16, white=True, uppercase=False,
                          font_key="din")
            posts.append(["fr_street_post", *map(float, point), 0.0, 1.0, 2.49, 0.0])
            records.append({"id": "street:" + str(fid), "name": name, "source": "mapped-road-name",
                            "mount": "post", "pos": point.tolist()})
            corners.append(point[:2])
            if len(records) >= MAX_SIGNS:
                return mesh if mesh.t else None, posts, records
    return (mesh if mesh.t else None), posts, records