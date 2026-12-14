"""
HA's light entity for the LED ring: the colour the ring shows while idle.

State lives here (one per ESPHome server, so it outlives a device reconnect).
The controller paints it through `paint`; em_leds.leds_off returns to it after
every turn, timer or announcement. Stored per device as JSON under system_config `ring_light:<id>`.
"""

import json

from esphome.vendor import api_pb2


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, v))


class RingLight:
    def __init__(self):
        self.on = False
        self.rgb = (1.0, 1.0, 1.0)
        self.brightness = 1.0
        self.paint = None   # injected by device_connected: callable(rgb | None)
        self.save = None    # injected: callable(json str), called after each HA change
        self.loaded = False

    def as_dict(self) -> dict:
        return {"on": self.on, "rgb": list(self.rgb), "brightness": self.brightness}

    def load(self, raw: str | None) -> None:
        """Restore the stored JSON; a missing or malformed row leaves the defaults."""
        self.loaded = True
        try:
            if raw:
                d = json.loads(raw)
                self.on, self.rgb = bool(d["on"]), tuple(float(c) for c in d["rgb"][:3])
                self.brightness = float(d["brightness"])
        except (KeyError, TypeError, ValueError):   # incl. JSONDecodeError
            self.on, self.rgb, self.brightness = False, (1.0, 1.0, 1.0), 1.0

    def ambient_rgb(self) -> tuple[int, int, int] | None:
        """The ring's 0-255 colour, None when dark."""
        rgb = tuple(round(255 * _clamp(c) * _clamp(self.brightness)) for c in self.rgb)
        return rgb if self.on and any(rgb) else None

    def apply(self) -> None:
        if self.paint is not None:
            self.paint(self.ambient_rgb())

    def command(self, msg) -> None:
        """Apply a LightCommandRequest from HA and paint the ring."""
        if msg.has_state:
            self.on = msg.state
        if msg.has_brightness:
            self.brightness = msg.brightness
        if msg.has_rgb:
            self.rgb = (msg.red, msg.green, msg.blue)
        if self.save is not None:
            self.save(json.dumps(self.as_dict()))
        self.apply()

    def state_msg(self, key: int) -> api_pb2.LightStateResponse:
        r, g, b = self.rgb
        return api_pb2.LightStateResponse(
            key=key, state=self.on, brightness=self.brightness,
            color_mode=api_pb2.COLOR_MODE_RGB, color_brightness=1.0,
            red=r, green=g, blue=b)


def entity(key: int) -> api_pb2.ListEntitiesLightResponse:
    return api_pb2.ListEntitiesLightResponse(
        object_id="ring_light", key=key, name="Ring Light",
        supported_color_modes=[api_pb2.COLOR_MODE_RGB],
        icon="mdi:led-strip-variant")
