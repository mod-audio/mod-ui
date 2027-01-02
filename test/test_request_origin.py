#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 MOD Audio Limited
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Requests sent to the unit by other websites, and the copy of a factory pedalboard.

Run with:  python3 -m unittest discover -s test -p 'test_*.py'
The tests of the webserver itself are skipped where tornado or libmod_utils.so is missing.
"""

import os
import shutil
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from mod import request_origin as ro

try:
    from tornado.testing import AsyncHTTPTestCase
    from mod import webserver
except (ImportError, OSError):
    AsyncHTTPTestCase = object
    webserver = None

BROWSER = "Mozilla/5.0 (X11; Linux x86_64) Chrome/140.0"
UNIT    = "192.168.51.1"


class RulesTest(unittest.TestCase):
    def allowed(self, headers, host=UNIT, **kwargs):
        return ro.is_request_allowed(dict({"User-Agent": BROWSER}, **headers), host, **kwargs)

    def test_own_interface(self):
        self.assertTrue(self.allowed({"Origin": "http://192.168.51.1"}))
        self.assertTrue(self.allowed({"Referer": "http://192.168.51.1/settings"}))
        self.assertTrue(self.allowed({"X-Requested-With": "XMLHttpRequest"}))
        self.assertTrue(self.allowed({"Origin": "http://localhost:8888"}, host="localhost:8888"))
        self.assertTrue(self.allowed({"Origin": "http://MODdwarf.local"}, host="moddwarf.local"))
        self.assertTrue(self.allowed({"Origin": "https://unit.example"}, host="unit.example"))

    def test_other_websites(self):
        for source in ("http://evil.example", "https://evil.example", "null", "http://192.168.51.1.evil.example",
                       "http://192.168.51.1:8080", "http://192.168.51.1@evil.example", "https://mod.audio", "http://["):
            self.assertFalse(self.allowed({"Origin": source}), source)
            self.assertFalse(self.allowed({"Referer": source}), source)
        # Origin wins, and neither header can be made up for by the other
        self.assertFalse(self.allowed({"Origin": "http://evil.example", "Referer": "http://192.168.51.1/"}))

    def test_website_that_hides(self):
        self.assertFalse(self.allowed({}))
        self.assertTrue(self.allowed({}, direct_allowed=True))

    def test_not_a_browser(self):
        self.assertTrue(self.allowed({"User-Agent": "curl/8.5.0"}))
        self.assertTrue(ro.is_request_allowed({}, UNIT))

    def test_sites(self):
        for url in ("https://mod.audio", "https://pedalboards.mod.audio/x", "http://a.moddevices.com"):
            self.assertTrue(ro.is_mod_site(url), url)
        for url in ("https://evilmod.audio", "https://mod.audio.evil.example", "ftp://mod.audio"):
            self.assertFalse(ro.is_mod_site(url), url)
        for url in ("http://localhost:9000", "http://127.0.0.1:9000", "http://192.168.1.5:9000", "http://mymac.local:9000"):
            self.assertTrue(ro.is_local_sdk(url), url)
        for url in ("http://evil.example:9000", "http://8.8.8.8:9000", "http://localhost:9001", "http://localhost"):
            self.assertFalse(ro.is_local_sdk(url), url)


@unittest.skipIf(webserver is None, "needs tornado and libmod_utils.so")
class RenameTest(unittest.TestCase):
    def rename(self, before, title, newtitle):
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "a.ttl")
            with open(path, "wb") as fh:
                fh.write(before)
            webserver.rename_pedalboard_bundle(tmp, title, newtitle)
            with open(path, "rb") as fh:
                return fh.read()
        finally:
            shutil.rmtree(tmp)

    def test_titles(self):
        self.assertEqual(self.rename(b'doap:name "A" ;\r\n\xff', "A", "A (2)"), b'doap:name "A (2)" ;\r\n\xff')
        self.assertEqual(self.rename(b'doap:name "B" ;', "A", "A (2)"), b'doap:name "B" ;')
        self.assertEqual(self.rename('doap:name "It\'s \\"a/b\\" & é" ;'.encode(), 'It\'s "a/b" & é', 'It\'s "a/b" & é (2)'),
                         'doap:name "It\'s \\"a/b\\" & é (2)" ;'.encode())


@unittest.skipIf(webserver is None, "needs tornado and libmod_utils.so")
class WebserverTest(AsyncHTTPTestCase):
    def get_app(self):
        return webserver.application

    def status(self, path, headers, method="GET", body=None):
        return self.fetch(path, method=method, body=body, headers=dict({"User-Agent": BROWSER}, **headers)).code

    def test_every_json_handler_refuses_other_websites(self):
        "also catches a new prepare() that forgets to call the one of JsonRequestHandler"
        checked = 0
        for spec in webserver.application.handlers[0][1]:
            handler = spec.handler_class
            if not issubclass(handler, webserver.JsonRequestHandler) or handler is webserver.EffectT3KSelect:
                continue
            path = {
                webserver.EffectConnect: "/effect/connect/a/b,c/d",
                webserver.EffectDisconnect: "/effect/disconnect/a/b,c/d",
                webserver.RecordingPlay: "/recording/play/stop",
                webserver.TrueBypass: "/truebypass/Left/true",
                webserver.SetBufferSize: "/set_buffersize/128",
                getattr(webserver, 'CpuMonitor', None): "/cpu_monitor/0",
            }.get(handler)
            if path is None:
                path = spec.regex.pattern.rstrip("$").replace("/?", "").split("/*(")[0]
                if "/*(" in spec.regex.pattern:
                    path += "/graph/x"
            self.assertTrue(spec.regex.match(path), path)
            method = "GET" if handler.get is not webserver.web.RequestHandler.get else "POST"
            code = self.status(path, {"Origin": "http://evil.example"}, method, "" if method == "POST" else None)
            self.assertEqual(code, 403, path)
            checked += 1
        self.assertGreater(checked, 70)

    def test_pages_still_open_from_a_link(self):
        for handler in (webserver.TemplateHandler, webserver.TimelessStaticFileHandler):
            self.assertFalse(issubclass(handler, webserver.JsonRequestHandler))
        self.assertEqual(self.status("/hello", {"Origin": "https://pedalboards.mod.audio"}), 200)
        self.assertEqual(self.status("/hello", {}), 200)

    def test_factory_copy_does_not_run_commands(self):
        tmp = tempfile.mkdtemp()
        saved = (webserver.LV2_PEDALBOARDS_DIR, webserver.get_all_user_pedalboard_names,
                 webserver.get_pedalboard_info, webserver.reset_get_all_pedalboards_cache_with_refresh)
        try:
            source = os.path.join(tmp, "factory")
            marker = os.path.join(tmp, "marker")
            os.mkdir(source)
            webserver.LV2_PEDALBOARDS_DIR = tmp
            webserver.get_all_user_pedalboard_names = lambda: ()
            webserver.get_pedalboard_info = lambda path: {}
            webserver.reset_get_all_pedalboards_cache_with_refresh = lambda kind: None
            title = webserver.url_escape("x'; touch %s; '" % marker)
            code = self.status("/pedalboard/factorycopy/?bundlepath=%s&title=%s" % (source, title),
                               {"X-Requested-With": "XMLHttpRequest"})
            self.assertEqual(code, 200)
            self.assertFalse(os.path.exists(marker))
        finally:
            (webserver.LV2_PEDALBOARDS_DIR, webserver.get_all_user_pedalboard_names,
             webserver.get_pedalboard_info, webserver.reset_get_all_pedalboards_cache_with_refresh) = saved
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
