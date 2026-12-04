import json
import tempfile
import unittest

from radar.historical_errors import annotate_historical_errors
from radar.seed import default_settings
from radar.store import Store


ORPI = "https://www.orpi.com/annonce-location-appartement-t3-six-fours-les-plages-abcd/"
C21 = "https://www.century21.fr/annonces/location-appartement/v-sanary-sur-mer/"
FNAIM = "https://www.fnaim-var.com/28387-sanary-sur-mer/locations/1"
TIMEOUT = "Accès réseau impossible (TimeoutError)."
ROBOTS = "Accès refusé par robots.txt."


class HistoricalErrorsTests(unittest.TestCase):
    def test_only_documented_original_detail_urls_are_available_to_open(self):
        run = {"status": "partial", "stats": {"siteErrors": [], "warnings": [
            f"Ouest · {ORPI} : {ROBOTS}", f"Ouest · {ORPI} : {ROBOTS}",
            f"Ouest · {C21} : HTTP 410.", f"Ouest · {ORPI.replace('https://', 'https://x@')} : {ROBOTS}",
        ]}}
        annotate_historical_errors(run)
        self.assertEqual(run["stats"]["detailLeads"], [{"site": "Orpi", "url": ORPI, "reason": ROBOTS}])

    def test_only_documented_errors_count_and_shared_sources_stay_unattributed(self):
        run = {"status": "partial", "stats": {"warnings": [
            f"Ouest · {ORPI} : {ROBOTS}", f"{ORPI} · {ROBOTS}",
            f"Ouest · {C21} : HTTP 410.", f"Ouest · {FNAIM} : {TIMEOUT}",
            f"Centre · {ORPI} : commune non vérifiée, fiche omise.",
            f"{C21} · Aucun lien de fiche identifiable sur les pages lues ; inventaire inconnu.",
            "Centre · Inspection bornée : 3 lien(s) supplémentaire(s) repéré(s) sans inspection.",
        ], "coverage": [
            {"city": "Sanary-sur-Mer", "detail": f"Orpi · 15 lien(s) nouveau(x). FNAIM Var · {TIMEOUT}"},
            {"city": "Bandol", "detail": ("FNAIM Var · Source déjà bloquée ou inaccessible lors de cette recherche. "
                                        "Orpi · L’éditeur annonce zéro résultat pour cette commune. "
                                        "LeSiteImmo · Délai des catalogues complémentaires atteint.")},
        ]}}
        annotate_historical_errors(run)
        stats = run["stats"]
        self.assertTrue(stats["siteErrorsPartial"])
        self.assertEqual(stats["siteErrors"], [
            {"site": "Century 21", "reasons": ["Catalogue · HTTP 410."]},
            {"site": "FNAIM Var", "reasons": ["Catalogue · " + TIMEOUT]},
            {"site": "Orpi", "reasons": ["Fiche · " + ROBOTS]},
        ])
        sanary, bandol = stats["coverage"]
        self.assertTrue(sanary["siteErrorsPartial"] and bandol["siteErrorsPartial"])
        self.assertEqual(sanary["siteErrors"], stats["siteErrors"][1:2])
        self.assertEqual(bandol["siteErrors"], [])

    def test_incomplete_evidence_and_offers_removed_are_not_read_errors(self):
        run = {"status": "failed", "stats": {"warnings": [
            f"{ORPI} · HTTP 404.", f"Ouest · {ORPI} : HTTP 410.",
            f"{ORPI} · Fiche retirée par l’éditeur (HTTP 410).",
            f"{ORPI} · Données insuffisantes pour identifier une fiche locative publiée.",
            f"{C21} · Catalogue précédemment retiré (HTTP 410), prochain essai après le délai.",
            f"{C21} · Liens déjà repérés dans un autre catalogue de cette zone.",
            "Est · Aucune fiche individuelle vérifiable pendant cette recherche.",
        ], "failures": 7}}
        annotate_historical_errors(run)
        self.assertEqual(run["stats"]["siteErrors"], [])
        self.assertTrue(run["stats"]["siteErrorsPartial"])

    def test_old_zone_quotas_and_closed_catalogue_counts_preserve_their_scope(self):
        run = {"status": "partial", "settings": {"zones": {"Est": [], "Ouest": [], "Centre": []}},
               "stats": {"coverage": [
                   {"city": "La Crau", "cataloguesPlanned": 5, "cataloguesAttempted": 2},
                   {"city": "Bandol", "cataloguesPlanned": 3, "cataloguesAttempted": 3},
                   {"city": "Évenos", "cataloguesPlanned": 3, "cataloguesAttempted": 4},
                   {"city": "Toulon", "cataloguesPlanned": True},
               ], "warnings": [
                   f"{zone} · Inspection bornée : {n} lien(s) supplémentaire(s) repéré(s) sans inspection."
                   for zone, n in [("Est", 287), ("Ouest", 180), ("Ouest", 180),
                                  ("Centre", 2), ("Centre", 3), ("Zone ancienne", 22)]
               ]}}
        annotate_historical_errors(run)
        stats = run["stats"]
        self.assertEqual(stats["detailsNotInspectedByZone"], {"Est": 287, "Ouest": 180})
        self.assertNotIn("detailsNotInspected", stats)
        self.assertEqual([row.get("cataloguesSkipped") for row in stats["coverage"]], [3, 0, None, None])
        checkpoint = {"status": "interrupted", "stats": {}, "coverage": [
            {"city": "La Crau", "cataloguesPlanned": 5, "cataloguesAttempted": 2},
        ]}
        annotate_historical_errors(checkpoint)
        self.assertNotIn("cataloguesSkipped", checkpoint["coverage"][0])
        self.assertNotIn("detailsNotInspectedByZone", checkpoint["stats"])

    def test_present_collection_and_live_run_are_preserved(self):
        for run in ({"status": "running", "stats": {}},
                    {"status": "completed", "stats": {"siteErrors": [], "coverage": []}},
                    {"status": "interrupted", "stats": {}, "siteErrors": []}):
            before = json.dumps(run)
            annotate_historical_errors(run)
            self.assertEqual(json.dumps(run), before)

    def test_enrichment_does_not_change_persisted_history(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory, [], default_settings())
            store.update_settings({"communes": ["Toulon"]})
            run = store.create_run()
            store.update_run(run["id"], lambda record: record.update(status="partial", stats={"warnings": [
                f"Centre · {FNAIM} : {TIMEOUT}",
            ]}))
            self.assertTrue(store.get_run(run["id"])["stats"]["siteErrorsPartial"])
            self.assertEqual(store.runs()[0]["stats"]["siteErrors"][0]["site"], "FNAIM Var")
            with store.connection() as db:
                payload, = db.execute("SELECT payload FROM runs WHERE id=?", (run["id"],)).fetchone()
            self.assertNotIn("siteErrors", json.loads(payload)["stats"])
