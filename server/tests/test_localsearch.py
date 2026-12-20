"""localsearch: Overture's named areas around the player in the map's search box (RealNG).

A named district is often not a town (dividing line) nor a POI (places) but a land-use polygon: "Sulaymaniah
Heights" in Sulaymaniyah is mapped as a construction area named "Sulaimani Heights" and the residential area
بەرزاییەکانی سلێمانی beside it. Typing reads only cells already on disk; Enter may fetch missing ones.
"""
import sys
import types
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import geocode  # noqa: E402
import localsearch  # noqa: E402

LAT, LON = 35.6069, 45.4518


class Layer:
    def __init__(self, **attrs):
        self.attrs = {k: np.array(v) for k, v in attrs.items()}

    def __len__(self):
        return len(next(iter(self.attrs.values()))) if self.attrs else 0


class FakeMD:
    def __init__(self, layers, have=()):
        self.layers = layers
        self.have = set(have)
        self.calls = []

    def has(self, key, layer):
        return layer in self.have

    def cell(self, key, layers=(), kind="demand"):
        self.calls.append((key, tuple(layers), kind))
        return types.SimpleNamespace(layers={layer: self.layers[layer] for layer in layers if layer in self.layers})


class FakePN:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.asked = []

    def search(self, q, lat, lon, radius_m=12000.0, limit=8, fetch=True, kind="background"):
        self.asked.append((q, fetch, kind))
        return list(self.rows)


class FakeServer:
    def __init__(self, md, pn=None):
        self.mapdata = md
        self._pn = pn or FakePN()

    def place_names(self):
        return self._pn


def land_use():
    return Layer(
        name=["", "Sulaimani Heights", "Sulaimani Heights", "بەرزاییەکانی سلێمانی", "بەرزاییەکانی سلێمانی"],
        class_=["residential", "construction", "construction", "residential", "industrial"],
        subtype=["residential", "construction", "construction", "residential", "developed"],
        cx=[45.40, 45.4653, 45.4627, 45.4512, 45.4530],
        cy=[35.60, 35.6047, 35.6109, 35.6068, 35.6142],
    )


class NameScoreTest(unittest.TestCase):
    def test_alias_parts_do_not_dilute_the_match(self):
        self.assertGreaterEqual(localsearch.name_score("Silêmanî Heights", "Silêmanî Heights - بەرزاییەکانی سلێمانی"), 0.9)
        self.assertGreaterEqual(localsearch.name_score("Sulaimani Heights", "Sulaimani Heights (branch)"), 0.9)
        self.assertLess(localsearch.name_score("Sulaymaniah Heights", "Corner Cafe"), localsearch.NAME_MIN_SCORE)


class FuzzyTest(unittest.TestCase):
    def test_extra_words_are_not_ignored(self):
        self.assertGreaterEqual(geocode.fuzzy("Sulaimani", "Sulaimani Heights"), 0.9)
        self.assertGreaterEqual(geocode.fuzzy("Sulaymaniah Heights", "Silêmanî Heights"), 0.75)
        self.assertLess(geocode.fuzzy("Sulaymaniyah Heights", "Sulaymaniyah"), localsearch.NAME_MIN_SCORE)


class AreasTest(unittest.TestCase):
    def test_sulaymaniah_heights_is_found_in_land_use(self):
        md = FakeMD({"land_use": land_use()}, have={"land_use"})
        got = localsearch.areas(md, "Sulaymaniah Heights", LAT, LON, localsearch.FULL_RADIUS_M, 6, False)
        self.assertEqual([r["name"] for r in got], ["Sulaimani Heights"])
        self.assertEqual(got[0]["kind"], "Area")
        self.assertIn("construction area", got[0]["detail"])
        self.assertTrue(got[0]["local"])
        self.assertTrue(md.calls, "typing reads a layer already on disk")

    def test_kurdish_translation_is_found_from_its_own_name(self):
        md = FakeMD({"land_use": land_use()}, have={"land_use"})
        got = localsearch.areas(md, "بەرزاییەکانی سلێمانی", LAT, LON, localsearch.FULL_RADIUS_M, 6, False)
        self.assertEqual(got[0]["name"], "بەرزاییەکانی سلێمانی")
        self.assertTrue(got[0]["detail"].startswith("residential area"))

    def test_typing_never_fetches_a_missing_layer(self):
        md = FakeMD({"land_use": land_use()}, have=set())
        self.assertEqual(localsearch.areas(md, "Sulaymaniah Heights", LAT, LON, localsearch.FULL_RADIUS_M, 6, False), [])
        self.assertEqual(md.calls, [])
        got = localsearch.areas(md, "Sulaymaniah Heights", LAT, LON, localsearch.FULL_RADIUS_M, 6, True, kind="demand")
        self.assertEqual([r["name"] for r in got], ["Sulaimani Heights"])
        self.assertEqual(md.calls[0][2], "demand")


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.old = geocode.LOCAL
        geocode._skip.clear()

    def tearDown(self):
        geocode.set_local(self.old)

    def test_search_returns_local_area_and_keeps_best_one(self):
        server = FakeServer(FakeMD({"land_use": land_use()}, have={"land_use"}))
        got = localsearch.search(server, "Sulaymaniah Heights", LAT, LON)
        self.assertEqual([r["name"] for r in got], ["Sulaimani Heights"])

    def test_geocode_surfaces_local_area_without_outside_sources(self):
        server = FakeServer(FakeMD({"land_use": land_use()}, have={"land_use"}))
        local = lambda q, lat, lon, full: localsearch.search(server, q, lat, lon, full)
        geocode.set_local(local)
        class Empty:
            def get(self, url, kind="demand", lane=None):
                return types.SimpleNamespace(body=b"{}")
        r = geocode.search("Sulaymaniah Heights", LAT, LON, net=Empty())
        self.assertEqual(r[0]["name"], "Sulaimani Heights")
        self.assertEqual(r[0]["kind"], "Area")


if __name__ == "__main__":
    unittest.main()
