"""Which timer sound rings and how it reaches the Echo and a speaker (em_sounds)."""
import asyncio

import em_sounds as S
from em_config_types import problems


class D:
    def __init__(self, sound="default", url=""):
        self.timer_sound, self.timer_sound_url = sound, url


def test_choices_and_urls_are_validated():
    assert S.valid_choice("bell") and S.valid_choice("custom") and not S.valid_choice("gong")
    for ok in ("", "http://ha:8123/local/a.mp3", "https://x/y.wav", "media-source://media_source/local/a.mp3"):
        assert S.valid_url(ok), ok
    for bad in ("ftp://x/a.mp3", "/etc/passwd", "http://x/a b.mp3", "http://x/\n", "x" * 3000,
                "javascript:alert(1)"):
        assert not S.valid_url(bad), bad


def test_the_source_is_the_chosen_sound_and_falls_back_to_the_default():
    assert S.source_for(D("bell")) == "bell"
    assert S.source_for(D("custom", "http://x/a.mp3")) == "http://x/a.mp3"
    assert S.source_for(D("custom", "")) == "default"           # nothing to play
    assert S.source_for(D("custom", "ftp://x")) == "default"
    assert S.source_for(D("gong")) == "default"


def test_a_speaker_gets_the_served_wav_or_the_custom_address_as_given():
    link = {"ip": "10.0.0.5", "port": 8767}
    assert S.speaker_url("bell", link) == "http://10.0.0.5:8767/sounds/bell.wav"
    assert S.speaker_url("bell", {"ip": "", "port": 8767}) == ""
    assert S.speaker_url("media-source://media_source/local/a.mp3", link) == \
        "media-source://media_source/local/a.mp3"


def test_every_bundled_sound_decodes_to_audio_the_echo_can_play():
    async def go():
        for sound_id in S.BUILTIN:
            pcm = await S.pcm(sound_id)
            assert len(pcm) > 48000 * 2 * 0.5, sound_id       # at least half a second
    asyncio.run(go())


def test_a_custom_sound_that_cannot_be_read_rings_the_default_instead():
    async def go():
        assert await S.pcm("media-source://media_source/local/a.mp3") == await S.pcm("default")
    asyncio.run(go())


def test_the_settings_are_refused_when_they_do_not_fit():
    assert problems({"timerSound": "gong"}, {})
    assert problems({"timerSoundUrl": "ftp://x"}, {})
    assert not problems({"timerSound": "custom", "timerSoundUrl": "http://x/a.wav"}, {})
    assert not problems({"timerSound": "gong"}, {"timerSound": "gong"})   # stored values stay saveable
