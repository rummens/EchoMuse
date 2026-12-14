"""What a redirected reply does to its speaker (em_speaker_care), against a
scripted Home Assistant: it is asked, never assumed."""
import asyncio

import em_reply_sink as rs
import em_speaker_care as sc


def _run(coro):
    return asyncio.run(coro)


class Ha:
    """Answers state requests from `state`, acknowledges calls that want it."""
    def __init__(self, state="playing", volume="0.2", ack=True):
        self.sent, self.state, self.volume, self.ack = [], state, volume, ack
        self.calls = rs.CallTracker()
        self.care = sc.SpeakerCare(self.send, self.calls, lambda: "t")

    def send(self, m):
        self.sent.append(m)
        name = type(m).__name__
        if name == "SubscribeHomeAssistantStateResponse":
            v = self.volume if m.attribute == "volume_level" else self.state
            asyncio.get_running_loop().call_soon(self.care.on_state, m.entity_id, m.attribute, v)
        elif m.call_id and self.ack:
            asyncio.get_running_loop().call_soon(self.calls.resolve, m.call_id, True)

    def services(self):
        return [m.service for m in self.sent if hasattr(m, "service")]


def test_a_playing_speaker_is_paused_when_the_echo_listens_and_resumed():
    async def go():
        ha = Ha("playing")
        ha.care.begin_listening("media_player.k")
        await ha.care.prepare("media_player.k", volume_pct=0)
        assert ha.services() == ["media_player.media_pause"] and ha.care.paused
        await ha.care.restore()
        assert ha.services() == ["media_player.media_pause", "media_player.media_play"]
        assert not ha.care.paused
    _run(go())


def test_a_speaker_that_is_not_playing_is_never_started():
    async def go():
        for state in ("idle", "paused", ""):
            ha = Ha(state)
            ha.care.begin_listening("media_player.k")
            await ha.care.prepare("media_player.k", volume_pct=0)
            await ha.care.restore()
            assert ha.services() == []
    _run(go())


def test_no_listening_and_no_volume_touches_nothing():
    async def go():
        ha = Ha("playing")
        await ha.care.prepare("media_player.k", volume_pct=0)
        assert ha.sent == []
    _run(go())


def test_the_volume_is_set_and_put_back_before_the_music():
    async def go():
        ha = Ha("playing", volume="0.2")
        ha.care.begin_listening("media_player.k")
        await ha.care.prepare("media_player.k", volume_pct=40)
        await ha.care.restore()
        vols = [(m.service, [x.value for x in m.data if x.key == "volume_level"])
                for m in ha.sent if getattr(m, "service", "").endswith("volume_set")]
        assert vols == [("media_player.volume_set", ["0.400"]),
                        ("media_player.volume_set", ["0.200"])]
        assert ha.services()[-2:] == ["media_player.volume_set", "media_player.media_play"]
    _run(go())


def test_a_volume_the_speaker_already_has_or_cannot_report_is_left_alone():
    async def go():
        for vol in ("0.4", "", "unknown"):
            ha = Ha("idle", volume=vol)
            await ha.care.prepare("media_player.k", volume_pct=40)
            assert "media_player.volume_set" not in ha.services(), vol
    _run(go())


def test_a_second_turn_keeps_the_first_volume_to_restore():
    async def go():
        ha = Ha("idle", volume="0.2")
        ha.care.begin_listening("media_player.k")
        await ha.care.prepare("media_player.k", volume_pct=40)
        ha.volume = "0.4"                                   # now reads our own change
        await ha.care.prepare("media_player.k", volume_pct=40)
        await ha.care.restore()
        last = [m for m in ha.sent if getattr(m, "service", "").endswith("volume_set")][-1]
        assert [x.value for x in last.data if x.key == "volume_level"] == ["0.200"]
    _run(go())


def test_a_pause_that_is_not_acknowledged_is_not_remembered():
    async def go():
        rs.REDIRECT_ACK_TIMEOUT_S, old = 0.05, rs.REDIRECT_ACK_TIMEOUT_S
        try:
            ha = Ha("playing", ack=False)
            ha.care.begin_listening("media_player.k")
            await ha.care.prepare("media_player.k", volume_pct=0)
            assert not ha.care.paused
        finally:
            rs.REDIRECT_ACK_TIMEOUT_S = old
    _run(go())


def test_no_answer_from_ha_means_no_change():
    async def go():
        rs.STATE_WAIT_S, old = 0.05, rs.STATE_WAIT_S
        try:
            ha = Ha("playing")
            ha.care.on_state = lambda *a: None             # HA says nothing
            ha.care.begin_listening("media_player.k")
            await ha.care.prepare("media_player.k", volume_pct=40)
            assert ha.services() == []
        finally:
            rs.STATE_WAIT_S = old
    _run(go())


def test_the_end_of_a_conversation_restores_after_the_grace_and_a_new_one_cancels_it():
    async def go():
        rs.RESTORE_GRACE_S, old = 0.05, rs.RESTORE_GRACE_S
        try:
            ha = Ha("playing", volume="0.2")
            ha.care.begin_listening("media_player.k")
            await ha.care.prepare("media_player.k", volume_pct=40)
            ha.care.end_conversation()
            await ha.care.prepare("media_player.k", volume_pct=40)  # cancels it
            await asyncio.sleep(0.15)
            assert "media_player.media_play" not in ha.services()
            ha.care.end_conversation()
            await asyncio.sleep(0.2)
            assert ha.services()[-2:] == ["media_player.volume_set", "media_player.media_play"]
            assert not ha.care.paused and ha.care.old_volume is None
        finally:
            rs.RESTORE_GRACE_S = old
    _run(go())


def test_a_conversation_is_remembered_and_forgotten():
    import asyncio, em_reply_sink as rs, em_speaker_care as sc
    saved = []

    async def go():
        sent = []
        calls = rs.CallTracker()
        care = sc.SpeakerCare(sent.append, calls, lambda: "t", store=saved.append)
        care.target, care.paused, care.old_volume = "media_player.k", True, 0.2
        care._remember()
        await care.restore()
    asyncio.run(go())
    assert saved == [{"target": "media_player.k", "paused": True, "volume": 0.2}, None]


def test_a_speaker_a_dead_controller_left_changed_is_put_back():
    import asyncio, em_reply_sink as rs, em_speaker_care as sc
    sent, saved = [], []

    left = [{"target": "media_player.k", "paused": True, "volume": 0.2}]

    async def load():
        return left.pop() if left else None      # the store was cleared after the first

    async def go():
        care = sc.SpeakerCare(sent.append, rs.CallTracker(), lambda: "t", store=saved.append, load=load)
        await care.recover()
        await care.recover()                      # nothing left to put back the second time
    asyncio.run(go())
    assert [m.service for m in sent] == ["media_player.volume_set", "media_player.media_play"]
    assert saved == [None]


def test_recover_leaves_a_conversation_in_progress_alone():
    import asyncio, em_reply_sink as rs, em_speaker_care as sc
    sent = []

    async def load():
        return {"target": "media_player.k", "paused": True, "volume": None}

    async def go():
        care = sc.SpeakerCare(sent.append, rs.CallTracker(), lambda: "t", store=lambda r: None, load=load)
        care.paused = True
        await care.recover()
    asyncio.run(go())
    assert sent == []


def test_a_speaker_home_assistant_does_not_know_is_not_reachable():
    import asyncio, em_reply_sink as rs, em_speaker_care as sc

    async def go(answer):
        care = sc.SpeakerCare(lambda m: None, rs.CallTracker(), lambda: "t")
        care.ask_state = lambda target, attribute="": asyncio.sleep(0, result=answer)
        return await care.reachable("media_player.k")
    assert asyncio.run(go("idle")) and asyncio.run(go("playing")) and asyncio.run(go("paused"))
    assert not asyncio.run(go("")) and not asyncio.run(go("unavailable")) and not asyncio.run(go("unknown"))


def test_music_that_starts_again_during_a_ring_is_paused_again():
    import asyncio, em_reply_sink as rs, em_speaker_care as sc
    sent = []

    async def go(state):
        calls = rs.CallTracker()

        def send(m):
            sent.append(m.service)
            if m.service == "media_player.media_pause":
                calls.resolve(m.call_id, True, "")
        care = sc.SpeakerCare(send, calls, lambda: "t")
        care.paused = True
        care.ask_state = lambda target, attribute="": asyncio.sleep(0, result=state)
        await care.keep_paused("media_player.k")
    asyncio.run(go("paused"))
    assert sent == []
    asyncio.run(go("playing"))
    assert sent == ["media_player.media_pause"]
