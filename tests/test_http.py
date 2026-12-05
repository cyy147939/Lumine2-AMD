"""Exercise the local API using isolated storage and a fake controller."""
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if sys.platform == 'win32':
    from console_backend import ConsoleHTTP, Handler
    from game_catalog import GameCatalog, matches


@unittest.skipUnless(sys.platform == 'win32', 'Windows controller imports')
class LocalHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.server = ConsoleHTTP(('127.0.0.1', 0), Handler)
        cls.server.app = SimpleNamespace(catalog=GameCatalog(Path(cls.temp.name) / 'games.json'),
                                        snapshot=lambda game_id: {'gameId': game_id, 'running': False})
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            conn.close()

    def test_health_and_english_frontend(self):
        code, _, body = self.request('GET', '/api/health')
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)['version'], '0.1.0-public')
        code, headers, body = self.request('GET', '/')
        self.assertEqual(code, 200)
        self.assertIn(b'lang="en-US"', body)
        self.assertEqual(headers['X-Frame-Options'], 'DENY')

    def test_assets_are_present(self):
        for name in ('justice.svg', 'wuxia.svg', 'urban.svg', 'lumine.svg', 'dm-sans.woff2'):
            with self.subTest(name=name):
                self.assertEqual(self.request('GET', '/assets/' + name)[0], 200)

    def test_cross_origin_input_rejected(self):
        code, _, _ = self.request('POST', '/api/start', '{}',
                                  {'Origin': 'https://example.invalid', 'Content-Type': 'application/json'})
        self.assertEqual(code, 403)

    def test_host_spoofing_rejected(self):
        self.assertEqual(self.request('GET', '/api/health', headers={'Host': 'example.invalid'})[0], 403)

    def test_directory_traversal_rejected(self):
        for path in ('/../settings.py', '/assets/../../settings.py', '/config.local.json'):
            with self.subTest(path=path):
                self.assertEqual(self.request('GET', path)[0], 404)

    def test_invalid_request_types_rejected(self):
        self.assertEqual(self.request('POST', '/api/games', '[]', {'Content-Type': 'application/json'})[0], 400)
        self.assertEqual(self.request('POST', '/api/games', '{}', {'Content-Type': 'text/plain'})[0], 415)

    def test_custom_game_persistence(self):
        data = json.dumps(dict(id='offline-example', name='Example', processName='ExampleGame.exe', goal='Observe.'))
        code, _, body = self.request('POST', '/api/games', data, {'Content-Type': 'application/json'})
        self.assertEqual(code, 201)
        self.assertEqual(json.loads(body)['game']['name'], 'Example')
        listing = json.loads(self.request('GET', '/api/games')[2])
        self.assertTrue(any(g['id'] == 'offline-example' for g in listing['games']))

    def test_original_window_title_preserved(self):
        profile = self.server.app.catalog.get('nishuihan')
        window = SimpleNamespace(hwnd=1, pid=2, exe='', title='\u9006\u6c34\u5bd2\u624b\u6e38\u684c\u9762\u7248')
        self.assertTrue(matches(profile, window))
        window.title = 'Sword of Justice Desktop'
        self.assertFalse(matches(profile, window))
