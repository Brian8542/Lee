import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import server


class DeckTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.config = Path(self.dir.name) / "deck.json"
        self.config.write_bytes((server.HERE / "deck.json").read_bytes())
        self.deck = server.Deck(self.config)
        self.mac = server.Mac()
        self.calls = []

        def call(argv, text=None, timeout=8):
            self.calls.append((argv, text))
            return ""
        self.mac.call = call
        self.auth = server.Auth(self.dir.name)
        self.http = server.make_server("127.0.0.1", 0, self.deck, self.mac, self.auth)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def request(self, path, body=None, token=None):
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.http.server_port, path),
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": "Bearer " + (token or "")})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.load(e)

    def press(self, page, key, **extra):
        body = dict(page=page, key=key, rev=self.deck.rev, **extra)
        return self.request("/api/press", body, self.auth.token)

    def test_needs_token(self):
        body = dict(page=0, key=0, rev=self.deck.rev)
        self.assertEqual(self.request("/api/press", body)[0], 401)
        self.assertEqual(self.request("/api/state")[0], 401)
        self.assertEqual(self.calls, [])

    def test_pairing_and_lockout(self):
        self.assertEqual(self.request("/api/pair", {"pin": self.auth.pin})[1]["token"], self.auth.token)
        for _ in range(server.MAX_PIN_FAILURES):
            self.assertEqual(self.request("/api/pair", {"pin": "한글"})[0], 422)
        self.assertEqual(self.request("/api/pair", {"pin": self.auth.pin})[0], 422)

    def test_press_runs_only_configured_action(self):
        self.assertEqual(self.press(0, 0, action={"run": ["evil"]})[0], 200)
        self.assertEqual(self.calls, [(["open", "-a", "Claude"], None)])
        for page, key in ((0, 99), (-1, 0), (True, 0), ("0", 0)):
            self.assertEqual(self.press(page, key)[0], 422)
        self.assertEqual(len(self.calls), 1)

    def test_paste_uses_key_position(self):
        self.press(1, 0)
        self.assertEqual(self.calls[0][0], ["pbcopy"])
        self.assertIn("key code 9 using {command down}", self.calls[1][0][2])

    def test_music_sends_media_key(self):
        self.press(1, 6)
        self.assertEqual(self.calls[0][0][:3], ["osascript", "-l", "JavaScript"])
        self.assertIn("(16 << 16)", self.calls[0][0][4])

    def test_levels(self):
        ok = self.request("/api/level", {"name": "volume", "value": 30}, self.auth.token)
        self.assertEqual(ok[0], 200)
        self.assertEqual(self.calls[0][0][2], "set volume output volume 30")
        for value in (101, -1, "30", True):
            bad = self.request("/api/level", {"name": "volume", "value": value}, self.auth.token)
            self.assertEqual(bad[0], 422)

    def test_edit_reloads_and_bad_edit_keeps_last_good(self):
        old = self.deck.rev
        self.config.write_text('{"pages":[{"name":"새","keys":[{"label":"A","action":{"app":"Notes"}}]}]}', encoding="utf-8")
        stale = self.request("/api/press", dict(page=0, key=0, rev=old), self.auth.token)
        self.assertEqual(stale[0], 409)
        self.assertEqual(self.calls, [])
        self.config.write_text("{oops")
        state = self.request("/api/state", token=self.auth.token)[1]
        self.assertTrue(state["error"])
        self.assertEqual(state["pages"][0]["name"], "새")

    def test_state_does_not_expose_actions(self):
        state = self.request("/api/state", token=self.auth.token)[1]
        self.assertNotIn("action", json.dumps(state["pages"]))


if __name__ == "__main__":
    unittest.main()
