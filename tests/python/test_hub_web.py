import http.client
import pathlib
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / 'cloud_hub'))
from sepcs_cloud_hub import HubRequestHandler

class HubWebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), HubRequestHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def request(self, method, path):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=2)
        try:
            conn.request(method, path)
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            conn.close()

    def test_root_redirects_to_node(self):
        status, headers, _ = self.request('GET', '/')
        self.assertEqual(status, 302)
        self.assertTrue(headers['Location'].endswith('/'))
        self.assertIn('3001', headers['Location'])

    def test_python_camera_api_still_works(self):
        status, _, body = self.request('GET', '/api/camera-slots')
        self.assertEqual(status, 200)
        self.assertIn(b'source', body)

    def test_old_web_assets_are_not_served(self):
        status, _, _ = self.request('GET', '/back_end/config_state.js')
        self.assertEqual(status, 404)

if __name__ == '__main__':
    unittest.main()
