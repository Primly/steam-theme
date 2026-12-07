"""Web UI guard tests — spins up the real server on an ephemeral port and
throws hostile requests at it.

Run from the repo root:  python -m unittest discover -s tests -v
"""

import base64
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import webui  # noqa: E402


class ServerFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Keep tests independent of the developer's live LAN setting.
        cls.config_patch = mock.patch.object(webui, "load_config", lambda: {})
        cls.config_patch.start()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), webui.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.config_patch.stop()

    def req(self, path, method="GET", host=None, origin=None, fetchsite=None,
            body=None, raw=None, auth=None):
        host = host or f"127.0.0.1:{self.port}"
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}",
                                   method=method)
        r.add_header("Host", host)
        if origin:
            r.add_header("Origin", origin)
        if fetchsite:
            r.add_header("Sec-Fetch-Site", fetchsite)
        if auth:
            token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
            r.add_header("Authorization", f"Basic {token}")
        data = raw if raw is not None else (
            json.dumps(body).encode() if body is not None else None)
        if data:
            r.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(r, data=data, timeout=5) as resp:
                return resp.status
        except urllib.error.HTTPError as e:
            return e.code


class TestLocalOnlyGuard(ServerFixture):
    def test_legit_localhost_ok(self):
        self.assertEqual(self.req("/api/config"), 200)
        self.assertEqual(self.req("/api/config",
                                  host=f"localhost:{self.port}"), 200)

    def test_dns_rebinding_rejected(self):
        # an attacker domain resolving to 127.0.0.1 sends its own Host header
        self.assertEqual(self.req("/api/config", host="evil.com"), 403)
        self.assertEqual(self.req("/api/config", host="127.0.0.1.evil.com"), 403)
        self.assertEqual(self.req("/api/config", host="169.254.1.1"), 403)

    def test_cross_origin_post_rejected(self):
        self.assertEqual(self.req("/api/config", "POST",
                                  origin="https://evil.com", body={"a": 1}), 403)
        self.assertEqual(self.req("/api/config", "POST",
                                  origin="null", body={"a": 1}), 403)

    def test_sec_fetch_site_cross_site_rejected(self):
        self.assertEqual(self.req("/api/config", "POST",
                                  fetchsite="cross-site", body={"a": 1}), 403)

    def test_cross_port_localhost_rejected(self):
        # a compromised page served by ANOTHER local app (LM Studio :1234,
        # SignalRGB :16038, any dev server) must not be able to POST to us
        self.assertEqual(self.req("/api/config", "POST",
                                  origin="http://127.0.0.1:1234",
                                  body={"a": 1}), 403)
        self.assertEqual(self.req("/api/config", "POST",
                                  origin="http://localhost:16038",
                                  body={"a": 1}), 403)
        self.assertEqual(self.req("/api/config", "POST",
                                  origin="https://localhost",
                                  body={"a": 1}), 403)

    def test_local_origin_post_accepted(self):
        # must reach validation (400 for junk), not the guard (403)
        self.assertEqual(self.req("/api/config", "POST",
                                  origin=f"http://127.0.0.1:{self.port}",
                                  body={"cache_dir": "../../Windows"}), 400)


class TestLANAccess(ServerFixture):
    def setUp(self):
        self.password = "a long test passphrase"
        self.auth = ("admin", self.password)
        self.cfg = {"lan": {"enabled": True, "username": "admin",
                            "password_hash": webui._hash_password(self.password)}}
        self.host = f"192.168.1.50:{self.port}"
        with webui._AUTH_CACHE_LOCK:
            webui._AUTH_CACHE.clear()

    def test_credential_required_for_local_and_lan_requests(self):
        with mock.patch.object(webui, "load_config", lambda: self.cfg):
            self.assertEqual(self.req("/api/config"), 401)
            self.assertEqual(self.req("/api/config", host=self.host), 401)
            self.assertEqual(self.req("/api/config", host=self.host,
                                      auth=("admin", "wrong password")), 401)
            self.assertEqual(self.req("/api/config", host=self.host,
                                      auth=("wrong", self.password)), 401)
            self.assertEqual(self.req("/api/config", host=self.host,
                                      auth=self.auth), 200)

    def test_lan_host_allowlist_and_rebinding_defense(self):
        machine = socket.gethostname()
        with mock.patch.object(webui, "load_config", lambda: self.cfg):
            for host in (self.host, f"{machine}:{self.port}",
                         f"{machine}.local:{self.port}"):
                self.assertEqual(self.req("/api/config", host=host,
                                          auth=self.auth), 200, host)
            for host in ("evil.com", "192.168.1.50.evil.com",
                         "169.254.1.1", "8.8.8.8"):
                self.assertEqual(self.req("/api/config", host=host,
                                          auth=self.auth), 403, host)

    def test_private_host_still_rejected_when_lan_disabled(self):
        disabled = {"lan": {"enabled": False,
                            "password_hash": self.cfg["lan"]["password_hash"]}}
        with mock.patch.object(webui, "load_config", lambda: disabled):
            self.assertEqual(self.req("/api/config", host=self.host,
                                      auth=self.auth), 403)

    def test_lan_origin_must_match_requested_host(self):
        with mock.patch.object(webui, "load_config", lambda: self.cfg):
            # Reaches config validation (400), rather than the request guard.
            self.assertEqual(self.req(
                "/api/config", "POST", host=self.host,
                origin=f"http://{self.host}", auth=self.auth,
                body={"cache_dir": "../../Windows"}), 400)
            self.assertEqual(self.req(
                "/api/config", "POST", host=self.host,
                origin=f"http://192.168.1.51:{self.port}", auth=self.auth,
                body={"cache_dir": "../../Windows"}), 403)

    def test_successful_verification_is_cached(self):
        with mock.patch.object(webui, "load_config", lambda: self.cfg), \
                mock.patch.object(webui, "_verify_password",
                                  wraps=webui._verify_password) as verify:
            self.assertEqual(self.req("/api/config", host=self.host,
                                      auth=self.auth), 200)
            self.assertEqual(self.req("/api/config", host=self.host,
                                      auth=self.auth), 200)
            self.assertEqual(verify.call_count, 1)

    def test_password_change_invalidates_cached_verification(self):
        new_password = "a different long passphrase"
        with mock.patch.object(webui, "load_config", lambda: self.cfg):
            self.assertEqual(self.req("/api/config", host=self.host,
                                      auth=self.auth), 200)
            self.cfg["lan"]["password_hash"] = webui._hash_password(new_password)
            self.assertEqual(self.req("/api/config", host=self.host,
                                      auth=self.auth), 401)
            self.assertEqual(self.req("/api/config", host=self.host,
                                      auth=("admin", new_password)), 200)

    def test_enable_takes_effect_after_restart(self):
        # A running loopback server must not demand the new credential from
        # the same Save & apply flow before it can actually listen on the LAN.
        self.httpd.lan_mode = False
        try:
            with mock.patch.object(webui, "load_config", lambda: self.cfg):
                self.assertEqual(self.req("/api/config"), 200)
                self.assertEqual(self.req("/api/config", host=self.host,
                                          auth=self.auth), 403)
        finally:
            del self.httpd.lan_mode


class TestLANConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "config.json")
        self.patch = mock.patch.object(webui, "CONFIG_PATH", self.path)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_password_hash_verifies_and_rejects_tampering(self):
        encoded = webui._hash_password("a long test passphrase")
        self.assertTrue(webui._verify_password("a long test passphrase", encoded))
        self.assertFalse(webui._verify_password("wrong", encoded))
        self.assertFalse(webui._verify_password("a long test passphrase",
                                                encoded[:-2] + "xx"))
        self.assertFalse(webui._verify_password("a long test passphrase", "junk"))

    def test_enable_requires_a_password(self):
        with self.assertRaisesRegex(ValueError, "set a LAN password"):
            webui.save_config({"lan": {"enabled": True, "username": "admin"}})
        self.assertFalse(os.path.exists(self.path))

    def test_hash_is_hidden_and_blank_password_preserves_it(self):
        password = "a long test passphrase"
        result = webui.save_config({"steam_api_key": "secret",
                                    "lan": {"enabled": True, "username": "admin",
                                            "password": password}})
        self.assertTrue(result["lan_restart_required"])
        with open(self.path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn(password, text)
        saved = json.loads(text)
        stored_hash = saved["lan"]["password_hash"]
        self.assertTrue(webui._verify_password(password, stored_hash))
        public = webui._public_config(saved)
        self.assertNotIn("password_hash", public["lan"])
        self.assertNotIn("password", public["lan"])
        self.assertTrue(public["lan"]["password_set"])
        result = webui.save_config(public)
        self.assertFalse(result["lan_restart_required"])
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["lan"]["password_hash"], stored_hash)

    def test_invalid_credential_fields_rejected(self):
        for lan in ({"enabled": True, "password": "short"},
                    {"enabled": "true", "password": "a long test passphrase"},
                    {"enabled": True, "username": "bad:name",
                     "password": "a long test passphrase"},
                    {"enabled": True, "username": [],
                     "password": "a long test passphrase"},
                    {"enabled": True, "username": "admin", "password": []}):
            with self.subTest(lan=lan), self.assertRaises(ValueError):
                webui.save_config({"lan": lan})


class TestServeBinding(unittest.TestCase):
    def test_bind_address_requires_enabled_valid_credential(self):
        valid = {"lan": {"enabled": True, "username": "admin",
                         "password_hash": webui._hash_password(
                             "a long test passphrase")}}
        for cfg, expected, lan_mode in (
                ({}, "127.0.0.1", False),
                ({"lan": {"enabled": True}}, "127.0.0.1", False),
                (valid, "0.0.0.0", True)):
            with self.subTest(expected=expected, lan_mode=lan_mode), \
                    mock.patch.object(webui, "load_config", lambda: cfg), \
                    mock.patch.object(webui, "ThreadingHTTPServer") as constructor:
                server = constructor.return_value
                server.serve_forever.side_effect = KeyboardInterrupt
                webui.serve(open_browser=False)
                constructor.assert_called_once_with((expected, 8765), webui.Handler)
                self.assertEqual(server.lan_mode, lan_mode)
                server.server_close.assert_called_once_with()


class TestBodyValidation(ServerFixture):
    def test_empty_body_rejected(self):
        self.assertEqual(self.req("/api/config", "POST", raw=b""), 400)

    def test_invalid_json_rejected(self):
        self.assertEqual(self.req("/api/config", "POST", raw=b"{nope"), 400)

    def test_non_object_rejected(self):
        self.assertEqual(self.req("/api/config", "POST", raw=b'"string"'), 400)

    def test_oversized_body_rejected(self):
        big = b'{"pad":"' + b"A" * (webui.MAX_BODY_BYTES + 1000) + b'"}'
        self.assertEqual(self.req("/api/config", "POST", raw=big), 400)

    def test_redo_mode_allowlist(self):
        self.assertEqual(self.req("/api/redo", "POST", body={"mode": "nope"}), 400)

    def test_apply_theme_key_validated(self):
        for bad in ("../../evil", "a b", "", "a|b", "..\\.."):
            self.assertEqual(
                self.req("/api/apply-theme", "POST", body={"key": bad}), 400)


class TestArtEndpoint(ServerFixture):
    def test_traversal_rejected(self):
        self.assertEqual(self.req("/api/art?key=../../../..&role=hero"), 404)

    def test_bad_role_rejected(self):
        self.assertEqual(self.req("/api/art?key=x&role=../../evil"), 400)

    def test_missing_art_404(self):
        self.assertEqual(self.req("/api/art?key=no_such_game&role=hero"), 404)

    def test_bad_candidate_index_400(self):
        self.assertEqual(self.req("/api/art?key=x&role=hero&i=abc"), 400)
        self.assertEqual(self.req("/api/art?key=x&role=hero&i=1%20OR%201"), 400)

    def test_out_of_range_candidate_404(self):
        self.assertEqual(
            self.req("/api/art?key=no_such_game&role=hero&i=99"), 404)


class TestHeroChoiceEndpoint(ServerFixture):
    def test_bad_key_rejected(self):
        for bad in ("../../evil", "a b", "", "a|b"):
            self.assertEqual(self.req("/api/hero-choice", "POST",
                                      body={"key": bad, "index": 0}), 400)

    def test_bad_index_rejected(self):
        for bad in ("nope", None, [1], {"x": 1}):
            self.assertEqual(self.req("/api/hero-choice", "POST",
                                      body={"key": "440", "index": bad}), 400)

    def test_non_current_theme_rejected(self):
        # a well-formed key that is not the currently-applied theme must be
        # refused before any file is touched
        code = self.req("/api/hero-choice", "POST",
                        body={"key": "definitely_not_current_987654",
                              "index": 0})
        self.assertEqual(code, 400)


class TestFetchAllEndpoints(ServerFixture):
    def test_status_shape(self):
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/fetch-all-status")
        with urllib.request.urlopen(r, timeout=5) as resp:
            data = json.loads(resp.read())
        self.assertIn("running", data)
        self.assertIn("done", data)
        self.assertIn("total", data)

    def test_double_start_rejected(self):
        # simulate a running fetch without starting a worker (no network)
        webui.FETCH_ALL["running"] = True
        try:
            self.assertEqual(self.req("/api/fetch-all", "POST", body={}), 409)
        finally:
            webui.FETCH_ALL["running"] = False

    def test_cancel_when_idle_is_harmless(self):
        webui.FETCH_ALL["running"] = False
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/fetch-all-cancel",
            method="POST", data=b"{}",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=5) as resp:
            data = json.loads(resp.read())
        self.assertFalse(data["ok"])

    def test_upscale_option_requires_upscaling_enabled(self):
        # opting into credits with upscaling disabled must fail BEFORE the
        # worker thread starts (no silent fetch-only surprise)
        import main
        webui.FETCH_ALL["running"] = False
        with mock.patch.object(main, "load_config",
                               lambda: {"upscaling": {"enabled": False}}):
            code = self.req("/api/fetch-all", "POST", body={"upscale": True})
        self.assertEqual(code, 400)
        self.assertFalse(webui.FETCH_ALL["running"])  # nothing started

    def test_upscale_estimate_endpoint_passthrough(self):
        import main
        with mock.patch.object(main, "upscale_pending_estimate",
                               lambda cfg, log: {"games": 2, "images": 5}):
            r = urllib.request.Request(
                f"http://127.0.0.1:{self.port}/api/fetch-all-upscale-estimate")
            with urllib.request.urlopen(r, timeout=5) as resp:
                data = json.loads(resp.read())
        self.assertTrue(data["ok"])
        self.assertEqual(data["images"], 5)
        self.assertEqual(data["games"], 2)


class TestGalleryAllThemes(ServerFixture):
    """The gallery lists EVERY cached game — including art-only entries
    that were fetched (Ultimate Fetch) but never displayed."""

    def setUp(self):
        super().setUp()
        import main, tempfile
        self.tmp = tempfile.mkdtemp(dir=main.BASE_DIR)
        self.addCleanup(lambda: __import__("shutil").rmtree(
            self.tmp, ignore_errors=True))
        rel = os.path.relpath(self.tmp, main.BASE_DIR)
        self.cfg = {"cache_dir": rel,
                    "state_file": os.path.join(rel, "state.json"),
                    "log_file": os.path.join(rel, "x.log"),
                    "steam_api_key": "k", "steam_id64": "1"}
        # themed entry
        c1 = os.path.join(self.tmp, "440")
        os.makedirs(os.path.join(c1, "slides"))
        os.makedirs(c1, exist_ok=True)
        for n in ("hero_1.jpg", "logo.jpg", "icon.png"):
            open(os.path.join(c1, n), "wb").write(b"x")
        open(os.path.join(c1, main.theme_mod.THEME_FILENAME), "w").write("[Theme]")
        json.dump({"theme_name": "Red Sand", "game_name": "TF2",
                   "accent": "#aa3333", "appearance": "dark"},
                  open(os.path.join(c1, "palette.json"), "w"))
        # art-only entry (fetched, never themed)
        c2 = os.path.join(self.tmp, "570")
        os.makedirs(c2)
        for n in ("hero_1.jpg", "hero_2.jpg", "logo.jpg"):
            open(os.path.join(c2, n), "wb").write(b"x")
        # empty folder: nothing to show
        os.makedirs(os.path.join(self.tmp, "730"))
        self.themes = None
        p1 = mock.patch.object(main, "load_config", lambda: self.cfg)
        p2 = mock.patch.object(webui, "_game_names",
                               lambda cfg: {"570": "Dota 2"})
        for p in (p1, p2):
            p.start()
            self.addCleanup(p.stop)

    def test_lists_themed_and_unthemed(self):
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/gallery")
        with urllib.request.urlopen(r, timeout=5) as resp:
            data = json.loads(resp.read())
        themes = {t["key"]: t for t in data["themes"]}
        self.assertEqual(set(themes), {"440", "570"})   # 730 skipped
        self.assertTrue(themes["440"]["themed"])
        self.assertEqual(themes["440"]["theme_name"], "Red Sand")
        self.assertFalse(themes["570"]["themed"])
        self.assertEqual(themes["570"]["game_name"], "Dota 2")
        self.assertEqual(themes["570"]["hero_count"], 2)
        # themed entries sort first
        self.assertEqual(data["themes"][0]["key"], "440")

    def test_gallery_includes_even_never_themed_without_names(self):
        with mock.patch.object(webui, "_game_names", lambda cfg: {}):
            r = urllib.request.Request(
                f"http://127.0.0.1:{self.port}/api/gallery")
            with urllib.request.urlopen(r, timeout=5) as resp:
                data = json.loads(resp.read())
        node = next(t for t in data["themes"] if t["key"] == "570")
        self.assertEqual(node["game_name"], "app 570")

    def test_apply_unthemed_generates_from_cached_art(self):
        import main, time as _t
        calls = []

        def apply_from_cache(cfg, log, key):
            raise FileNotFoundError("no cached theme")

        def check(cfg, log, force=False, appid_override=None):
            calls.append((force, appid_override))
        with mock.patch.object(main, "reapply_from_cache",
                                apply_from_cache), \
                mock.patch.object(main, "check_once", check):
            self.assertEqual(self.req("/api/apply-theme", "POST",
                                      body={"key": "570"}), 200)
            for _ in range(50):
                if calls:
                    break
                _t.sleep(0.1)
        self.assertEqual(calls, [(True, 570)])


class TestRegenEndpoints(ServerFixture):
    def test_status_shape(self):
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/regenerate-all-status")
        with urllib.request.urlopen(r, timeout=5) as resp:
            data = json.loads(resp.read())
        self.assertIn("running", data)
        self.assertIn("videos", data)

    def test_double_start_rejected(self):
        webui.REGEN["running"] = True
        try:
            self.assertEqual(self.req("/api/regenerate-all", "POST",
                                      body={}), 409)
        finally:
            webui.REGEN["running"] = False

    def test_blocked_while_ultimate_fetch_runs(self):
        webui.FETCH_ALL["running"] = True
        try:
            self.assertEqual(self.req("/api/regenerate-all", "POST",
                                      body={}), 409)
        finally:
            webui.FETCH_ALL["running"] = False
        # ...and Ultimate Fetch is blocked while regenerate runs
        webui.REGEN["running"] = True
        try:
            self.assertEqual(self.req("/api/fetch-all", "POST",
                                      body={}), 409)
        finally:
            webui.REGEN["running"] = False

    def test_cancel_when_idle_rejected(self):
        webui.REGEN["running"] = False
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/regenerate-all-cancel",
            method="POST", data=b"{}",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=5) as resp:
            data = json.loads(resp.read())
        self.assertFalse(data["ok"])

    def test_start_runs_worker_and_reports_stats(self):
        # start a real worker against a tiny empty cache dir: it finishes
        # quickly and the status endpoint shows the final stats
        import main, tempfile, time as _t
        tmp = tempfile.mkdtemp(dir=main.BASE_DIR)
        self.addCleanup(lambda: __import__("shutil").rmtree(
            tmp, ignore_errors=True))
        os.makedirs(os.path.join(tmp, "440"))
        rel = os.path.relpath(tmp, main.BASE_DIR)
        cfg = {"cache_dir": rel, "log_file": os.path.join(rel, "x.log"),
               "hero": {"count": 1}, "livewall": {"enabled": False},
               "upscaling": {"enabled": False}}
        webui.REGEN.update(running=False, stats=None, error=None)
        with mock.patch.object(main, "load_config", lambda: cfg), \
                mock.patch.object(main.artwork, "fetch_artwork",
                                  lambda *a, **k: None):
            code = self.req("/api/regenerate-all", "POST",
                            body={"videos": False})
            self.assertEqual(code, 200)
            for _ in range(50):
                if not webui.REGEN["running"]:
                    break
                _t.sleep(0.1)
        self.assertFalse(webui.REGEN["running"])
        self.assertIsNotNone(webui.REGEN["stats"])
        self.assertEqual(webui.REGEN["stats"]["total"], 1)
        webui.REGEN.update(stats=None, error=None)


class TestComfyEndpoint(ServerFixture):
    def _post(self, body):
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/test/comfy",
            method="POST", data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=5) as resp:
            return json.loads(resp.read())

    def test_bad_host_rejected_before_any_network(self):
        # no mocking: the host regex must reject this before requests is used
        data = self._post({"host": "evil.com/x", "port": 8188})
        self.assertFalse(data["ok"])
        self.assertIn("bad host", data["error"])

    def test_bad_port_rejected(self):
        for bad in ("nope", 0, 70000):
            data = self._post({"host": "127.0.0.1", "port": bad})
            self.assertFalse(data["ok"])
            self.assertIn("bad port", data["error"])

    def test_unreachable_server(self):
        import requests
        with mock.patch.object(
                webui.requests, "get",
                side_effect=requests.RequestException("nope")):
            data = self._post({"host": "127.0.0.1", "port": 8188})
        self.assertFalse(data["ok"])
        self.assertIn("unreachable", data["error"])

    def test_non_200_system_stats(self):
        with mock.patch.object(webui.requests, "get") as g:
            g.return_value = mock.Mock(status_code=500)
            data = self._post({"host": "127.0.0.1", "port": 8188})
        self.assertFalse(data["ok"])
        self.assertIn("500", data["error"])

    def test_success_reports_gpu_and_default_workflow_ok(self):
        with mock.patch.object(webui.requests, "get") as g:
            r = mock.Mock(status_code=200)
            r.json = lambda: {"devices": [{"name": "NVIDIA RTX 4090"}]}
            g.return_value = r
            data = self._post({"host": "127.0.0.1", "port": 8188,
                               "workflow": ""})  # empty = built-in default
        self.assertTrue(data["ok"], data)
        self.assertIn("NVIDIA RTX 4090", data["detail"])

    def test_connected_but_workflow_json_broken(self):
        with mock.patch.object(webui.requests, "get") as g:
            r = mock.Mock(status_code=200)
            r.json = lambda: {"devices": []}
            g.return_value = r
            data = self._post({"host": "127.0.0.1", "port": 8188,
                               "workflow": "{bad json"})
        self.assertFalse(data["ok"])
        self.assertIn("workflow", data["error"])

    def test_connected_but_workflow_missing_required_nodes(self):
        with mock.patch.object(webui.requests, "get") as g:
            r = mock.Mock(status_code=200)
            r.json = lambda: {"devices": []}
            g.return_value = r
            data = self._post({"host": "127.0.0.1", "port": 8188,
                               "workflow": '{"1": {"class_type": "KSampler"}}'})
        self.assertFalse(data["ok"])
        self.assertIn("workflow", data["error"])

    def test_per_role_workflow_validated_and_named_in_error(self):
        with mock.patch.object(webui.requests, "get") as g:
            r = mock.Mock(status_code=200)
            r.json = lambda: {"devices": []}
            g.return_value = r
            data = self._post({"host": "127.0.0.1", "port": 8188,
                               "workflow": "",
                               "workflows": {"hero": "{bad json"}})
        self.assertFalse(data["ok"])
        self.assertIn("hero workflow", data["error"])

    def test_per_role_missing_nodes_named_in_error(self):
        with mock.patch.object(webui.requests, "get") as g:
            r = mock.Mock(status_code=200)
            r.json = lambda: {"devices": []}
            g.return_value = r
            data = self._post({"host": "127.0.0.1", "port": 8188,
                               "workflow": "",
                               "workflows": {
                                   "logo": '{"1": {"class_type": "KSampler"}}'}})
        self.assertFalse(data["ok"])
        self.assertIn("logo workflow", data["error"])

    def test_empty_per_role_overrides_are_skipped(self):
        with mock.patch.object(webui.requests, "get") as g:
            r = mock.Mock(status_code=200)
            r.json = lambda: {"devices": []}
            g.return_value = r
            data = self._post({"host": "127.0.0.1", "port": 8188,
                               "workflow": "",
                               "workflows": {"hero": "", "logo": "  "}})
        self.assertTrue(data["ok"], data)

    def test_default_workflow_served_over_http(self):
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/comfy-default-workflow")
        with urllib.request.urlopen(r, timeout=5) as resp:
            data = json.loads(resp.read())
        self.assertTrue(data["ok"])
        self.assertIn("LoadImage", data["workflow"])
        self.assertIn("SaveImage", data["workflow"])


if __name__ == "__main__":
    unittest.main()
