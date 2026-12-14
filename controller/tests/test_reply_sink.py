"""em_reply_sink: the action HA is asked to run, the setting, and the ack wait.

Written from api.proto's edges: field numbers, message ids, call_id 0 meaning
"no response wanted", and `announce` having to reach the service as a bool.
"""
import asyncio
from types import SimpleNamespace

import pytest

import em_reply_sink as rs
from esphome import message_registry
from esphome.vendor import api_pb2


def _roundtrip(msg):
    msg_type, payload = message_registry.encode(msg)
    return msg_type, message_registry.decode(msg_type, payload)


def test_action_request_encodes_per_api_proto():
    msg_type, got = _roundtrip(rs.action_request("media_player.lounge_sonos", "http://ha/tts/x.wav", 7))
    assert msg_type == 35                                   # HomeassistantActionRequest
    assert got.service == "media_player.play_media"
    assert {m.key: m.value for m in got.data} == {
        "entity_id": "media_player.lounge_sonos",
        "media_content_id": "http://ha/tts/x.wav",
        "media_content_type": "music",
    }
    # data values are strings on the wire; announce must be a template to be a bool
    assert [(m.key, m.value) for m in got.data_template] == [("announce", "{{ true }}")]
    assert got.call_id == 7 and not got.is_event
    fields = api_pb2.HomeassistantActionRequest.DESCRIPTOR.fields_by_name
    assert (fields["service"].number, fields["data"].number,
            fields["data_template"].number, fields["is_event"].number,
            fields["call_id"].number) == (1, 2, 3, 5, 6)


@pytest.mark.parametrize("call_id", [0, -1])
def test_action_request_needs_a_call_id_that_asks_for_a_response(call_id):
    with pytest.raises(ValueError):
        rs.action_request("media_player.x", "u", call_id)


def test_event_request_carries_url_text_and_device():
    _, got = _roundtrip(rs.event_request("Lounge", "http://ha/t.wav", "It is noon.", "media_player.x"))
    assert got.is_event and got.service == "esphome.echomuse_reply"
    assert {m.key: m.value for m in got.data} == {
        "device": "Lounge", "url": "http://ha/t.wav",
        "text": "It is noon.", "target": "media_player.x"}
    assert got.call_id == 0                                 # an event has no response


def test_response_message_id_is_130():
    msg_type, got = _roundtrip(api_pb2.HomeassistantActionResponse(call_id=3, success=True))
    assert msg_type == 130 and got.call_id == 3 and got.success


@pytest.mark.parametrize("value,ok", [
    ("", True), ("event", True),
    ("media_player.lounge_sonos", True), ("media_player.a1", True),
    ("media_player.", False), ("media_player._x", False), ("media_player.x_", False),
    ("media_player.x__y", False), ("media_player.Lounge", False),
    ("light.lounge", False), ("media_player.x y", False), ("Event", False),
    ("media_player." + "a" * 300, False), (None, False), (5, False),
])
def test_valid(value, ok):
    assert rs.valid(value) is ok


def test_target_for_reads_the_device_and_distrusts_a_bad_stored_value():
    dev = lambda v: SimpleNamespace(reply_target=v)
    assert rs.target_for(dev("")) is None
    assert rs.target_for(dev("event")) == "event"
    assert rs.target_for(dev("media_player.lounge_sonos")) == "media_player.lounge_sonos"
    assert rs.target_for(dev("light.lounge")) is None      # never silences the Echo
    assert rs.target_for(SimpleNamespace()) is None


def test_tracker_resolves_the_right_future_and_ignores_unknown_ids():
    async def go():
        t = rs.CallTracker()
        id1, f1 = t.new_call()
        id2, f2 = t.new_call()
        assert (id1, id2) == (1, 2)                        # 0 means "no response"
        assert t.resolve(99, True) is False
        assert t.resolve(id2, False, "boom") is True
        assert f2.result() == (False, "boom") and not f1.done()
        assert t.resolve(id2, True) is False               # already settled
        t.fail_all()
        assert f1.result() == (False, "connection lost")
    asyncio.run(go())


def test_wait_for_ack_is_true_only_for_success_in_time():
    async def go():
        t = rs.CallTracker()
        i, f = t.new_call(); t.resolve(i, True)
        assert await rs.wait_for_ack(f, 0.5) is True
        i, f = t.new_call(); t.resolve(i, False, "no")
        assert await rs.wait_for_ack(f, 0.5) is False
        _, f = t.new_call()
        assert await rs.wait_for_ack(f, 0.05) is False     # no answer at all
    asyncio.run(go())


def test_an_answer_that_comes_after_the_wait_is_late_exactly_once():
    async def go():
        t = rs.CallTracker()
        i, _ = t.new_call()
        t.forget(i)
        assert t.resolve(i, True) is False
        assert t.late(i) is True and t.late(i) is False
        assert t.late(99) is False                       # never issued
    asyncio.run(go())
