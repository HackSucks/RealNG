"""Street-name blades at junctions (server/streetnames.py). Pure: a synthetic four-way junction."""
import os
import sys
import unittest
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import streetnames  # noqa: E402


def spec(cls="residential", width=6.0, **kw):
    return SimpleNamespace(cls=cls, link=False, urban=True, width=width, kmh=30.0, **kw)


def roads(names):
    """A four-way junction at (50, 0): one part per arm, as roads.build_tile has them."""
    sp = spec()
    n = names
    return [
        ("a", sp, np.array([[0.0, 0.0, 0.0], [50.0, 0.0, 0.0]]), None),
        ("a", sp, np.array([[50.0, 0.0, 0.0], [100.0, 0.0, 0.0]]), None),
        ("b", sp, np.array([[50.0, -50.0, 0.0], [50.0, 0.0, 0.0]]), None),
        ("b", sp, np.array([[50.0, 0.0, 0.0], [50.0, 50.0, 0.0]]), None),
    ]


class StreetNamesTest(unittest.TestCase):
    def test_names_a_junction(self):
        mesh, posts, records = streetnames.place(
            None, roads({}), (-200, -200, 200, 200), names={"a": "First Street", "b": "Second Street"})
        self.assertIsNotNone(mesh)
        self.assertEqual(len(records), 2)
        self.assertEqual(len(posts), 2)
        self.assertEqual({r["name"] for r in records}, {"First Street", "Second Street"})
        self.assertTrue(all(r["mount"] == "post" for r in records))
        self.assertGreater(len(mesh.p), 100)

    def test_same_name_on_both_arms_is_no_junction_sign(self):
        mesh, posts, records = streetnames.place(
            None, roads({}), (-200, -200, 200, 200), names={"a": "Same Street", "b": "same street"})
        self.assertIsNone(mesh)
        self.assertEqual(posts, [])
        self.assertEqual(records, [])

    def test_outside_the_boxes_is_left_out(self):
        mesh, posts, records = streetnames.place(
            None, roads({}), (300, 300, 400, 400), names={"a": "First Street", "b": "Second Street"})
        self.assertIsNone(mesh)
        self.assertEqual(records, [])

    def test_deterministic(self):
        first = streetnames.place(
            None, roads({}), (-200, -200, 200, 200), names={"a": "First Street", "b": "Second Street"})
        second = streetnames.place(
            None, roads({}), (-200, -200, 200, 200), names={"a": "First Street", "b": "Second Street"})
        self.assertEqual(first[2], second[2])
        np.testing.assert_allclose(first[0].p, second[0].p)

    def test_only_named_minor_urban_arms(self):
        sp = spec(cls="footway")
        r = [
            ("a", sp, np.array([[0.0, 0.0, 0.0], [50.0, 0.0, 0.0]]), None),
            ("a", sp, np.array([[50.0, 0.0, 0.0], [100.0, 0.0, 0.0]]), None),
            ("b", sp, np.array([[50.0, -50.0, 0.0], [50.0, 0.0, 0.0]]), None),
            ("b", sp, np.array([[50.0, 0.0, 0.0], [50.0, 50.0, 0.0]]), None),
        ]
        mesh, _posts, records = streetnames.place(
            None, r, (-200, -200, 200, 200), names={"a": "First Street", "b": "Second Street"})
        self.assertIsNone(mesh)
        self.assertEqual(records, [])


if __name__ == "__main__":
    unittest.main()