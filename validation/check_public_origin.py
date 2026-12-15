"""Invited HTTPS boundary. Synthetic accounts and loopback sockets only."""
import io
import json
import os
import shutil
import ssl
import subprocess
import sys
import unittest
from contextlib import contextmanager, redirect_stderr
from datetime import datetime, timedelta
from http.client import HTTPConnection, HTTPSConnection
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from check_pilot_recovery import DemoApp, DemoHandler, DemoServer, PASSWORD
from demo_server import main
from pilot_auth import COOKIE_NAME, validate_public_origin


@contextmanager
def running(server):
    with server:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join(timeout=3)


def request(port, method, path, headers=(), payload=None, tls=None):
    connection = (HTTPSConnection('127.0.0.1', port, context=tls, timeout=10) if tls
                  else HTTPConnection('127.0.0.1', port, timeout=10))
    body = json.dumps(payload).encode() if payload is not None else b''
    try:
        connection.putrequest(method, path, skip_host=True)
        for key, value in headers:
            connection.putheader(key, value)
        if body:
            connection.putheader('Content-Type', 'application/json')
            connection.putheader('Content-Length', str(len(body)))
        connection.endheaders(body)
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    finally:
        connection.close()


class LoopbackProxy(BaseHTTPRequestHandler):
    """Test fixture with one upstream, not a deployment server."""
    def log_message(self, *_):
        pass

    def forward(self):
        upstream = HTTPConnection('127.0.0.1', self.server.backend, timeout=10)
        try:
            headers = {k: self.headers[k] for k in ('Host', 'Origin', 'Cookie', 'Content-Type') if k in self.headers}
            body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
            upstream.request(self.command, self.path, body, headers)
            reply = upstream.getresponse()
            self.send_response(reply.status)
            for header in ('Content-Type', 'Content-Length', 'Set-Cookie', 'Cache-Control'):
                if header in reply.headers:
                    self.send_header(header, reply.headers[header])
            self.end_headers()
            self.wfile.write(reply.read())
        finally:
            upstream.close()

    do_POST = do_GET = do_DELETE = forward


def tls_contexts(root):
    openssl = shutil.which('openssl')
    if not openssl and os.name == 'nt' and shutil.which('git'):
        bundled = Path(shutil.which('git')).resolve().parents[1] / 'usr/bin/openssl.exe'
        if bundled.is_file():
            openssl = str(bundled)
    if not openssl:
        raise unittest.SkipTest('OpenSSL unavailable, real TLS proxy exercise did not run')
    cert, key = root / 'test.crt', root / 'test.key'
    subprocess.run([openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                    '-subj', '/CN=127.0.0.1', '-addext', 'subjectAltName=IP:127.0.0.1',
                    '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True, timeout=30)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert, key)
    return server, ssl.create_default_context(cafile=str(cert))


class PublicOriginTest(unittest.TestCase):
    credentials = {'username': 'origin-a', 'password': PASSWORD}
    origin = 'https://pilot.example.test:8443'
    host = ('Host', 'pilot.example.test:8443')

    def setUp(self):
        tmp = TemporaryDirectory(prefix='skillpath-proxy-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for setting in (patch.dict(os.environ, SKILLPATH_RIGHTS_DIR=str(self.root / 'rights')),
                        patch.object(DemoHandler, 'log_message')):
            setting.start()
            self.addCleanup(setting.stop)
        self.now = datetime.fromisoformat('2026-12-01T11:00:00+08:00')
        self.app = DemoApp(self.root / 'live.sqlite', clock=lambda: self.now, multi_pilot=True,
                           deletion_log=self.root / 'events.jsonl')

    def test_invalid_configuration_rejected_before_startup(self):
        self.assertEqual(validate_public_origin('https://pilot.example.test'), 'https://pilot.example.test')
        for value in ('', 'http://x', 'https://', 'https://user:pass@x', 'https://x/', 'https://x/a',
                      'https://*.example.test', 'https://x?x=1', 'https://x#x', 'https://x:0', 'https://x:65536',
                      'https://X', 'https://x:443', 'https://a,b', 'https://a..b', 'https://x\n'):
            with self.subTest(origin=value), self.assertRaises(ValueError):
                validate_public_origin(value)
        with self.assertRaises(ValueError):
            DemoServer(('0.0.0.0', 0), self.app, public_origin=self.origin)
        with self.assertRaises(ValueError):
            DemoServer(('127.0.0.1', 0), DemoApp(self.root / 'single.sqlite'), public_origin=self.origin)
        db = self.root / 'must-not-exist.sqlite'
        for extra in (['--public-origin', self.origin],
                      ['--multi-pilot', '--deletion-log', str(self.root / 'unused.jsonl'),
                       '--public-origin', 'http://bad.example.test']):
            args = ['demo_server.py', '--db', str(db), *extra]
            with patch.object(sys, 'argv', args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exit:
                main()
            self.assertEqual(exit.exception.code, 2)
            self.assertFalse(db.exists())

    def test_default_loopback_and_local_cookie_unchanged(self):
        self.app.invite('origin-a', PASSWORD)
        with running(DemoServer(('127.0.0.1', 0), self.app)) as port:
            for host in (f'localhost:{port}', f'127.0.0.1:{port}'):
                headers = [('Host', host), ('Origin', 'http://' + host)]
                self.assertEqual(request(port, 'GET', '/', headers)[0], 200)
            self.assertEqual(request(port, 'GET', '/', [self.host])[0], 403)
            headers = [('Host', f'127.0.0.1:{port}')]
            status, result, _ = request(port, 'POST', '/api/session', headers, self.credentials)
            self.assertEqual(status, 200)
            self.assertFalse(SimpleCookie(result['Set-Cookie'])[COOKIE_NAME]['secure'])

    def test_host_origin_duplicates_and_forwarding(self):
        self.app.invite('origin-a', PASSWORD)
        with running(DemoServer(('127.0.0.1', 0), self.app, public_origin=self.origin)) as port:
            valid = ('Origin', self.origin)
            wrong = ('Host', f'127.0.0.1:{port}')
            for fields in ([], [wrong], [self.host, self.host], [self.host, valid, valid],
                           [self.host, ('Origin', 'null')], [self.host, ('Origin', '')],
                           [self.host, ('Origin', self.origin + '.example.test')],
                           [self.host, ('Origin', 'http://' + self.host[1])],
                           [wrong, ('X-Forwarded-Host', self.host[1]), ('X-Forwarded-Proto', 'https'),
                            ('Forwarded', 'host=' + self.host[1] + ';proto=https'), valid]):
                with self.subTest(fields=fields):
                    self.assertEqual(request(port, 'GET', '/api/session', fields)[0], 403)
            for method in ('GET', 'HEAD'):
                self.assertEqual(request(port, method, '/', [self.host])[0], 200)
            for method in ('POST', 'PUT', 'PATCH', 'DELETE'):
                for fields in ([self.host], [self.host, ('Origin', 'https://pilot.example.test')]):
                    self.assertEqual(request(port, method, '/api/session', fields, self.credentials)[0], 403)
            status, result, _ = request(port, 'POST', '/api/session', [self.host, valid], self.credentials)
            self.assertEqual(status, 200)
            self.assertTrue(SimpleCookie(result['Set-Cookie'])[COOKIE_NAME]['secure'])

    def test_real_loopback_tls_sessions_logout_isolation_and_expiry(self):
        inbound, client = tls_contexts(self.root)
        for name in ('origin-a', 'origin-b'):
            self.app.invite(name, PASSWORD)
        proxy = ThreadingHTTPServer(('127.0.0.1', 0), LoopbackProxy)
        self.addCleanup(proxy.server_close)
        proxy.socket = inbound.wrap_socket(proxy.socket, server_side=True)
        host = f'127.0.0.1:{proxy.server_port}'
        origin = 'https://' + host
        backend = DemoServer(('127.0.0.1', 0), self.app, public_origin=origin)
        proxy.backend = backend.server_port

        def call(method, path, cookie=None, payload=None, status=200, source=origin):
            headers = [('Host', host)]
            if method != 'GET':
                headers.append(('Origin', source))
            if cookie:
                headers.append(('Cookie', cookie))
            code, response, body = request(proxy.server_port, method, '/api/' + path, headers, payload, tls=client)
            self.assertEqual(code, status)
            self.assertEqual(response['Cache-Control'], 'no-store')
            if 'Set-Cookie' in response:
                item = SimpleCookie(response['Set-Cookie'])[COOKIE_NAME]
                self.assertTrue(item['secure'] and item['httponly'])
                self.assertEqual((item['samesite'], item['path'], item['domain']), ('Strict', '/api', ''))
                self.assertEqual(item['max-age'], '0' if method == 'DELETE' else '28800')
                return f'{item.key}={item.value}'
            return json.loads(body)

        with running(backend), running(proxy):
            call('GET', 'state', status=401)
            call('POST', 'session', payload=self.credentials, source='https://wrong.example.test', status=403)
            first = call('POST', 'session', payload=self.credentials)
            second = call('POST', 'session', payload={**self.credentials, 'username': 'origin-b'})
            self.assertEqual(call('GET', 'session', first)['username'], 'origin-a')
            log = call('POST', 'journals', first, {'text': 'synthetic private entry'})['logs'][0]
            self.assertEqual(call('GET', 'state', second)['logs'], [])
            call('POST', f"journals/{log['id']}/delete-preview", second, {}, 404)
            call('DELETE', 'session', first)
            self.assertFalse(call('GET', 'session', first)['authenticated'])
            call('GET', 'state', first, status=401)
            self.assertEqual(call('GET', 'session', second)['username'], 'origin-b')
            self.now += timedelta(hours=8)
            call('GET', 'state', second, status=401)


if __name__ == '__main__':
    unittest.main(verbosity=2)
