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


def _set_target(ctl, value, volume=0, care=False):
    ctl.execute("UPDATE system_config SET value = ? WHERE key = 'global_device_config'",
                json.dumps({"replyTarget": value, "replyVolume": volume,
                            "replySpeakerCare": care}))


def _knows(ha, state="idle"):
    """HA as it answers 'what state is this speaker in': the speaker exists."""
    ha.client.subscribe_home_assistant_states(
        lambda e, a: None, lambda e, a: ha.client.send_home_assistant_state(e, a, state))


def _ack(ha, call_id=1, success=True):
    ha.client._connection._frame_helper.write_packets(
        [(130, bytes([0x08, call_id, 0x10, 1 if success else 0]))], False)


def test_reply_plays_on_the_other_speaker_not_the_echo(scenario):
    async def body(ctl):
        _set_target(ctl, TARGET)
        async with room(ctl) as (echo, ha, tts):
            _knows(ha)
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
            _knows(ha)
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
            _knows(ha)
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
            _knows(ha)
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
            _knows(ha)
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


def _follow_up_room(ha, calls, state, volume="0.2"):
    """HA as it answers a follow-up reply: reports the speaker's state, and
    acknowledges the pause and the announce in the order the controller sends them."""
    n = [0]

    def on_call(c):
        calls.append(c)
        if c.service in ("media_player.media_pause", "media_player.play_media",
                         "media_player.volume_set"):
            n[0] += 1
            _ack(ha, call_id=n[0])

    ha.client.subscribe_service_calls(on_call)
    ha.client.subscribe_home_assistant_states(
        lambda e, a: None,
        lambda e, a: ha.client.send_home_assistant_state(
            e, a, volume if a == "volume_level" else state))


def _asks_back(url):
    async def pipeline(h):
        h.event("RUN_START"); h.event("STT_START")
        await wait_for(lambda: len(h.audio) > 0, 5, "mic audio to reach HA")
        h.event("STT_VAD_START"); await __import__("asyncio").sleep(0.6); h.event("STT_VAD_END")
        h.event("STT_END", {"text": "help me"}); h.event("INTENT_START")
        h.event("INTENT_END", {"conversation_id": "c1", "continue_conversation": "1"})
        h.event("TTS_START", {"text": "With what?"}); h.event("TTS_END", {"url": url})
        h.event("RUN_END")
    return pipeline


def _asks_back_once(url):
    """The first turn asks a question back; the follow-up turn gets silence."""
    turns = [0]

    async def pipeline(h):
        turns[0] += 1
        if turns[0] == 1:
            await _asks_back(url)(h)
    return pipeline


def test_music_is_paused_when_the_echo_listens_and_resumed_after(scenario):
    async def body(ctl):
        _set_target(ctl, TARGET, care=True)
        async with room(ctl) as (echo, ha, tts):
            calls = []
            _follow_up_room(ha, calls, "playing")
            _, url = _reply(tts)
            ha.pipeline = _asks_back_once(url)
            await echo.wake(SPEECH)
            await wait_for(lambda: [c.service for c in calls if not c.is_event][-1:] ==
                           ["media_player.media_play"], 40, "the speaker to be resumed")
            order = [c.service for c in calls if not c.is_event]
            assert order == ["media_player.media_pause", "media_player.play_media",
                             "media_player.media_play"], order
            assert dict(next(c for c in calls if c.service.endswith("media_pause")).data)["entity_id"] == TARGET
    scenario(body)


def test_a_speaker_that_is_not_playing_is_left_alone(scenario):
    async def body(ctl):
        _set_target(ctl, TARGET, care=True)
        async with room(ctl) as (echo, ha, tts):
            calls = []
            _follow_up_room(ha, calls, "idle")
            _, url = _reply(tts)
            ha.pipeline = _asks_back_once(url)
            await echo.wake(SPEECH)
            await wait_for(lambda: ctl.turns(echo.device_id), 20, "the turn row")
            await wait_for(lambda: any(c.service == "media_player.play_media" for c in calls), 10, "the reply")
            import asyncio; await asyncio.sleep(8)    # the follow-up window closes
            assert [c.service for c in calls if not c.is_event] == ["media_player.play_media"]
    scenario(body)


def test_the_speaker_volume_is_set_for_the_reply_and_put_back(scenario):
    async def body(ctl):
        _set_target(ctl, TARGET, volume=40, care=True)
        async with room(ctl) as (echo, ha, tts):
            calls = []
            _follow_up_room(ha, calls, "idle", volume="0.2")
            _, url = _reply(tts)
            ha.pipeline = lambda h: h.answer("what time is it", "It is noon.", url)
            await echo.wake(SPEECH)
            await wait_for(lambda: [c.service for c in calls if not c.is_event].count(
                "media_player.volume_set") == 2, 30, "the volume to be put back")
            sets = [c for c in calls if c.service == "media_player.volume_set"]
            assert [dict(c.data)["volume_level"] for c in sets] == ["0.400", "0.200"]
            order = [c.service for c in calls if not c.is_event]
            assert order.index("media_player.play_media") > order.index("media_player.volume_set")
    scenario(body)


def test_without_the_setting_music_and_volume_are_left_alone(scenario):
    async def body(ctl):
        _set_target(ctl, TARGET, volume=40)            # care off
        async with room(ctl) as (echo, ha, tts):
            calls = []
            _follow_up_room(ha, calls, "playing")
            _, url = _reply(tts)
            ha.pipeline = _asks_back_once(url)
            await echo.wake(SPEECH)
            await wait_for(lambda: any(c.service == "media_player.play_media" for c in calls), 20, "the reply")
            import asyncio; await asyncio.sleep(8)
            assert [c.service for c in calls if not c.is_event] == ["media_player.play_media"]
    scenario(body)


def test_a_finished_timer_rings_on_the_speaker_and_not_the_echo(scenario):
    import shutil, urllib.request
    from aioesphomeapi import VoiceAssistantTimerEventType as T
    assert shutil.which("ffmpeg")

    async def body(ctl):
        _set_target(ctl, TARGET, care=True)
        async with room(ctl) as (echo, ha, tts):
            calls = []
            _follow_up_room(ha, calls, "idle")
            ha.client.send_voice_assistant_timer_event(
                T.VOICE_ASSISTANT_TIMER_FINISHED, "t1", "pasta", 60, 0, False)
            await wait_for(lambda: any(c.service == "media_player.play_media" for c in calls),
                           10, "the chime sent to the speaker")
            chime = next(c for c in calls if c.service == "media_player.play_media")
            assert dict(chime.data)["entity_id"] == TARGET
            url = dict(chime.data)["media_content_id"]
            assert url.endswith("/sounds/default.wav")
            body_bytes = await __import__("asyncio").to_thread(lambda: urllib.request.urlopen(url, timeout=5).read())
            assert body_bytes[:4] == b"RIFF"
            assert not echo.voice, "the Echo must stay silent"
            # Silent, but its ring says a button is needed.
            await wait_for(lambda: any((m.get("anim") or {}).get("colors") == [[255, 170, 0]]
                                       for m in echo.sent("led_anim")), 10, "the amber ring")
    scenario(body)


def _question_without_a_final_mark(url):
    async def pipeline(h):
        h.event("RUN_START"); h.event("STT_START")
        await wait_for(lambda: len(h.audio) > 0, 5, "mic audio to reach HA")
        h.event("STT_VAD_START"); await __import__("asyncio").sleep(0.6); h.event("STT_VAD_END")
        h.event("STT_END", {"text": "play music"}); h.event("INTENT_START")
        h.event("INTENT_END", {"conversation_id": "c1", "continue_conversation": "0",
                               "speech": "What should I play? Name an artist or a song."})
        h.event("TTS_START", {"text": "What should I play? Name an artist or a song."})
        h.event("TTS_END", {"url": url}); h.event("RUN_END")
    return pipeline


def test_a_question_without_a_final_mark_is_listened_for_when_the_setting_is_on(scenario):
    async def body(ctl):
        ctl.execute("UPDATE system_config SET value = ? WHERE key = 'global_device_config'",
                    json.dumps({"listenAfterQuestion": True}))
        async with room(ctl) as (echo, ha, tts):
            _, url = _reply(tts)
            ha.pipeline = _question_without_a_final_mark(url)
            await echo.wake(SPEECH)
            await wait_for(lambda: "Continuing conversation" in ctl.log(), 20, "the follow-up")
            assert "listening for the answer (HA did not ask for it)" in ctl.log()
    scenario(body)


def test_without_the_setting_the_echo_follows_home_assistant(scenario):
    async def body(ctl):
        async with room(ctl) as (echo, ha, tts):
            _, url = _reply(tts)
            ha.pipeline = _question_without_a_final_mark(url)
            await echo.wake(SPEECH)
            await wait_for(lambda: echo.voice_eos >= 1, 20, "the reply")
            import asyncio; await asyncio.sleep(3)
            assert "Continuing conversation" not in ctl.log()
    scenario(body)


def test_an_announcement_from_home_assistant_plays_on_the_speaker(scenario):
    async def body(ctl):
        _set_target(ctl, TARGET)
        async with room(ctl) as (echo, ha, tts):
            calls = []
            _follow_up_room(ha, calls, "idle")
            _, url = _reply(tts)
            done = await ha.client.send_voice_assistant_announcement_await_response(
                url, 30, text="Dinner is ready")
            assert done.success
            action = next(c for c in calls if c.service == "media_player.play_media")
            assert action.data["entity_id"] == TARGET and action.data["media_content_id"] == url
            assert "Announcement played on" in ctl.log()
    scenario(body)


def test_an_announcement_nobody_confirms_plays_on_the_echo(scenario):
    async def body(ctl):
        _set_target(ctl, TARGET)
        async with room(ctl) as (echo, ha, tts):
            _, url = _reply(tts)
            await ha.client.send_voice_assistant_announcement_await_response(
                url, 30, text="Dinner is ready")        # HA never answers the action
            assert "Announcement not redirected" in ctl.log()
    scenario(body)


def test_a_speaker_home_assistant_does_not_know_plays_the_reply_on_the_echo(scenario):
    async def body(ctl):
        _set_target(ctl, "media_player.not_a_speaker")
        async with room(ctl) as (echo, ha, tts):
            calls = []
            ha.client.subscribe_service_calls(calls.append)    # confirms nothing, answers no state
            _, url = _reply(tts)
            ha.pipeline = lambda h: h.answer("what time is it", "It is noon.", url)
            await echo.wake(SPEECH)
            await wait_for(lambda: echo.voice_eos >= 1, 20, "the reply on the Echo")
            assert not any(c.service == "media_player.play_media" for c in calls)
            assert "is not available in Home Assistant" in ctl.log()
    scenario(body)
