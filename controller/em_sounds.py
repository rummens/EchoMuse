"""
Which sound a finished timer rings, and how it reaches each speaker.

The Echo plays raw PCM (`pcm`); a speaker behind Home Assistant fetches a URL
(`speaker_url`), and a Sonos clip announcement only plays MP3 or WAV (HA says so
in its log), so the bundled sounds are served as WAV (`wav`, em_chime) and a
custom URL is passed through as given, for the person to make playable.

`timerSound` is a bundled id or "custom"; `timerSoundUrl` is the custom sound,
an http(s) URL or a Home Assistant media-source id (a file in HA's media
folder). The controller can decode only a URL for its own ring on the Echo; a
media-source id rings on the speaker, and the Echo falls back to DEFAULT.
"""

from __future__ import annotations

import asyncio
import logging
import os

import em_wire

log = logging.getLogger("echomuse")

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")
DEFAULT = "default"
CUSTOM = "custom"
# id -> (dashboard label, file). `default` is HA Voice PE's, the others are
# synthesised for this project (sounds/LICENSE.md).
BUILTIN = {
    DEFAULT: ("Home Assistant Voice PE", "timer_finished.flac"),
    "bell":  ("Bell",  "timer_bell.flac"),
    "chime": ("Chime", "timer_chime.flac"),
    "beep":  ("Beep",  "timer_beep.flac"),
}
URL_MAX = 2048
CUSTOM_MAX_S = 20          # a custom sound is read for at most this long
_FETCH_TIMEOUT_S = 20

_pcm_cache: dict[str, bytes] = {}
_wav_cache: dict[str, bytes] = {}


def valid_choice(value: str) -> bool:
    return value in BUILTIN or value == CUSTOM


def valid_url(value: str) -> bool:
    """"" (unset), an http(s) URL, or a media-source id; no spaces or controls."""
    if value == "":
        return True
    return (len(value) <= URL_MAX and value.isprintable() and " " not in value
            and value.startswith(("http://", "https://", "media-source://")))


def path_for(sound_id: str) -> str | None:
    entry = BUILTIN.get(sound_id)
    return os.path.join(_DIR, entry[1]) if entry else None


def source_for(device) -> str:
    """What this device's timer rings: a bundled id, or a custom URL/id."""
    sound = getattr(device, "timer_sound", DEFAULT)
    url = getattr(device, "timer_sound_url", "")
    if sound == CUSTOM and url and valid_url(url):
        return url
    return sound if sound in BUILTIN else DEFAULT


def speaker_url(source: str, link: dict) -> str:
    """The URL a speaker plays for `source` ("" when it cannot be built)."""
    if source in BUILTIN:
        return f"http://{link['ip']}:{link['port']}/sounds/{source}.wav" if link.get("ip") else ""
    return source


async def _ffmpeg(args: list[str]) -> bytes:
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", *args,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), _FETCH_TIMEOUT_S)
    except (FileNotFoundError, asyncio.TimeoutError) as e:
        log.error(f"Timer sound: ffmpeg did not run ({e!r})")
        return b""
    if proc.returncode != 0 or not out:
        log.error(f"Timer sound failed to decode ({err.decode(errors='replace').strip()[:200]})")
        return b""
    return out


async def pcm(source: str) -> bytes:
    """`source` as 48kHz mono S16 PCM for the Echo's speaker (cached). A custom
    sound that cannot be read falls back to DEFAULT, so an alarm is never silent."""
    if source in _pcm_cache:
        return _pcm_cache[source]
    src = path_for(source) if source in BUILTIN else (
        source if source.startswith(("http://", "https://")) else None)
    data = b""
    if src is not None:
        cap = [] if source in BUILTIN else ["-t", str(CUSTOM_MAX_S)]
        data = await _ffmpeg(["-i", src, *cap, "-f", "s16le", "-acodec", "pcm_s16le",
                              "-ar", str(em_wire.SPEAKER_RATE), "-ac", "1", "-"])
    if not data and source != DEFAULT:
        log.warning(f"Timer sound {source[:80]!r} is not playable on the Echo; using the default")
        return await pcm(DEFAULT)
    if data:
        _pcm_cache[source] = data
    return data


async def wav(sound_id: str) -> bytes:
    """A bundled sound as WAV, for a speaker's clip announcement (cached)."""
    if sound_id not in BUILTIN:
        return b""
    if sound_id not in _wav_cache:
        data = await _ffmpeg(["-i", path_for(sound_id), "-f", "wav", "-acodec", "pcm_s16le",
                              "-ar", str(em_wire.SPEAKER_RATE), "-ac", "1", "-"])
        if data:
            _wav_cache[sound_id] = data
    return _wav_cache.get(sound_id, b"")
