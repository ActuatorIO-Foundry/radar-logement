import unittest
from unittest.mock import patch

from radar import public_http as net


class RobotsTraceTests(unittest.TestCase):
    def test_allowed_detail_and_its_restricted_redirection_are_distinguished(self):
        source = "https://www.fides-immobilier.com/annonce-location-appartement-toulon-exemple/"
        rules = net.Rules("User-agent: *\nDisallow: /annonce-*/photos/\nDisallow: /*?*utm\n")
        self.assertTrue(rules.permits("/annonce-location-appartement-toulon-exemple/"))
        with patch.object(net, "_rules", return_value=rules), patch.object(net, "_request") as get:
            get.return_value = net.Reply(source, 302, {"Location": "photos/?token=confidentiel"}, "")
            with self.assertRaises(net.AccessError) as failure:
                net.read_page(source)
        error = failure.exception
        self.assertEqual(error.outcome, "blocked")
        self.assertEqual(error.url, source + "photos/")
        self.assertIn("après redirection", str(error))
        self.assertIn("Disallow: /annonce-*/photos/", str(error))
        self.assertNotIn("confidentiel", str(error))
        get.assert_called_once_with(source, net.BODY_LIMIT, rules.delay)

    def test_query_values_are_not_reproduced_and_decoded_rule_remains_enforced(self):
        source = "https://www.fides-immobilier.com/location-immobiliere-toulon/"
        rules = net.Rules("User-agent: *\nDisallow: /*?*utm\n")
        with patch.object(net, "_rules", return_value=rules), patch.object(net, "_request") as get:
            with self.assertRaises(net.AccessError) as failure:
                net.read_page(source + "?%75tm_source=tres-prive")
        self.assertEqual(failure.exception.url, source)
        self.assertIn("à l’adresse initiale", str(failure.exception))
        self.assertIn("Disallow: /*?*utm", str(failure.exception))
        self.assertNotIn("tres-prive", str(failure.exception))
        get.assert_not_called()

    def test_trace_uses_same_winning_rule_as_reader_including_allow_ties(self):
        rules = net.Rules("User-agent: *\nDisallow: /\nUser-agent: LogementRadar\n"
                          "Disallow: /a/\nDisallow: /a/b/*$\nAllow: /a/b/c$\nDisallow: /a/b/c$")
        self.assertIsNone(rules.blocking_rule("/a/b/c"))
        self.assertEqual(rules.blocking_rule("/a/b/d"), "/a/b/*$")
        self.assertIsNone(rules.blocking_rule("/elsewhere"))
