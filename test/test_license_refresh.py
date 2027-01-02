#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 MOD Audio Limited
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The refresh after licenses are installed: a running plugin that got its license is loaded again.

Run with:  python3 -m unittest discover -s test -p 'test_*.py'
Skipped where tornado or libmod_utils.so is missing.
"""

import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

try:
    from tornado.testing import AsyncHTTPTestCase
    from mod import licensing, webserver
except (ImportError, OSError):
    AsyncHTTPTestCase = object
    webserver = None


class DirectLoop(object):
    "in place of the main loop, where mod-ui has its startup work waiting"
    @classmethod
    def instance(cls):
        return cls

    @staticmethod
    def add_callback(function, *args):
        function(*args)


@unittest.skipIf(webserver is None, "needs tornado and libmod_utils.so")
class LicenseRefreshTest(AsyncHTTPTestCase):
    def get_app(self):
        return webserver.application

    def setUp(self):
        super(LicenseRefreshTest, self).setUp()
        self.reloads = []
        self.saved = (webserver.lv2_cleanup, webserver.lv2_init, webserver.SESSION.host.plugins, webserver.IOLoop)
        webserver.IOLoop = DirectLoop
        webserver.lv2_cleanup = webserver.lv2_init = lambda: None
        webserver.SESSION.host.plugins = {0: {'uri': "urn:pedalboard"}, 1: {'uri': "urn:paid"}}
        webserver.SESSION.reload_current_pedalboard = self.reloads.append

    def tearDown(self):
        (webserver.lv2_cleanup, webserver.lv2_init, webserver.SESSION.host.plugins, webserver.IOLoop) = self.saved
        del webserver.SESSION.reload_current_pedalboard
        del licensing.NEW_LICENSES[:]
        super(LicenseRefreshTest, self).tearDown()

    def refresh(self, *uris):
        licensing.NEW_LICENSES.extend(uris)
        self.assertEqual(self.fetch("/effect/refresh").code, 200)
        return len(self.reloads)

    def test_plugin_in_use(self):
        self.assertEqual(self.refresh(b"urn:other", b"urn:paid"), 1)
        self.assertEqual(licensing.NEW_LICENSES, [])

    def test_plugin_not_in_use(self):
        self.assertEqual(self.refresh(b"urn:other"), 0)

    def test_nothing_new(self):
        self.assertEqual(self.refresh(), 0)


if __name__ == "__main__":
    unittest.main()
