import pygame

from src.network import HOTSPOT_SSID, NetworkError, NetworkSetup, is_raspberry_pi
from src.screen_manager import HostScreenManager, ScreenState
from src.audio import SoundEngine


class FakeNmcli:
    """Simula nmcli y un reloj que solo avanza al esperar."""

    def __init__(self, radio="enabled", wifi="disconnected", connection="", ethernet=None,
                 connects_after=None, fail=None):
        self.radio, self.wifi, self.connection = radio, wifi, connection
        self.ethernet, self.connects_after, self.fail = ethernet, connects_after, fail
        self.now = 0.0
        self.calls: list[list[str]] = []

    def run(self, args):
        self.calls.append(args)
        if self.fail and self.fail in args:
            raise NetworkError("fallo simulado")
        if "status" in args:
            if self.connects_after is not None and self.now >= self.connects_after:
                self.wifi, self.connection = "connected", "casa"
            rows = [f"wlan0:wifi:{self.wifi}:{self.connection}"]
            if self.ethernet:
                rows.append(f"eth0:ethernet:{self.ethernet}:cable")
            return "\n".join(rows) + "\n"
        if args == ["radio", "wifi"]:
            return self.radio + "\n"
        return ""

    def wait(self, seconds):
        self.now += seconds
        return False

    def setup(self):
        setup = NetworkSetup(run=self.run, clock=lambda: self.now, wait=self.wait)
        setup.execute()
        return setup

    @property
    def created(self):
        return any(c[:2] == ["connection", "add"] for c in self.calls)


def test_wifi_off_waits_and_uses_known_network():
    fake = FakeNmcli(radio="disabled", wifi="unavailable", connects_after=12)
    setup = fake.setup()
    assert ["radio", "wifi", "on"] in fake.calls
    assert fake.now == 12 and not fake.created and not setup.hotspot


def test_wifi_off_creates_hotspot_after_60_seconds():
    fake = FakeNmcli(radio="disabled", wifi="unavailable")
    setup = fake.setup()
    assert fake.now == 60 and fake.created and setup.hotspot and setup.error is None
    add = next(c for c in fake.calls if c[:2] == ["connection", "add"])
    assert HOTSPOT_SSID in add and not any("security" in arg or "psk" in arg for arg in add)


def test_wifi_on_but_disconnected_creates_hotspot_without_waiting():
    fake = FakeNmcli()
    assert fake.setup().hotspot and fake.now == 0


def test_connection_in_progress_is_not_interrupted():
    fake = FakeNmcli(wifi="connecting (getting IP configuration)", connects_after=5)
    assert not fake.setup().hotspot and not fake.created


def test_connected_wifi_or_cable_leaves_network_alone():
    for fake in (FakeNmcli(wifi="connected", connection="casa"),
                 FakeNmcli(radio="disabled", ethernet="connected")):
        assert not fake.setup().hotspot
        assert not fake.created and ["radio", "wifi", "on"] not in fake.calls


def test_existing_hotspot_is_reused_and_stopped_on_shutdown():
    fake = FakeNmcli(wifi="connected", connection=HOTSPOT_SSID)
    setup = fake.setup()
    assert setup.hotspot and not fake.created
    setup.shutdown()
    assert fake.calls[-1] == ["connection", "down", HOTSPOT_SSID]


def test_failure_is_reported():
    setup = FakeNmcli(fail="up").setup()
    assert setup.finished and not setup.hotspot and setup.error == "fallo simulado"


def test_raspberry_detection(tmp_path):
    model = tmp_path / "model"
    model.write_text("Raspberry Pi 3 Model B\x00")
    assert is_raspberry_pi(model)
    assert not is_raspberry_pi(tmp_path / "missing")


def _screen_flow(fake):
    pygame.init()
    screen = pygame.Surface((1280, 720))
    manager = HostScreenManager("http://old", sound_engine=SoundEngine(auto_init=False))
    setup = NetworkSetup(run=fake.run, clock=lambda: fake.now, wait=fake.wait)
    manager.wait_for_network(setup, lambda hotspot: "http://10.42.0.1:8080" if hotspot else "http://lan")
    manager.update(1.0)
    manager.render(screen, [], 1.0)
    assert manager.state == ScreenState.NETWORK
    setup.execute()
    manager.update(2.0)
    manager.render(screen, [], 2.0)
    return manager, screen


def test_lobby_shows_hotspot_after_setup():
    manager, _ = _screen_flow(FakeNmcli())
    assert manager.state == ScreenState.LOBBY
    assert manager.lobby_renderer.url == "http://10.42.0.1:8080"
    assert manager.lobby_renderer.wifi_name == HOTSPOT_SSID


def test_error_stays_on_screen_until_confirmed():
    from src.state import Player

    manager, _ = _screen_flow(FakeNmcli(fail="up"))
    assert manager.state == ScreenState.NETWORK
    host = Player(id="host", number=0, name="Host", color="#FFFFFF", shape="star",
                  connected_at=0.0, last_ping_at=0.0, is_capitan=True)
    assert manager.handle_input(host, "press", button="a")
    assert manager.state == ScreenState.LOBBY and manager.lobby_renderer.wifi_name is None
