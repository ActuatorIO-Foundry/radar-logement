"""Access policies run before robots, requests, probes and redirects."""
import unittest
from unittest.mock import patch

from radar import public_http as net
from radar.adapters import crous
from radar.discover import inspect_listing
from radar.source_access import access_for
from radar.sources import PUBLISHERS, catalogues


class SourceAccessTest(unittest.TestCase):
    def test_planned_sources_have_evidence_and_unreviewed_sources_are_manual(self):
        from radar.sources import REGIONAL_GROUPS, publisher
        for group, towns in REGIONAL_GROUPS.items():
            for url in catalogues(group, towns):
                self.assertTrue(access_for(publisher(url).domain).terms_url)
        self.assertEqual(access_for("unknown.test").mode, "manual")

    def test_manual_policy_stops_before_dns_robots_and_retains_link(self):
        for source in PUBLISHERS:
            if not source.manual_only:
                continue
            url = f'https://{source.domain}/robots.txt'
            self.assertEqual(net.safe_url(url), url)
            with self.subTest(source=source.name), patch.object(net, '_rules') as rules, patch.object(net, '_connection') as connect:
                with self.assertRaises(net.SourceRestricted):
                    net.read_page(url)
                with self.assertRaises(net.SourceRestricted):
                    net.check_source_connection(source.domain)
                connect.assert_not_called()
                rules.assert_not_called()
        result = inspect_listing("https://www.orpi.com/annonce-location-appartement-test/")
        self.assertEqual((result["outcome"], result["siteError"]), ("blocked", False))

    def test_redirect_cannot_upgrade_access(self):
        url = 'https://www.dufour.immo/'
        with patch.object(net, '_rules', return_value=net.Rules('')) as rules, patch.object(net, '_request') as get:
            get.return_value = net.Reply(url, 302, {"Location": crous.CATALOGUE_URL}, "")
            with self.assertRaises(net.SourceRestricted):
                net.read_page(url)
            self.assertEqual((rules.call_count, get.call_count), (1, 1))

    def test_opt_in_only_allows_public_crous_routes(self):
        host = "https://" + crous.DOMAIN
        with self.assertRaises(net.SourceRestricted):
            net.network_url(crous.CATALOGUE_URL)
        with crous.student_access(True):
            for path in ("/robots.txt", "/sitemap", "/tools/77/search?page=13", "/tools/77/accommodations/2"):
                self.assertEqual(net.network_url(host + path), host + path)
            for path in ("/login", "/account", "/tools/77/search?token=private", "/oauth/callback"):
                with self.assertRaises(net.SourceRestricted):
                    net.network_url(host + path)
        with self.assertRaises(net.SourceRestricted):
            net.network_url(crous.CATALOGUE_URL)
