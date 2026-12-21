"""Security gates at gated residential areas (communitygates.py; BNE_COMMUNITY_GATES)."""
import json
import os
import sys
import unittest
from collections import namedtuple
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import communitygates as cg  # noqa: E402
import geodesy  # noqa: E402
import mapgeom  # noqa: E402

Spec = namedtuple("Spec", "width kind oneway dir lanes cls")
LAT0, LON0 = 35.6, 45.45
M_LAT = 1.0 / 111320.0
M_LON = 1.0 / (111320.0 * np.cos(np.radians(LAT0)))


def ll(x, y):
    return [LON0 + x * M_LON, LAT0 + y * M_LAT]


class Key:
    def __init__(self, bounds):
        self._b = bounds

    def bounds(self):
        return self._b


class MD:
    def __init__(self, feats):
        self.feats = feats

    def cell(self, key, layers=(), kind=None):
        return mock.Mock(layers={"land_use": self.feats})


def square(x0, y0, x1, y1):
    ring = np.array([ll(x0, y0), ll(x1, y0), ll(x1, y1), ll(x0, y1), ll(x0, y0)], np.float64)
    return ring


def landuse(tags, ring=None):
    ring = square(0, 0, 100, 100) if ring is None else ring
    feats = mapgeom.build("land_use", np.array(["a"], dtype=object), [(mapgeom.POLYGON, [[ring]])])
    feats.attrs = {"class": mapgeom.text_column(["residential"]), "tags": mapgeom.text_column([json.dumps(tags)])}
    return feats


BIG = Key((LON0 - 1, LAT0 - 1, LON0 + 1, LAT0 + 1))
FRAME = geodesy.EnuFrame(LAT0, LON0, 0.0)
ROAD = [("r1", Spec(6.0, "paved", False, 0, 2, "service"), np.array([[-50.0, 50.0, 0], [150.0, 50.0, 0]]), 0.0)]


class GatedTest(unittest.TestCase):
    def test_tag_rules(self):
        self.assertTrue(cg.gated({"landuse": "residential", "access": "private"}))
        self.assertTrue(cg.gated({"landuse": "residential", "gated": "yes"}))
        self.assertTrue(cg.gated({"landuse": "residential", "residential": "gated_community"}))
        self.assertFalse(cg.gated({"landuse": "residential", "access": "yes"}))
        self.assertFalse(cg.gated({"landuse": "residential", "name": "Sunrise Heights"}))     # (names: only in that mode)
        with mock.patch.object(cg, "NAMES", True):
            self.assertTrue(cg.gated({"landuse": "residential", "name": "Sunrise Heights"}))
            self.assertFalse(cg.gated({"landuse": "farmland", "name": "Sunrise Heights"}))

    def test_a_gate_where_a_road_crosses_the_boundary_open_by_default(self):
        md = MD(landuse({"landuse": "residential", "access": "private"}))
        with mock.patch.object(cg, "ON", True):
            pts = cg.gate_points(md, FRAME, [BIG], ROAD)
        self.assertEqual(len(pts), 2)                     # in at x=0 and out at x=100
        xs = sorted(round(p[0]) for p in pts)
        self.assertEqual(xs, [0, 100])
        self.assertTrue(all(p[2] == "lift_gate" and p[3] == {} for p in pts),
                        "gated residential complexes get boom gates")

    def test_deterministic_and_ids_stable(self):
        md = MD(landuse({"landuse": "residential", "gated": "yes"}))
        with mock.patch.object(cg, "ON", True):
            a = cg.gate_points(md, FRAME, [BIG], ROAD)
            b = cg.gate_points(md, FRAME, [BIG], ROAD)
        self.assertEqual(a, b)

    def test_mapped_gate_nearby_wins(self):
        md = MD(landuse({"landuse": "residential", "access": "private"}))
        mapped = [(1.0, 50.0, "gate", {}, "n1")]
        with mock.patch.object(cg, "ON", True):
            pts = cg.gate_points(md, FRAME, [BIG], ROAD, mapped)
        self.assertEqual([round(p[0]) for p in pts], [100])

    def test_big_roads_and_ungated_areas_get_none(self):
        md = MD(landuse({"landuse": "residential", "access": "private"}))
        trunk = [("r2", Spec(14.0, "paved", False, 0, 4, "primary"), ROAD[0][2], 0.0)]
        with mock.patch.object(cg, "ON", True):
            self.assertEqual(cg.gate_points(md, FRAME, [BIG], trunk), [])
            self.assertEqual(cg.gate_points(MD(landuse({"landuse": "residential"})), FRAME, [BIG], ROAD), [])

    def test_clipped_cell_edge_is_not_a_boundary(self):
        # the polygon's west side is the cell's border: a road crossing there is not an entrance
        md = MD(landuse({"landuse": "residential", "access": "private"}))
        west = LON0 + 0 * M_LON
        key = Key((west, LAT0 - 1, LON0 + 1, LAT0 + 1))
        with mock.patch.object(cg, "ON", True):
            pts = cg.gate_points(md, FRAME, [key], ROAD)
        self.assertEqual([round(p[0]) for p in pts], [100])

    def test_closed_mode_marks_access(self):
        md = MD(landuse({"landuse": "residential", "access": "private"}))
        with mock.patch.object(cg, "ON", True), mock.patch.object(cg, "CLOSED", True):
            pts = cg.gate_points(md, FRAME, [BIG], ROAD)
        self.assertTrue(all(p[3] == {"access": "private"} for p in pts))

    def test_off_is_nothing(self):
        md = MD(landuse({"landuse": "residential", "access": "private"}))
        with mock.patch.object(cg, "ON", False):
            self.assertEqual(cg.gate_points(md, FRAME, [BIG], ROAD), [])

    def test_too_small_polygon_ignored(self):
        small = landuse({"landuse": "residential", "access": "private"}, square(0, 0, 20, 20))
        with mock.patch.object(cg, "ON", True):
            self.assertEqual(cg.gate_points(MD(small), FRAME, [BIG], ROAD), [])


if __name__ == "__main__":
    unittest.main()
