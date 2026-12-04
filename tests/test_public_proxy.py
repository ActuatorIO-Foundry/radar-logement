"""Loopback HTTP CONNECT and HTTPS fixtures. No request leaves the test process."""
import os
import shutil
import socketserver
import ssl
import subprocess
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from radar import public_http as net
from radar.source_access import AccessPolicy
from radar.sources import Publisher

HOST = 'agency.example.test'


def headers(sock):
    with sock.makefile('rb') as stream:
        lines = []
        while True:
            line = stream.readline(4096)
            if line in (b'', b'\r\n'):
                return b''.join(lines)
            lines.append(line)


@contextmanager
def local_proxy(tls_context=None):
    observed = []

    class Proxy(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(3)
            observed.append(headers(self.request))
            if tls_context is None:
                self.request.sendall(b'HTTP/1.1 407 Proxy authentication required\r\n\r\n')
                return
            self.request.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
            try:
                with tls_context.wrap_socket(self.request, server_side=True) as tunnel:
                    observed.append(headers(tunnel))
                    if observed[-1]:  # A transport probe only completes the TLS handshake.
                        tunnel.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 2\r\n\r\nok')
            except ssl.SSLError:
                pass  # The untrusted-certificate test rejects the handshake.

    with socketserver.TCPServer(('127.0.0.1', 0), Proxy) as server:
        server.timeout = 3
        thread = threading.Thread(target=server.handle_request, daemon=True)
        thread.start()
        try:
            yield f'http://user:dummy@127.0.0.1:{server.server_address[1]}', observed
        finally:
            thread.join(4)


class ProxyTest(unittest.TestCase):
    def setUp(self):
        for guard in (patch.object(net, 'access_for', return_value=AccessPolicy("public_facts", None, "TLS fixture")),
                      patch.dict(net.HOSTS, {HOST: Publisher('Test agency', HOST, r'/listing/\d+')}), patch.dict(net._LOCKS, {HOST: threading.Lock()}),
                      patch.dict(net._NEXT, {HOST: 0})):
            guard.start()
            self.addCleanup(guard.stop)

    def test_denied_tunnel_does_not_fall_back_or_disclose_credentials(self):
        with local_proxy() as (url, requests), patch.dict(os.environ, {'HTTPS_PROXY': url}, clear=True), \
             patch.object(net, '_PinnedHTTPS', side_effect=AssertionError('unexpected direct connection')):
            with self.assertRaises(net.AccessError) as problem:
                net._request(f'https://{HOST}/', 100)
            self.assertEqual(problem.exception.outcome, 'blocked')
            self.assertIn('407', str(problem.exception))
            self.assertNotIn('dummy', str(problem.exception))
            self.assertTrue(requests[0].startswith(f'CONNECT {HOST}:443 '.encode()))

    def test_bypass_and_all_proxy_follow_environment(self):
        env = {'all_proxy': 'http://127.0.0.1:42', 'no_proxy': '.example.test'}
        with patch.dict(os.environ, env, clear=True):
            self.assertIsInstance(net._connection(HOST), net._PinnedHTTPS)
            conn = net._connection('www.orpi.com')
            self.assertEqual((conn.host, conn.port, conn._tunnel_host), ('127.0.0.1', 42, 'www.orpi.com'))
            conn.close()

    def test_invalid_proxy_setting_and_unlisted_source_fail_closed(self):
        with patch.dict(os.environ, {'HTTPS_PROXY': 'socks5://u:dummy@localhost'}, clear=True), \
             patch.object(net, '_PinnedHTTPS', side_effect=AssertionError('unexpected direct connection')):
            with self.assertRaisesRegex(net.AccessError, 'Configuration du proxy') as problem:
                net.check_source_connection(HOST)
            self.assertNotIn('dummy', str(problem.exception))
            with self.assertRaisesRegex(net.AccessError, 'périmètre'):
                net._request('https://unknown.example.test/', 100)

    @unittest.skipUnless(shutil.which('openssl'), 'OpenSSL nécessaire pour créer un certificat local jetable.')
    def test_connect_protects_the_destination_and_separates_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            cert, key = Path(folder) / 'cert.pem', Path(folder) / 'key.pem'
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                            '-subj', f'/CN={HOST}', '-addext', f'subjectAltName=DNS:{HOST}',
                            '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True)
            server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.load_cert_chain(cert, key)
            client = ssl.create_default_context(cafile=str(cert))
            with local_proxy(server) as (url, requests), patch.dict(os.environ, {'https_proxy': url}, clear=True), \
                 patch.object(net, '_CONTEXT', client), patch.object(net, '_addresses', side_effect=AssertionError('unexpected direct DNS')):
                reply = net._request(f'https://{HOST}/catalogue?q=studio', 50)
                self.assertEqual((reply.status, reply.body), (200, 'ok'))
                self.assertIn(b'Proxy-Authorization: Basic ', requests[0])
                self.assertIn(b'GET /catalogue?q=studio HTTP/', requests[1])
                self.assertIn(f'Host: {HOST}\r\n'.encode(), requests[1])
                self.assertNotIn(b'Proxy-Authorization:', requests[1])
            with local_proxy(server) as (url, _), patch.dict(os.environ, {'https_proxy': url}, clear=True):
                with self.assertRaisesRegex(net.AccessError, 'certificat TLS'):
                    net.check_source_connection(HOST)
