"""tools/build_billboards.py: Overpass replies to the extract billboardsource reads (no network)."""
import os
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import billboardsource
import build_billboards as tool
import mapcells

REPLY = {"elements": [
    {"type": "node", "id": 5, "lat": 35.6, "lon": 45.4},
    {"type": "way", "id": 9, "center": {"lat": 35.61, "lon": 45.41}},
    {"type": "relation", "id": 1},
    {"type": "node", "id": 5, "lat": 35.6, "lon": 45.4},
]}


class BuildTest(unittest.TestCase):
    def test_points_and_merge_are_sorted_unique_and_ways_negative(self):
        lat, lon, ids = tool.merge(None, tool.points(REPLY))
        self.assertEqual(list(ids), [5, -9])
        self.assertTrue(np.all(np.diff(lat) >= 0))
        lat2, _lon2, ids2 = tool.merge((lat, lon, ids), [(10.0, 20.0, 7)])
        self.assertEqual(sorted(ids2), [-9, 5, 7])
        self.assertEqual(float(lat2[0]), 10.0)

    def test_source_reads_what_the_tool_writes(self):
        lat, lon, ids = tool.merge(None, tool.points(REPLY))
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "b.npz")
            np.savez(path, lat=lat, lon=lon, id=ids)
            keys = mapcells.cells_for_points(np.array([35.6]), np.array([45.4]))
            got = billboardsource.Source(path).cells(keys)
            self.assertEqual(sum(len(g) for g in got), 1)


if __name__ == "__main__":
    unittest.main()
