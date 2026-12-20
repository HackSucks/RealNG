"""Wall colours from street photos (streetlooks.py): the geometry, the colour, the freeze, the fill order. No network."""
import json
import math
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import buildinglooks  # noqa: E402
import geodesy  # noqa: E402
import streetlooks as sl  # noqa: E402

LAT0, LON0 = 35.6, 45.45
FRAME = geodesy.EnuFrame(LAT0, LON0, 0.0)
M_LAT = 1 / 111320.0
M_LON = 1 / (111320.0 * math.cos(math.radians(LAT0)))
SQ = (np.array([0, 20, 20, 0, 0.0]), np.array([0, 0, 20, 20, 0.0]))        # 20 m x 20 m, ENU
CLAT, CLON = LAT0 + 10 * M_LAT, LON0 + 10 * M_LON
RING = np.column_stack([LAT0 + SQ[1] * M_LAT, LON0 + SQ[0] * M_LON])


def photo(dx, dy, heading, **kw):
    return {"id": kw.pop("id", "p"), "lat": CLAT + dy * M_LAT, "lon": CLON + dx * M_LON, "heading": heading,
            "pano": False, "url": "u", "year": 2022, **kw}


class GeometryTest(unittest.TestCase):
    def test_picks_photos_facing_the_building_from_the_right_range(self):
        ok = photo(0, -30, 0.0, id="a")                       # 30 m south, looking north at it
        behind = photo(0, -30, 180.0, id="b")                 # looking away
        far = photo(0, -200, 0.0, id="c")
        near = photo(0, -3, 0.0, id="d")                      # inside the footprint's own reach
        pano = photo(0, -30, 0.0, id="e", pano=True)
        side = photo(0, -30, 60.0, id="f")                    # building 60 degrees off the axis
        got = sl.pick_photos([ok, behind, far, near, pano, side], CLAT, CLON, RING)
        self.assertEqual([g[0]["id"] for g in got], ["a"])
        self.assertAlmostEqual(got[0][2], 0.0, delta=0.5)

    def test_at_most_three_nearest_first(self):
        ps = [photo(0, -20 - 5 * i, 0.0, id=str(i)) for i in range(6)]
        got = sl.pick_photos(ps, CLAT, CLON, RING)
        self.assertEqual([g[0]["id"] for g in got], ["0", "1", "2"])

    def test_crop_follows_the_bearing_and_stays_in_the_picture(self):
        x0, y0, x1, y1 = sl.crop_box(256, 192, 30.0, 0.0, 14.0)
        self.assertLess(abs((x0 + x1) / 2 - 128), 3)
        self.assertEqual((y0, y1), (int(0.30 * 192), int(0.52 * 192)))
        l = sl.crop_box(256, 192, 30.0, -20.0, 14.0)
        r = sl.crop_box(256, 192, 30.0, 20.0, 14.0)
        self.assertLess(l[0] + l[2], r[0] + r[2])
        edge = sl.crop_box(256, 192, 30.0, 28.0, 14.0)
        self.assertLessEqual(edge[2], 256)


class ColourTest(unittest.TestCase):
    def test_wall_among_sky_and_leaves(self):
        wall = np.tile(np.array([200, 170, 130], np.uint8), (60, 1))
        sky = np.tile(np.array([170, 200, 240], np.uint8), (20, 1))
        leaf = np.tile(np.array([60, 120, 50], np.uint8), (20, 1))
        got = sl.wall_colour(np.vstack([wall, sky, leaf]))
        self.assertLess(sum(abs(a - b) for a, b in zip(got, (200, 170, 130))), 30)

    def test_mostly_sky_gives_none(self):
        sky = np.tile(np.array([170, 200, 240], np.uint8), (100, 1))
        self.assertIsNone(sl.wall_colour(sky))

    def test_white_wall_is_kept(self):
        self.assertIsNotNone(sl.wall_colour(np.tile(np.array([235, 232, 228], np.uint8), (50, 1))))

    def test_combine_is_the_median(self):
        self.assertEqual(sl.combine([(200, 0, 0), (100, 0, 0), (110, 0, 0), None]), "#6e0000")
        self.assertIsNone(sl.combine([None]))


class ParseTest(unittest.TestCase):
    def test_images_reply(self):
        doc = {"data": [
            {"id": "1", "computed_geometry": {"coordinates": [45.4, 35.6]}, "computed_compass_angle": 90,
             "thumb_256_url": "https://x/1.jpg", "is_pano": False, "captured_at": 1700000000000},
            {"id": "2", "computed_geometry": {"coordinates": [45.4, 35.6]}, "thumb_256_url": "u"},               # no heading
            {"id": "3", "computed_geometry": {"coordinates": [45.4, 35.6]}, "compass_angle": 10,
             "thumb_256_url": "u", "captured_at": 1000000000000},                                                # 2001
            {"id": "4"}]}
        got = sl.parse_images(doc)
        self.assertEqual([g["id"] for g in got], ["1"])
        self.assertEqual(got[0]["heading"], 90.0)
        self.assertEqual(sl.parse_images(None), [])


class StateTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        for k, v in (("_snap", {}), ("_digest", None), ("_queue", {}), ("_seen", set()), ("ON", False)):
            p = mock.patch.object(sl, k, v)
            p.start()
            self.addCleanup(p.stop)

    def test_configure_freezes_and_keys(self):
        env = {k: v for k, v in os.environ.items() if k != "MAPILLARY_TOKEN"}
        with mock.patch.dict(os.environ, {**env, "MAPILLARY_TOKEN": "MLY|x"}), mock.patch.object(sl, "MODE_ON", True):
            self.assertTrue(sl.configure(self.d.name))
            self.assertIsNone(sl.identity())
            os.makedirs(os.path.join(self.d.name, "streetlooks"))
            with open(os.path.join(self.d.name, "streetlooks", "1_2.json"), "w") as f:
                json.dump({"v": 1, "c": {"b1": ["#aabbcc", 1.0], "b2": [None, 1.0]}}, f)
            self.assertIsNone(sl.identity())                         # frozen: a file written later is not seen
            sl.configure(self.d.name)
            self.assertEqual(sl.lookup("b1"), "#aabbcc")
            self.assertIsNone(sl.lookup("b2"))
            a = sl.identity()
            self.assertIsNotNone(a)
            sl.configure(self.d.name)
            self.assertEqual(sl.identity(), a)

    def test_no_token_means_off(self):
        env = {k: v for k, v in os.environ.items() if k != "MAPILLARY_TOKEN"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sl, "MODE_ON", True), \
                mock.patch.object(sl, "TOKEN_FILE", os.path.join(self.d.name, "none")):
            self.assertFalse(sl.configure(self.d.name))

    def test_sampler_writes_a_colour_and_remembers_a_miss(self):
        sl._dir = os.path.join(self.d.name, "streetlooks")
        photos = [photo(0, -30, 0.0, id="a")]
        wall = np.tile(np.array([200, 170, 130], np.uint8), (400, 1)).reshape(20, 20, 3)
        with mock.patch.object(sl, "ON", True), mock.patch.object(sl, "_photos_in", return_value=photos), \
                mock.patch.object(sl, "_pixels", return_value=wall), mock.patch.object(sl.time, "sleep"):
            sl.want("w1", FRAME, *SQ)
            sl.want("w1", FRAME, *SQ)                               # once
            sl.want("tiny", FRAME, np.array([0, 3, 3, 0, 0.0]), np.array([0, 0, 3, 3, 0.0]))     # a shed: not asked
            self.assertEqual(list(sl._queue), ["w1"])
            sl._thread.join(5)
            doc = sl._read(sl._cell_of(CLAT, CLON))
            self.assertEqual(doc["c"]["w1"][0][:2], "#c")
        with mock.patch.object(sl, "ON", True), mock.patch.object(sl, "_photos_in", return_value=[]), \
                mock.patch.object(sl.time, "sleep"):
            sl._queue["w2"] = (CLAT, CLON, RING)
            sl._run()
        self.assertIsNone(sl._read(sl._cell_of(CLAT, CLON))["c"]["w2"][0])


class FillOrderTest(unittest.TestCase):
    def test_street_colour_only_where_none_is_mapped_and_manual_wins(self):
        with mock.patch.object(sl, "ON", True), mock.patch.object(sl, "_snap", {"w1": "#112233"}), \
                mock.patch.object(buildinglooks, "load", return_value=([], None)):
            got = buildinglooks.apply({"facade_color": None}, FRAME, *SQ, ids=("w1",))
            self.assertEqual(got["facade_color"], "#112233")
            mapped = {"facade_color": "#ffffff"}
            self.assertIs(buildinglooks.apply(mapped, FRAME, *SQ, ids=("w1",)), mapped)
            nan = {"facade_color": float("nan")}
            self.assertEqual(buildinglooks.apply(nan, FRAME, *SQ, ids=("w1",))["facade_color"], "#112233")
            ent = {"name": "m", "lat": CLAT, "lon": CLON, "radius_m": 0.0, "id": None, "set": {"facade_color": "#abcdef"}}
            with mock.patch.object(buildinglooks, "load", return_value=([ent], "d")):
                self.assertEqual(buildinglooks.apply({}, FRAME, *SQ, ids=("w1",))["facade_color"], "#abcdef")

    def test_unknown_building_is_queued_off_is_not(self):
        with mock.patch.object(sl, "ON", True), mock.patch.object(sl, "_snap", {}), \
                mock.patch.object(sl, "want") as want, mock.patch.object(buildinglooks, "load", return_value=([], None)):
            buildinglooks.apply({}, FRAME, *SQ, ids=("w9",))
            want.assert_called_once()
        with mock.patch.object(sl, "ON", False), mock.patch.object(sl, "want") as want, \
                mock.patch.object(buildinglooks, "load", return_value=([], None)):
            at = {}
            self.assertIs(buildinglooks.apply(at, FRAME, *SQ, ids=("w9",)), at)
            want.assert_not_called()


if __name__ == "__main__":
    unittest.main()
