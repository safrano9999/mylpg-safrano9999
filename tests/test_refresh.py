import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from filelock import FileLock
from mylpg.fetch import refresh, status
from mylpg.settings import settings
from test_catalog import HTML, poi_zip


class Handler(BaseHTTPRequestHandler):
    fail_region = False

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == '/robots.txt':
            body = b'User-agent: *\nAllow: /\nDisallow: /blocked/\n'
        elif self.path == '/stations/germany/list/':
            names = ['one','two','three','four','five','six','seven','eight','nine','ten','eleven','twelve','thirteen','fourteen','fifteen','sixteen']
            body = ''.join(f'<a href="/stations/germany/list/{n}">{n}</a>' for n in names).encode()
        elif self.path == '/stations/germany/poi/':
            body = b'<a href="/maps/poi/csv/stations.zip">CSV</a>'
        elif self.path == '/maps/poi/csv/stations.zip':
            if not self.headers.get('Referer', '').endswith('/stations/germany/poi/'):
                self.send_error(403)
                return
            body = poi_zip()
        elif self.path.startswith('/stations/germany/list/'):
            if self.fail_region:
                body = b'<html>maintenance</html>'
            else:
                body = HTML.encode()
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)


class RefreshTests(unittest.TestCase):
    def test_full_refresh_archive_and_atomic_failure(self):
        saved = settings.model_dump()
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as d:
                settings.data_dir = Path(d)
                settings.base_url = f'http://127.0.0.1:{server.server_port}'
                settings.request_delay_seconds = 0
                settings.retries = 1
                Handler.fail_region = False
                first = refresh()
                self.assertEqual(first['regions'], 16)
                self.assertEqual(first['stations'], 2)
                self.assertTrue((Path(d) / 'archive' / first['run_id'] / 'raw' / 'poi.zip').exists())
                second = refresh()
                self.assertNotEqual(first['run_id'], second['run_id'])
                self.assertEqual(len(status()['archives']), 2)
                self.assertEqual(status()['current']['run_id'], second['run_id'])
                Handler.fail_region = True
                with self.assertRaises(ValueError):
                    refresh()
                self.assertEqual(status()['current']['run_id'], second['run_id'])
                self.assertEqual(len(status()['archives']), 2)
                self.assertEqual(status()['last_fetch']['status'], 'failed')
                with FileLock(Path(d) / 'fetch.lock'):
                    self.assertEqual(refresh()['status'], 'busy')
        finally:
            Handler.fail_region = False
            for key, value in saved.items():
                setattr(settings, key, value)
            server.shutdown()
            server.server_close()
