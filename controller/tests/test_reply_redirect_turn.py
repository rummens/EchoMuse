"""A reply playing on another speaker must not be mistaken for a barge-in.

The Echo's AEC removes only its own speaker, so the other speaker's reply
reaches its mics whole (#250). While `reply_redirected` is set, a wake heard
by the on-device listener is declined, not taken as a barge or a new turn.
"""
import asyncio

import pytest
from types import SimpleNamespace

import em_private_listen as pl
import em_reply_sink


def _device(**kw):
    closed = []

    async def listen_close(session, reason):
        closed.append(reason)

    d = SimpleNamespace(
        device_id="d", barge_in_enabled=True, speaking=True, speaker_busy=0,
        thinking=False, barge_detected=False, reply_redirected=True,
        barge_threshold=0.25, listen_close=listen_close, closed=closed)
    d.__dict__.update(kw)
    return d


def test_a_wake_during_a_redirected_reply_is_declined_as_a_barge():
    d = _device()
    asyncio.run(pl._private_barge(d, {"session": 1, "score": 0.99, "threshold": 0.25}))
    assert d.closed == ["busy"] and not d.barge_detected


def test_barge_in_on_the_echo_still_reaches_the_decision():
    # Same device, reply on its own speaker: not declined at the top.
    d = _device(reply_redirected=False)
    d.barge_decided = SimpleNamespace(clear=lambda: None, set=lambda: None)
    try:
        asyncio.run(pl._private_barge(d, {"session": 1, "score": 0.99, "threshold": 0.25}))
    except Exception:
        pass            # later steps need a real device; only the gate matters
    assert "busy" not in d.closed


def test_the_watcher_is_skipped_when_a_target_is_set():
    import _sources
    body = _sources.code_only(_sources.def_source("run_voice_locked"))
    assert "not em_reply_sink.target_for(device)" in body


def test_remaining_time_is_start_up_plus_length_less_what_passed():
    off = em_reply_sink.REDIRECT_START_OFFSET_S
    assert em_reply_sink.remaining_s(10.0, 2.0, 10.0) == pytest.approx(off + 2.0)
    assert em_reply_sink.remaining_s(10.0, 2.0, 10.0 + off + 1.0) == pytest.approx(1.0)
    assert em_reply_sink.remaining_s(10.0, 2.0, 99.0) == 0.0
