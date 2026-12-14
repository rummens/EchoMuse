"""
The timer chime as a URL, for a speaker that is not the Echo.

When replyTarget names a Home Assistant media player, a finished timer rings
there (em_alarm), and the player has to fetch the sound from somewhere. The
controller's own device-link port is the one listener every deployment exposes
to the LAN (the dashboard is ingress-only in the add-on), so it answers a plain
GET for this one bundled file before the WebSocket handshake. It serves nothing
else and takes no input; the chime is CC BY 4.0 (sounds/LICENSE.md).
"""

from __future__ import annotations

import os
from http import HTTPStatus

from websockets.datastructures import Headers
from websockets.http11 import Response

import em_timers

PATH = "/sounds/timer_finished.flac"


def _body() -> bytes:
    with open(em_timers.ALARM_SOUND_FILE, "rb") as f:
        return f.read()


def process_request(connection, request):
    """websockets `process_request`: answer GET PATH, let everything else
    (the device WebSockets) through to the handshake."""
    if request.path != PATH:
        return None
    try:
        body = _body()
    except OSError:
        return Response(HTTPStatus.NOT_FOUND.value, "Not Found", Headers(), b"")
    headers = Headers([("Content-Type", "audio/flac"),
                       ("Content-Length", str(len(body))),
                       ("Cache-Control", "max-age=3600")])
    return Response(HTTPStatus.OK.value, "OK", headers, body)


def url(link: dict) -> str:
    """Where a speaker on the LAN fetches it ("" before the listener is up)."""
    return f"http://{link['ip']}:{link['port']}{PATH}" if link.get("ip") else ""
