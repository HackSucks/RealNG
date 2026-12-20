"""Per-building look overrides (buildinglooks.py, tools/building_look.py)."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "tools"))

import buildinglooks as bl  # noqa: E402
import building_look  # noqa: E402
import geodesy  # noqa: E402

LAT0, LON0 = 35.6, 45.45
FRAME = geodesy.EnuFrame(LAT0, LON0, 0.0)
M_LAT = 1 / 111320.0
M_LON = 1 / (111320.0 * np.cos(np.radians(LAT0)))
SQ = (np.array([0, 20, 20, 0, 0.0]), np.array([0, 0, 20, 20, 0.0]))     # a 20 m footprint, ENU


def at_xy(x, y):
    return {"lat": LAT0 + y * M_LAT, "lon": LON0 + x * M_LON}


class Env:
    def __init__(self, doc):
        self.doc = doc

    def __enter__(self):
        self.d = tempfile.TemporaryDirectory()
        p = os.path.join(self.d.name, "looks.json")
        with open(p, "w") as f:
            json.dump(self.doc, f)
        self.p = mock.patch.dict(os.environ, {"BNE_BUILDING_LOOKS": p})
        self.p.start()
        bl._memo.clear()
        return p

    def __exit__(self, *a):
        self.p.stop()
        self.d.cleanup()
        bl._memo.clear()


class LooksTest(unittest.TestCase):
    def test_point_in_footprint_sets_values_and_marks(self):
        doc = {"looks": [{"name": "block A", **at_xy(10, 10), "set": {"facade_color": "#d8c3a5", "num_floors": 9}}]}
        with Env(doc):
            got = bl.apply({"num_floors": 3.0, "roof_shape": "flat"}, FRAME, *SQ)
            self.assertEqual((got["facade_color"], got["num_floors"], got["roof_shape"]), ("#d8c3a5", 9.0, "flat"))
            self.assertEqual(got["_look"], "block A")
            far = (SQ[0] + 100, SQ[1])
            at = {"num_floors": 3.0}
            self.assertIs(bl.apply(at, FRAME, *far), at)

    def test_radius_matches_a_complex_and_id_matches_one(self):
        doc = {"looks": [{"name": "c", **at_xy(50, 10), "radius_m": 60, "set": {"roof_color": "red"}},
                         {"name": "i", "id": "abc", "set": {"height": 31}}]}
        with Env(doc):
            self.assertEqual(bl.apply({}, FRAME, *SQ)["roof_color"], "red")            # centre 10,10: 40 m from 50,10
            far = (SQ[0] + 500, SQ[1])
            self.assertNotIn("roof_color", bl.apply({}, FRAME, *far))
            self.assertEqual(bl.apply({}, FRAME, *far, ids=("abc",))["height"], 31.0)

    def test_invalid_entries_dropped_and_identity(self):
        with Env({"looks": [{"set": {"facade_color": "x"}}, {"lat": 1, "lon": 2, "set": {"bogus": 1}},
                            {"lat": 1, "lon": 2, "set": {"height": "tall"}}]}):
            self.assertEqual(bl.load()[0], [])
            self.assertIsNone(bl.identity())
        with Env({"looks": [{"lat": 1, "lon": 2, "set": {"height": 10}}]}):
            a = bl.identity()
            self.assertIsNotNone(a)
        with Env({"looks": [{"lat": 1, "lon": 2, "set": {"height": 11}}]}):
            self.assertNotEqual(bl.identity(), a)

    def test_no_file_changes_nothing(self):
        with mock.patch.dict(os.environ, {"BNE_BUILDING_LOOKS": "none"}):
            bl._memo.clear()
            self.assertIsNone(bl.identity())
            at = {"a": 1}
            self.assertIs(bl.apply(at, FRAME, *SQ), at)

    def test_tool_adds_lists_removes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "l.json")
            self.assertEqual(building_look.main(["add", "--file", p, "--name", "x", "--lat", "35.6", "--lon", "45.4",
                                                 "--radius", "50", "--facade-color", "#aabbcc", "--floors", "8"]), 0)
            doc = json.load(open(p))
            self.assertEqual(doc["looks"][0]["set"], {"facade_color": "#aabbcc", "num_floors": 8.0})
            building_look.main(["add", "--file", p, "--name", "x", "--lat", "35.6", "--lon", "45.4",
                                "--roof-color", "red"])
            self.assertEqual(len(json.load(open(p))["looks"]), 1)            # the same name replaces
            building_look.main(["remove", "--file", p, "--name", "x"])
            self.assertEqual(json.load(open(p))["looks"], [])

    def test_dominant_colour_from_a_photo(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow missing")
        with tempfile.TemporaryDirectory() as d:
            img = Image.new("RGB", (64, 64), (200, 170, 130))
            img.paste((10, 10, 10), (0, 0, 20, 64))            # windows' dark stripe is skipped
            p = os.path.join(d, "w.jpg")
            img.save(p, quality=95)
            h = building_look.dominant_colour(p)
            r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
            self.assertLess(abs(r - 200) + abs(g - 170) + abs(b - 130), 40)


if __name__ == "__main__":
    unittest.main()
