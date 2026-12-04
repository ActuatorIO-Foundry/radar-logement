"""Timeout recovery uses fresh connections and keeps publisher access controls."""
import socket
import ssl
import unittest
from email.message import Message
from unittest.mock import Mock, call, patch

from radar import public_http as net


HOST = "www.fnaim-var.com"
URL = f"https://{HOST}/35000-toulon/locations/1"


def response(body=b"<main>Locations</main>", media_type="text/html", status=200):
    headers = Message()
    headers["Content-Type"] = media_type
    result = Mock(status=status, headers=headers)
    result.read.return_value = body
    return result


class PublicHTTPTimeoutTests(unittest.TestCase):
    def setUp(self):
        self.rules = net.Rules("User-agent: *\nCrawl-delay: 2")
        self.enter_guard(patch.dict(net._CACHE, clear=True))
        self.enter_guard(patch.dict(net._NEXT, clear=True))
        self.enter_guard(patch.object(net.time, "monotonic", return_value=100))
        self.sleep = self.enter_guard(patch.object(net.time, "sleep"))

    def enter_guard(self, guard):
        value = guard.start()
        self.addCleanup(guard.stop)
        return value

    def test_slow_address_lookup_leaves_full_read_timeout_after_tls(self):
        raw, tls = Mock(), Mock()
        addresses = [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("8.8.8.8", 443))]
        client = net._PinnedHTTPS(HOST, timeout=net.CONNECT_TIMEOUT, context=net._CONTEXT)
        with patch.object(net, "_addresses", return_value=addresses), patch.object(net.socket, "socket", return_value=raw), \
                patch.object(net._CONTEXT, "wrap_socket", return_value=tls), \
                patch.object(net.time, "monotonic", side_effect=[100, 100, 100 + net.CONNECT_TIMEOUT - 0.2]), \
                patch.object(net, "_connection", return_value=client), patch.object(client, "request"), \
                patch.object(client, "getresponse", return_value=response()), patch.object(net, "_delay_origin"):
            net._request(URL, 100)
        self.assertAlmostEqual(raw.settimeout.call_args.args[0], 0.2)
        tls.settimeout.assert_called_once_with(net.READ_TIMEOUT)

    def test_single_retry_after_timeout_obeys_delay_and_rechecks_robots(self):
        for phase in ("connect", "getresponse", "read"):
            with self.subTest(phase=phase), patch.dict(net._NEXT, clear=True):
                first, second = Mock(), Mock()
                if phase == "read":
                    first.getresponse.return_value = response()
                    first.getresponse.return_value.read.side_effect = TimeoutError()
                else:
                    getattr(first, phase).side_effect = TimeoutError()
                second.getresponse.return_value = response()
                self.sleep.reset_mock()
                with patch.object(net, "_rules", return_value=self.rules) as rules, \
                        patch.object(net, "_connection", side_effect=[first, second]):
                    self.assertEqual(net.read_page(URL).status, 200)
                self.assertEqual(rules.call_args_list, [call(HOST), call(HOST)])
                self.sleep.assert_called_once_with(2)
                first.close.assert_called_once()
                second.close.assert_called_once()

    def test_exhausted_timeout_reports_phase_and_releases_both_connections(self):
        for phase, label in (("connect", "connexion"), ("getresponse", "en-têtes"), ("read", "contenu")):
            clients = [Mock(), Mock()]
            for client in clients:
                if phase == "read":
                    client.getresponse.return_value = response()
                    client.getresponse.return_value.read.side_effect = TimeoutError()
                else:
                    getattr(client, phase).side_effect = TimeoutError()
            with self.subTest(phase=phase), patch.object(net, "_rules", return_value=self.rules), \
                    patch.object(net, "_connection", side_effect=clients) as make:
                with self.assertRaisesRegex(net.AccessError, label) as failure:
                    net.read_page(URL)
                self.assertEqual(failure.exception.outcome, "unverified")
                self.assertIn("2 tentatives", str(failure.exception))
                self.assertEqual(make.call_count, 2)
                for client in clients:
                    client.close.assert_called_once()

    def test_new_restriction_or_cooldown_stops_retry_before_network(self):
        blocked = net.Rules("User-agent: *\nDisallow: /")
        for restriction in ("robots", "delay"):
            first = Mock()
            first.getresponse.side_effect = TimeoutError()
            def recheck(host):
                if restriction == "delay":
                    net._NEXT[host] = float("inf")
                return blocked if restriction == "robots" else self.rules
            checks = iter((False, True))
            with self.subTest(restriction=restriction), patch.dict(net._NEXT, clear=True), \
                    patch.object(net, "_rules", side_effect=lambda host: recheck(host) if next(checks) else self.rules), \
                    patch.object(net, "_connection", return_value=first) as make:
                with self.assertRaises(net.AccessError) as failure:
                    net.read_page(URL)
                self.assertEqual(failure.exception.outcome, "blocked")
                if restriction == "delay":
                    self.assertTrue(failure.exception.request_started)
                make.assert_called_once()

    def test_robots_timeout_is_retried_before_content_and_never_bypasses_disallow(self):
        first, second = Mock(), Mock()
        first.connect.side_effect = TimeoutError()
        second.getresponse.return_value = response(b"User-agent: *\nDisallow: /", "text/plain")
        with patch.object(net, "_connection", side_effect=[first, second]) as make:
            with self.assertRaisesRegex(net.AccessError, "robots.txt"):
                net.read_page(URL)
        self.assertEqual(make.call_count, 2)
        self.assertEqual(second.request.call_args.args[:2], ("GET", "/robots.txt"))

    def test_permanent_transport_and_http_failures_are_not_retried(self):
        for cause in (ssl.SSLCertVerificationError(), ConnectionRefusedError(), 403, 429, 503, 302):
            client = Mock()
            if isinstance(cause, int):
                result = response(status=cause)
                if cause == 302:
                    result.headers["Location"] = "https://example.test/location"
                client.getresponse.return_value = result
            else:
                client.connect.side_effect = cause
            with self.subTest(cause=cause), patch.dict(net._NEXT, clear=True), \
                    patch.object(net, "_rules", return_value=self.rules), patch.object(net, "_connection", return_value=client) as make:
                with self.assertRaises(net.AccessError):
                    net.read_page(URL)
                make.assert_called_once()
