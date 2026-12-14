"""
The bundled timer sounds as URLs, for a speaker that is not the Echo.

When replyTarget names a Home Assistant media player and replySpeakerCare is on,
a finished timer rings there (em_alarm), and the player has to fetch the sound
from somewhere. The controller's device-link port is the one listener every
deployment exposes to the LAN (the dashboard is ingress-only in the add-on), so
it answers a plain GET for these few bundled files before the WebSocket
handshake, as WAV (a Sonos clip announcement plays only MP3 and WAV). It serves
nothing else and takes no input.
"""

from __future__ import annotations

from http import HTTPStatus

from websockets.datastructures import Headers
from websockets.http11 import Response

import em_sounds

PREFIX = "/sounds/"
SUFFIX = ".wav"


async def process_request(connection, request):
    """websockets `process_request`: answer GET /sounds/<id>.wav for a bundled id,
    let everything else (the device WebSockets) through to the handshake."""
    path = request.path
    if not (path.startswith(PREFIX) and path.endswith(SUFFIX)):
        return None
    sound_id = path[len(PREFIX):-len(SUFFIX)]
    body = await em_sounds.wav(sound_id) if sound_id in em_sounds.BUILTIN else b""
    if not body:
        return Response(HTTPStatus.NOT_FOUND.value, "Not Found", Headers(), b"")
    headers = Headers([("Content-Type", "audio/wav"),
                       ("Content-Length", str(len(body))),
                       ("Cache-Control", "max-age=3600")])
    return Response(HTTPStatus.OK.value, "OK", headers, body)
