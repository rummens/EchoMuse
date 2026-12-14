"""
Where a voice reply is played: the Echo, or another Home Assistant speaker.

The controller already speaks ESPHome to Home Assistant, and HA already offers
a satellite the right to call a HA action (`SubscribeHomeassistantServicesRequest`,
answered by ticking "Allow the device to perform Home Assistant actions" on the
ESPHome entry). So a redirected reply is a `media_player.play_media` action
sent over the satellite connection, with HA's own TTS URL, and the audio is
never streamed to the Echo. No HA token and no `homeassistant_api` permission
is involved (#171, em_cacerts).

Pure: asyncio and the standard library, plus the vendored protobuf module for
message construction. No import of em_esphome or aiohttp, so the test suite
can load it (em_earlytts and em_announce follow the same rule).

The device setting is `replyTarget`:
  ""                         the Echo plays the reply (default; nothing here runs)
  "media_player.<object_id>" play it on that player (and fire the event)
  "event"                    fire the event only; an automation plays it
"""

from __future__ import annotations

import asyncio
import re
from typing import Optional


# How long HA has to confirm the action before the reply plays on the Echo
# instead. Nothing has played by then, so this is added delay, not a gap.
# Provisional: Phase 0 against a real HA gives the measured round trip.
REDIRECT_ACK_TIMEOUT_S = 2.0

# Seconds from sending the action to the speaker's first audible word. The
# controller cannot hear the other speaker, so a reply's end is its length plus
# this. PROVISIONAL: a Sonos behind HA's tts proxy, measured in Phase 0 of
# the plan against the Echo playing the same reply; replace with the figure.
REDIRECT_START_OFFSET_S = 1.2

# How long to wait for HA to report the speaker's state; how long a speaker we
# paused or turned up may stay that way if the conversation never ends cleanly
# (the Echo drops off, the controller restarts mid-turn); and how long after a
# conversation the speaker's volume is put back, so the end of the last reply,
# which the turn's estimate can overshoot, is not played at the old level.
STATE_WAIT_S = 1.0
HOLD_MAX_S = 90.0
RESTORE_GRACE_S = 1.0

EVENT = "event"
EVENT_NAME = "esphome.echomuse_reply"

# HA's entity id grammar: domain.object_id, lowercase letters, digits and
# underscores; an object id may not start or end with an underscore, and the
# whole id is at most 255 characters.
_PLAYER = re.compile(r"^media_player\.[a-z0-9]+(?:_[a-z0-9]+)*$")
_MAX_ENTITY_ID = 255


def valid(value) -> bool:
    """Whether `value` is an acceptable `replyTarget`."""
    if not isinstance(value, str):
        return False
    if value in ("", EVENT):
        return True
    return len(value) <= _MAX_ENTITY_ID and _PLAYER.match(value) is not None


def target_for(device) -> Optional[str]:
    """The setting this turn acts on: a media_player id, "event", or None for
    the Echo itself. A stored value that does not validate is the Echo."""
    value = getattr(device, "reply_target", "")
    if not value or not valid(value):
        return None
    return value


def action_request(entity_id: str, url: str, call_id: int):
    """`media_player.play_media` for HA's TTS `url`.

    `data` values are strings on the wire, but `announce` must reach the
    service as a bool, so it goes through `data_template`. `call_id` 0 means
    "no response wanted", so a caller that wants the ack passes 1 or more.
    """
    from esphome.vendor import api_pb2  # lazy: em_config_types imports this module
    if call_id < 1:
        raise ValueError("call_id must be at least 1 to receive a response")
    return api_pb2.HomeassistantActionRequest(
        service="media_player.play_media",
        data=[
            api_pb2.HomeassistantServiceMap(key="entity_id", value=entity_id),
            api_pb2.HomeassistantServiceMap(key="media_content_id", value=url),
            api_pb2.HomeassistantServiceMap(key="media_content_type", value="music"),
        ],
        data_template=[
            api_pb2.HomeassistantServiceMap(key="announce", value="{{ true }}"),
        ],
        call_id=call_id,
    )


def media_request(service: str, entity_id: str, call_id: int = 0):
    """`media_player.media_pause` / `media_play` on `entity_id`. `call_id` 0 asks
    for no response; 1 or more asks for the ack (`CallTracker`)."""
    from esphome.vendor import api_pb2
    return api_pb2.HomeassistantActionRequest(
        service=f"media_player.{service}",
        data=[api_pb2.HomeassistantServiceMap(key="entity_id", value=entity_id)],
        call_id=call_id,
    )


def volume_request(entity_id: str, level: float, call_id: int = 0):
    """`media_player.volume_set` (0.0 to 1.0; HA coerces the string)."""
    from esphome.vendor import api_pb2
    return api_pb2.HomeassistantActionRequest(
        service="media_player.volume_set",
        data=[api_pb2.HomeassistantServiceMap(key="entity_id", value=entity_id),
              api_pb2.HomeassistantServiceMap(key="volume_level", value=f"{level:.3f}")],
        call_id=call_id,
    )


def state_request(entity_id: str, attribute: str = ""):
    """Ask HA once for an entity's state (or one attribute of it); it answers
    with HomeAssistantStateResponse."""
    from esphome.vendor import api_pb2
    return api_pb2.SubscribeHomeAssistantStateResponse(
        entity_id=entity_id, attribute=attribute, once=True)


def event_request(device_label: str, url: str, text: str,
                  target: str):
    """The `esphome.echomuse_reply` event, so an automation can route a reply
    itself (a Sonos group, a speaker chosen by the time of day). Fire and
    forget: an event has no response."""
    from esphome.vendor import api_pb2
    return api_pb2.HomeassistantActionRequest(
        service=EVENT_NAME,
        is_event=True,
        data=[
            api_pb2.HomeassistantServiceMap(key="device", value=device_label),
            api_pb2.HomeassistantServiceMap(key="url", value=url),
            api_pb2.HomeassistantServiceMap(key="text", value=text),
            api_pb2.HomeassistantServiceMap(key="target", value=target),
        ],
    )


def remaining_s(sent_at: float, duration_s: float, now: float) -> float:
    """Seconds until a reply sent at `sent_at` (monotonic) has finished playing
    elsewhere: start-up delay plus its length, less what has already passed."""
    return max(0.0, sent_at + REDIRECT_START_OFFSET_S + duration_s - now)


class CallTracker:
    """Issues `call_id`s and resolves the future of the one a response names."""

    def __init__(self) -> None:
        self._next = 1
        self._pending: dict[int, asyncio.Future] = {}
        self._abandoned: set[int] = set()  # timed out; an answer now is late

    def new_call(self) -> tuple[int, asyncio.Future]:
        call_id = self._next
        self._next += 1
        fut = asyncio.get_running_loop().create_future()
        self._pending[call_id] = fut
        return call_id, fut

    def resolve(self, call_id: int, success: bool, error: str = "") -> bool:
        """Settle a call. An id nobody is waiting for is ignored (False)."""
        fut = self._pending.pop(call_id, None)
        if fut is None or fut.done():
            return False
        fut.set_result((bool(success), error))
        return True

    def forget(self, call_id: int) -> None:
        """Stop waiting (timed out or cancelled); a later answer is `late`."""
        if self._pending.pop(call_id, None) is not None:
            self._abandoned.add(call_id)

    def late(self, call_id: int) -> bool:
        """True once for an id that was forgotten before its answer came."""
        if call_id in self._abandoned:
            self._abandoned.discard(call_id)
            return True
        return False

    def fail_all(self) -> None:
        """The link went away: nobody will answer."""
        for fut in self._pending.values():
            if not fut.done():
                fut.set_result((False, "connection lost"))
        self._pending.clear()


async def wait_for_ack(fut: asyncio.Future, timeout_s: float) -> bool:
    """True only when `success` arrives within `timeout_s`. A failure, no
    answer, or a cancelled wait is False."""
    try:
        success, _ = await asyncio.wait_for(asyncio.shield(fut), timeout_s)
    except asyncio.TimeoutError:
        return False
    return bool(success)
