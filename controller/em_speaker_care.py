"""
What a redirected reply does to the speaker it plays on (replyTarget).

Optional courtesies (the `replySpeakerCare` setting), all undone when the
conversation ends:
  * the wake word was heard and music is playing: pause it, so the Echo's speech
    recognition hears the person and not the music, and keep it paused through
    any follow-up (HA's announce leaves a paused speaker paused, so the pause
    comes before the reply);
  * `replyVolume` is set: play replies, and the timer chime, at that volume.

Nothing is touched that HA does not report (state is asked once, with a
timeout), and a speaker that is not playing is never started. Pure of em_esphome:
it is handed `send` (the satellite's `_send_one`) and a CallTracker.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Callable

import em_reply_sink as rs
import em_tasks

log = logging.getLogger("echomuse.esphome")


class SpeakerCare:
    def __init__(self, send: Callable, calls: rs.CallTracker, name: Callable[[], str]) -> None:
        self._send, self._calls, self._name = send, calls, name
        self.target = ""                    # the speaker we changed
        self.paused = False
        self.old_volume: float | None = None
        self.level: float | None = None     # the volume we last set
        self._waiters: dict[tuple[str, str], asyncio.Future] = {}
        self._watchdog: asyncio.TimerHandle | None = None
        self._restore_task: asyncio.Task | None = None
        self._pause_task: asyncio.Task | None = None

    # -- HA's answers --
    def on_state(self, entity_id: str, attribute: str, state: str) -> None:
        fut = self._waiters.pop((entity_id, attribute or ""), None)
        if fut is not None and not fut.done():
            fut.set_result(state)

    async def ask_state(self, entity_id: str, attribute: str = "") -> str:
        """HA's state (or attribute) for `entity_id`; "" when it does not say."""
        fut = asyncio.get_running_loop().create_future()
        key = (entity_id, attribute)
        self._waiters[key] = fut
        self._send(rs.state_request(entity_id, attribute))
        try:
            return str(await asyncio.wait_for(fut, rs.STATE_WAIT_S) or "")
        except asyncio.TimeoutError:
            log.info(f"[{self._name()}] HA gave no {attribute or 'state'} for {entity_id}")
            return ""
        finally:
            self._waiters.pop(key, None)

    async def _call(self, request_for) -> bool:
        call_id, ack = self._calls.new_call()
        self._send(request_for(call_id))
        if await rs.wait_for_ack(ack, rs.REDIRECT_ACK_TIMEOUT_S):
            return True
        self._calls.forget(call_id)
        log.info(f"[{self._name()}] HA did not confirm a speaker request")
        return False

    # -- before a reply --
    def begin_listening(self, target: str) -> None:
        """The Echo heard its wake word (or a follow-up opens): pause the music
        now, without holding the turn up."""
        self._cancel_restore()
        if not self.paused and not (self._pause_task and not self._pause_task.done()):
            self._pause_task = em_tasks.spawn(self._pause(target))

    async def prepare(self, target: str, *, volume_pct: int) -> None:
        """Before a reply or chime: let a pause in flight finish, set the volume."""
        self._cancel_restore()
        if self._pause_task:
            await asyncio.shield(self._pause_task)
        if volume_pct > 0:
            await self._set_volume(target, min(100, volume_pct) / 100.0)

    async def _pause(self, target: str) -> None:
        if await self.ask_state(target) != "playing":
            return
        if await self._call(lambda i: rs.media_request("media_pause", target, i)):
            self.target, self.paused = target, True
            log.info(f"[{self._name()}] Paused {target} while the Echo listens")
            self._arm_watchdog()

    async def _set_volume(self, target: str, level: float) -> None:
        if self.old_volume is None:
            try:
                old = float(await self.ask_state(target, "volume_level"))
            except ValueError:
                return                       # HA did not say: leave it alone
            if abs(old - level) < 0.005:
                return
            self.target, self.old_volume = target, old
            self._arm_watchdog()
        if self.level == level:
            return                           # already there (a ring sends many chimes)
        if await self._call(lambda i: rs.volume_request(target, level, i)):
            self.level = level
        else:
            log.warning(f"[{self._name()}] Could not set {target} volume for the reply")

    async def announce(self, target: str, url: str) -> bool:
        """Play `url` on `target` as an announcement; True once HA confirms."""
        return await self._call(lambda i: rs.action_request(target, url, i))

    # -- after the conversation --
    def end_conversation(self) -> None:
        """Put the speaker back (volume first, then the music). Called at the end
        of every turn that does not ask for a follow-up."""
        pending = self._pause_task and not self._pause_task.done()
        if (self.paused or pending or self.old_volume is not None) and not self._restore_task:
            self._restore_task = em_tasks.spawn(self.restore(rs.RESTORE_GRACE_S))

    async def restore(self, grace_s: float = 0.0) -> None:
        try:
            if self._pause_task:
                await asyncio.shield(self._pause_task)   # it may still be landing
            if self.old_volume is not None and grace_s:
                await asyncio.sleep(grace_s)
            target, old, paused = self.target, self.old_volume, self.paused
            self.paused, self.old_volume, self.level = False, None, None
            self._clear_watchdog()
            if old is not None:
                self._send(rs.volume_request(target, old))
            if paused:
                self._send(rs.media_request("media_play", target))
            if old is not None or paused:
                log.info(f"[{self._name()}] Restored {target}")
        finally:
            self._restore_task = None

    def _cancel_restore(self) -> None:
        if self._restore_task and not self._restore_task.done():
            self._restore_task.cancel()
        self._restore_task = None

    def _arm_watchdog(self) -> None:
        if self._watchdog is None:
            self._watchdog = asyncio.get_running_loop().call_later(
                rs.HOLD_MAX_S, lambda: em_tasks.spawn(self.restore()))

    def _clear_watchdog(self) -> None:
        if self._watchdog is not None:
            self._watchdog.cancel()
            self._watchdog = None
