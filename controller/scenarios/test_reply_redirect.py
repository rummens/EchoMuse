"""
A reply sent to another Home Assistant speaker (replyTarget), as a person meets
it: it plays there and not on the Echo; with no confirmation from HA it plays on
the Echo after all; with the setting empty nothing changes.

aioesphomeapi 36 cannot send HomeassistantActionResponse (message 130), so the
scripted HA writes its two fields by hand, as the real one does.
"""
import json

import harness
from harness import wait_for
from test_voice_turn import room, _reply, SPEECH

TARGET = "media_player.lounge_sonos"


def _set_target(ctl, value):
    ctl.execute("UPDATE system_config SET value = ? WHERE key = 'global_device_config'",
                json.dumps({"replyTarget": value}))


def _ack(ha, call_id=1, success=True):
    ha.client._connection._frame_helper.write_packets(
        [(130, bytes([0x08, call_id, 0x10, 1 if success else 0]))], False)


def test_reply_plays_on_the_other_speaker_not_the_echo(scenario):
    async def body(ctl):
        _set_target(ctl, TARGET)
        async with room(ctl) as (echo, ha, tts):
            calls = []
            ha.client.subscribe_service_calls(calls.append)
            _, url = _reply(tts)
            ha.pipeline = lambda h: h.answer("what time is it", "It is noon.", url)
            await echo.wake(SPEECH)
            await wait_for(lambda: any(not c.is_event for c in calls), 15, "the action")
            action = next(c for c in calls if not c.is_event)
            assert action.service == "media_player.play_media"
            assert action.data["entity_id"] == TARGET
            assert action.data["media_content_id"] == url
            assert action.data_template["announce"] == "{{ true }}"
            _ack(ha, call_id=action.call_id if hasattr(action, "call_id") else 1)
            turn = (await wait_for(lambda: ctl.turns(echo.device_id), 15, "the turn row"))[0]
            await wait_for(lambda: ctl.turns(echo.device_id)[0]["outcome"] == "redirected",
                           15, "outcome redirected")
            events = [c for c in calls if c.is_event]
            assert events and events[0].service == "esphome.echomuse_reply"
            assert dict(events[0].data)["url"] == url
            assert echo.voice_eos == 0, "the Echo must stay silent"
    scenario(body)


def test_unconfirmed_action_falls_back_to_the_echo(scenario):
    async def body(ctl):
        _set_target(ctl, TARGET)
        async with room(ctl) as (echo, ha, tts):
            _, url = _reply(tts)
            ha.pipeline = lambda h: h.answer("what time is it", "It is noon.", url)
            await echo.wake(SPEECH)        # HA never answers the action
            await wait_for(lambda: echo.voice_eos >= 1, 20, "the reply on the Echo")
            await wait_for(lambda: ctl.turns(echo.device_id), 10, "the turn row")
            assert ctl.turns(echo.device_id)[0]["outcome"] == "ok"
            assert "Allow the device to perform Home Assistant actions" in ctl.log()
    scenario(body)


def test_empty_target_leaves_the_echo_path_alone(scenario):
    async def body(ctl):
        async with room(ctl) as (echo, ha, tts):
            calls = []
            ha.client.subscribe_service_calls(calls.append)
            _, url = _reply(tts)
            ha.pipeline = lambda h: h.answer("what time is it", "It is noon.", url)
            await echo.wake(SPEECH)
            await wait_for(lambda: echo.voice_eos >= 1, 20, "the reply on the Echo")
            assert not calls
    scenario(body)


def test_the_turn_lasts_as_long_as_the_reply_plays_elsewhere(scenario):
    """The turn's end opens the mic for a follow-up and releases the music duck,
    so it must wait for the other speaker: the reply's length plus start-up."""
    import time

    async def body(ctl):
        _set_target(ctl, TARGET)
        async with room(ctl) as (echo, ha, tts):
            calls = []
            ha.client.subscribe_service_calls(calls.append)
            _, url = _reply(tts, seconds=2.0)
            ha.pipeline = lambda h: h.answer("what time is it", "It is noon.", url)
            await echo.wake(SPEECH)
            await wait_for(lambda: any(not c.is_event for c in calls), 15, "the action")
            sent = time.monotonic()
            _ack(ha)
            await wait_for(lambda: ctl.turns(echo.device_id) and
                           ctl.turns(echo.device_id)[0]["outcome"] == "redirected", 15, "the turn to end")
            took = time.monotonic() - sent
            assert took >= 2.0, f"turn ended {took:.2f}s after the action, before a 2.0s reply could finish"
            assert echo.voice_eos == 0
    scenario(body)


def test_a_failed_action_falls_back_to_the_echo(scenario):
    async def body(ctl):
        _set_target(ctl, TARGET)
        async with room(ctl) as (echo, ha, tts):
            calls = []
            ha.client.subscribe_service_calls(calls.append)
            _, url = _reply(tts)
            ha.pipeline = lambda h: h.answer("what time is it", "It is noon.", url)
            await echo.wake(SPEECH)
            await wait_for(lambda: any(not c.is_event for c in calls), 15, "the action")
            _ack(ha, success=False)
            await wait_for(lambda: echo.voice_eos >= 1, 20, "the reply on the Echo")
    scenario(body)


def test_an_answer_after_the_fallback_is_reported_as_played_twice(scenario):
    import asyncio

    async def body(ctl):
        _set_target(ctl, TARGET)
        async with room(ctl) as (echo, ha, tts):
            calls = []
            ha.client.subscribe_service_calls(calls.append)
            _, url = _reply(tts)
            ha.pipeline = lambda h: h.answer("what time is it", "It is noon.", url)
            await echo.wake(SPEECH)
            await wait_for(lambda: any(not c.is_event for c in calls), 15, "the action")
            await asyncio.sleep(2.6)       # past the 2 s wait: the Echo takes over
            _ack(ha)
            await wait_for(lambda: "on both the Echo and the speaker" in ctl.log(), 10, "the warning")
    scenario(body)


def test_event_mode_sends_no_audio_action_and_the_echo_stays_silent(scenario):
    async def body(ctl):
        _set_target(ctl, "event")
        async with room(ctl) as (echo, ha, tts):
            calls = []
            ha.client.subscribe_service_calls(calls.append)
            _, url = _reply(tts)
            ha.pipeline = lambda h: h.answer("what time is it", "It is noon.", url)
            await echo.wake(SPEECH)
            await wait_for(lambda: ctl.turns(echo.device_id) and
                           ctl.turns(echo.device_id)[0]["outcome"] == "redirected", 20, "the turn to end")
            assert [c.service for c in calls] == ["esphome.echomuse_reply"]
            assert dict(calls[0].data)["target"] == "event"
            assert echo.voice_eos == 0
    scenario(body)
