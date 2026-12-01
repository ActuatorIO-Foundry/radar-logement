import unittest

from radar import localities


class LocalityTests(unittest.TestCase):
    def test_exact_names_preserve_homonyms_accents_and_territories(self):
        names = localities.by_name("St-Denis")
        self.assertIn("97411", {row["code"] for row in names})
        self.assertIn("93066", {row["code"] for row in names})
        self.assertEqual(localities.by_name("l hay les roses")[0]["name"], "L'Haÿ-les-Roses")
        self.assertEqual(localities.get("2a004")["name"], "Ajaccio")
        self.assertEqual(localities.get("98735")["department"], "987")
        self.assertIsNone(localities.get("00000"))

    def test_search_supports_postal_insee_name_and_department(self):
        for query in ("83190", "83090", "olli"):
            self.assertEqual(localities.search(query)[0]["code"], "83090")
        for dept in ("83", "2A", "974"):
            self.assertTrue(all(row["department"] == dept for row in localities.search(dept, 5)))
        self.assertEqual(localities.search("Saint Denis 93", limit=1)[0]["code"], "93066")
        self.assertEqual(localities.search("75011")[0]["name"], "Paris 11")
        self.assertEqual(localities.by_name("Lyon 3e Arrondissement"), localities.by_name("Lyon 3"))

    def test_centres_and_radius(self):
        centre, = localities.within("83090", 0)
        self.assertEqual((centre["name"], centre["distanceKm"]), ("Ollioules", 0))
        near = localities.within("83090", 4)
        self.assertEqual([row["name"] for row in near], ["Ollioules"])
        near = localities.within("83090", 5)
        sanary = next(row for row in near if row["name"] == "Sanary-sur-Mer")
        self.assertAlmostEqual(sanary["distanceKm"], 4.58, places=1)
        self.assertEqual([r["distanceKm"] for r in near], sorted(r["distanceKm"] for r in near))
        self.assertNotIn("83137", {r["code"] for r in near})  # Toulon, a little farther away.

    def test_district_anchor_is_retained_and_siblings_are_not_duplicated(self):
        near = localities.within("75111", 5)
        self.assertEqual(near[0]["code"], "75111")
        self.assertEqual(near[0]["parentCode"], "75056")
        self.assertIn("75056", {r["code"] for r in near})
        self.assertFalse(any(r["parentCode"] for r in near[1:]))
        self.assertNotIn("75111", {r["code"] for r in localities.within("75056", 5)})

    def test_invalid_queries_and_safe_results(self):
        for radius in (-1, 51, True, 10**400, float("nan"), "10"):
            with self.subTest(radius=radius), self.assertRaises(ValueError):
                localities.within("83090", radius)
        with self.assertRaises(ValueError):
            localities.within("00000", 10)
        self.assertEqual(localities.search(""), [])
        self.assertEqual(localities.search(None), [])
        result = localities.get("83090")
        result["postcodes"].clear()
        self.assertEqual(localities.get("83090")["postcodes"], ["83190"])


if __name__ == "__main__":
    unittest.main()
