# SPDX-FileCopyrightText: 2026 MOD Audio Limited
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Where a request to the webserver comes from.

mod-ui has no login: any page open in the user's browser can send requests to the unit. These rules tell the
requests of our own interface, and of the sites that work with it, from those of any other website.
Programs that are not a browser (curl, scripts) are not affected.
"""

import re

from ipaddress import ip_address
from urllib.parse import urlsplit

MOD_DOMAINS = ("mod.audio", "moddevices.com")
SDK_PORT    = 9000

def _split(url):
    "(scheme, host, port) of an http(s) url or origin, None for anything else"
    try:
        parts = urlsplit(url)
        port  = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return (parts.scheme, parts.hostname, port or (443 if parts.scheme == "https" else 80))

def is_same_host(url, host):
    """url: an Origin or Referer header. host: the Host header of the request
    The scheme is not compared: behind an https proxy we only see http."""
    theirs = _split(url)
    ours   = _split("%s://%s" % (theirs[0], host)) if theirs else None
    return ours is not None and theirs == ours

def is_mod_site(url):
    site = _split(url)
    return site is not None and any(site[1] == d or site[1].endswith("." + d) for d in MOD_DOMAINS)

def is_local_sdk(url):
    "the MOD SDK, which runs on the user's computer or network"
    site = _split(url)
    if site is None or site[0] != "http" or site[2] != SDK_PORT:
        return False
    host = site[1]
    try:
        address = ip_address(host)
    except ValueError:
        return "." not in host or host.endswith(".local")
    return address.is_private or address.is_loopback

def is_request_allowed(headers, host, site_allowed=None, direct_allowed=False):
    """headers:        anything with get(name), case-insensitive
    site_allowed:   function (url), says if another site may send this request
    direct_allowed: a browser may open this address without saying where it comes from (typed by the user)
    """
    source = headers.get("Origin") or headers.get("Referer")
    if source:
        return is_same_host(source, host) or bool(site_allowed is not None and site_allowed(source))

    # Another website cannot add this header without asking first, and we never allow it. jQuery sends it.
    if headers.get("X-Requested-With"):
        return True

    # A website can hide where it is from in a GET, but not that it runs in a browser.
    return direct_allowed or not re.match(r"Mozilla/", headers.get("User-Agent") or "")
