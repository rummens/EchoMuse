"""HA's ring light: the colour maths, and that "ring off" returns to it."""
import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import em_leds  # noqa: E402
import em_ring_light  # noqa: E402

ESPHOME = Path(__file__).resolve().parent.parent / "em_esphome.py"


class _Dev:
    def __init__(self, anim, rgb=None):
        self.led_anim_capable, self.ambient_rgb = anim, rgb
        self.sent = []

    async def send_led_anim(self, a):
        self.sent.append(("anim", a))

    async def set_leds(self, leds):
        self.sent.append(("leds", leds))


def _rgb(on, r, g, b, br):
    light = em_ring_light.RingLight()
    light.on, light.rgb, light.brightness = on, (r, g, b), br
    return light.ambient_rgb()


def test_ambient_rgb():
    assert _rgb(True, 1, 0.5, 0, 1.0) == (255, 128, 0)
    assert _rgb(True, 1, 1, 1, 0.5) == (128, 128, 128)
    assert _rgb(False, 1, 1, 1, 1.0) is None
    assert _rgb(True, 1, 1, 1, 0.0) is None
    assert _rgb(True, 2, -1, 0, 1.0) == (255, 0, 0)   # clamped


def test_command_updates_state_and_paints():
    from esphome.vendor import api_pb2
    painted = []
    light = em_ring_light.RingLight()
    light.paint = painted.append
    light.command(api_pb2.LightCommandRequest(
        key=7, has_state=True, state=True, has_rgb=True, red=0, green=1, blue=0))
    light.command(api_pb2.LightCommandRequest(key=7, has_brightness=True, brightness=0.5))
    light.command(api_pb2.LightCommandRequest(key=7, has_state=True, state=False))
    assert painted == [(0, 255, 0), (0, 128, 0), None]
    assert light.state_msg(7).state is False


def test_leds_off_is_dark_without_a_light():
    d = _Dev(True)
    asyncio.run(em_leds.leds_off(d))
    assert d.sent == [("anim", {"pattern": "off"})]


def test_leds_off_paints_the_light_with_no_ttl():
    d = _Dev(True, (1, 2, 3))
    asyncio.run(em_leds.leds_off(d))
    assert d.sent == [("anim", {"pattern": "solid", "colors": [[1, 2, 3]], "ttlSec": 0})]


def test_leds_off_paints_the_light_on_legacy_firmware():
    d = _Dev(False, (1, 2, 3))
    asyncio.run(em_leds.leds_off(d))
    kind, leds = d.sent[0]
    assert kind == "leds" and len(leds) == em_leds.NUM_LEDS
    assert all((l["r"], l["g"], l["b"]) == (1, 2, 3) for l in leds)


def test_light_entity_key_is_appended_and_gated_on_leds():
    src = ESPHOME.read_text()
    assert re.search(r"^LIGHT_KEY\s*=\s*7\b", src, re.M)
    assert '_device_has("leds")' in src


def test_entity_is_an_rgb_light():
    from esphome.vendor import api_pb2
    e = em_ring_light.entity(7)
    assert e.key == 7 and list(e.supported_color_modes) == [api_pb2.COLOR_MODE_RGB]


def test_state_round_trips_and_a_bad_row_means_defaults():
    from esphome.vendor import api_pb2
    saved = []
    a = em_ring_light.RingLight()
    a.save = saved.append
    a.command(api_pb2.LightCommandRequest(
        key=7, has_state=True, state=True, has_rgb=True, red=1, green=0, blue=0,
        has_brightness=True, brightness=0.5))
    b = em_ring_light.RingLight()
    b.load(saved[-1])
    assert b.ambient_rgb() == a.ambient_rgb() == (128, 0, 0)
    c = em_ring_light.RingLight()
    c.load('{"on": true}')         # malformed
    assert c.ambient_rgb() is None
    c.load('not json')
    assert c.ambient_rgb() is None and c.loaded
    c.load(None)                    # never set
    assert c.ambient_rgb() is None


def test_db_config_row_round_trips(tmp_path):
    import em_db
    em_db.init(str(tmp_path / "t.db"))
    assert em_db.get_config("ring_light:A") is None
    saved = []
    a = em_ring_light.RingLight()
    a.save = lambda v: em_db.set_config("ring_light:A", v)
    a.on = True
    a.command(__import__("esphome.vendor.api_pb2", fromlist=["x"]).LightCommandRequest(key=7))
    b = em_ring_light.RingLight()
    b.load(em_db.get_config("ring_light:A"))
    assert b.on is True
