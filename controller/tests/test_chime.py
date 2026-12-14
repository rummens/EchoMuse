"""The bundled timer sounds as URLs a speaker fetches (em_chime): WAV, nothing else."""
import asyncio

import em_chime
import em_sounds


class Req:
    def __init__(self, path): self.path = path


def _get(path):
    return asyncio.run(em_chime.process_request(None, Req(path)))


def test_only_a_bundled_wav_is_answered_and_everything_else_goes_to_the_handshake():
    for path in ("/control", "/", "/sounds/../em_db.py", "/sounds/default.flac",
                 "/sounds/default.wav?x=1", "/other/default.wav"):
        assert _get(path) is None, path


def test_an_unknown_sound_is_not_found():
    assert _get("/sounds/nope.wav").status_code == 404
    assert _get("/sounds/../etc/passwd.wav").status_code == 404


def test_every_bundled_sound_is_served_as_wav():
    for sound_id in em_sounds.BUILTIN:
        r = _get(f"/sounds/{sound_id}.wav")
        assert r.status_code == 200, sound_id
        assert r.headers["Content-Type"] == "audio/wav"
        assert r.body[:4] == b"RIFF" and r.body[8:12] == b"WAVE"
        assert r.headers["Content-Length"] == str(len(r.body))
