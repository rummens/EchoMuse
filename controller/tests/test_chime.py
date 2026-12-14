"""The timer chime URL a speaker fetches (em_chime): one file, nothing else."""
import em_chime
import em_timers


class Req:
    def __init__(self, path): self.path = path


def test_only_the_chime_is_answered_and_everything_else_goes_to_the_websocket_handshake():
    assert em_chime.process_request(None, Req("/control")) is None
    assert em_chime.process_request(None, Req("/")) is None
    assert em_chime.process_request(None, Req("/sounds/../em_db.py")) is None
    assert em_chime.process_request(None, Req("/sounds/timer_finished.flac?x=1")) is None


def test_the_chime_is_served_as_the_bundled_flac():
    r = em_chime.process_request(None, Req(em_chime.PATH))
    assert r.status_code == 200
    assert r.headers["Content-Type"] == "audio/flac"
    assert r.body == open(em_timers.ALARM_SOUND_FILE, "rb").read()
    assert r.headers["Content-Length"] == str(len(r.body))


def test_the_url_names_the_link_port_and_is_empty_before_the_listener_is_up():
    assert em_chime.url({"ip": "10.0.0.5", "port": 8767}) == "http://10.0.0.5:8767/sounds/timer_finished.flac"
    assert em_chime.url({"ip": "", "port": 8767}) == ""
