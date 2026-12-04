import json
import os
import unittest
from unittest.mock import patch

from radar import visit_guide


class VisitGuideTest(unittest.TestCase):
    listing = {"match": {"missing": ["Garage de taille inconnue"]}, "url": "secret", "notes": "personnel"}

    def test_normal_guide_never_calls_model(self):
        with patch.object(visit_guide.http.client, "HTTPConnection", side_effect=AssertionError):
            guide = visit_guide.prepare(self.listing)
        self.assertIn("Garage de taille inconnue", guide["checks"])
        self.assertEqual(guide["orderedBy"], "criteria")

    def test_model_only_orders_existing_topics(self):
        checks = visit_guide.checklist(self.listing)
        with patch.dict(os.environ, {"RADAR_OLLAMA_MODEL": "test"}), patch.object(
                visit_guide.http.client, "HTTPConnection") as factory:
            connection = factory.return_value
            response = connection.getresponse.return_value
            response.status = 200
            for order, expected in [(list(reversed(range(len(checks)))), "model"), ([0, 0], "criteria")]:
                response.read.return_value = json.dumps({"message": {"content": json.dumps({"order": order})}}).encode()
                result = visit_guide.prepare(self.listing, True)
                self.assertCountEqual(result["checks"], checks)
                self.assertEqual(result["orderedBy"], expected)
            payload = connection.request.call_args.args[2].decode()
            self.assertNotIn("taille inconnue", payload)
            self.assertNotIn("secret", payload)
            self.assertNotIn("personnel", payload)
            self.assertEqual(factory.call_args.args[:2], ("127.0.0.1", 11434))

    def test_model_error_preserves_checklist(self):
        with patch.dict(os.environ, {"RADAR_OLLAMA_MODEL": ""}):
            guide = visit_guide.prepare(self.listing, True)
        self.assertFalse(guide["modelEnabled"])
        self.assertIn("notice", guide)
