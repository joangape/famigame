from __future__ import annotations

import os
from pathlib import Path
import subprocess

import pytest

SCRIPT = Path(__file__).parent.parent / "deploy/rpi/quiet-boot.sh"
CMDLINE = (
    "console=serial0,115200 console=tty1 root=PARTUUID=2502287a-02 rootfstype=ext4 "
    "fsck.repair=yes rootwait cfg80211.ieee80211_regdom=ES"
)
CONFIG = "dtparam=audio=on\n\n[pi5]\ndtoverlay=nospi10\n"


@pytest.fixture
def boot(tmp_path):
    (tmp_path / "cmdline.txt").write_text(CMDLINE)
    (tmp_path / "config.txt").write_text(CONFIG)
    return tmp_path


def run(boot, *args):
    return subprocess.run(
        ["bash", str(SCRIPT), *args], env={**os.environ, "BOOT_DIR": str(boot)}, capture_output=True
    )


def test_hides_the_console_and_keeps_the_other_options(boot):
    assert run(boot).returncode == 0
    text = (boot / "cmdline.txt").read_text()
    assert text.count("\n") == 1
    words = text.split()
    assert "console=tty1" not in words
    assert {"console=tty3", "quiet", "logo.nologo", "vt.global_cursor_default=0"} <= set(words)
    assert set(CMDLINE.split()) - {"console=tty1"} <= set(words)
    # Debe valer para cualquier modelo, no solo para la última sección del fichero.
    assert (boot / "config.txt").read_text().split("[all]")[1].split()[-1] == "disable_splash=1"


def test_running_twice_changes_nothing_more(boot):
    run(boot)
    first = {p.name: p.read_text() for p in boot.iterdir()}
    assert run(boot).returncode == 0
    assert {p.name: p.read_text() for p in boot.iterdir()} == first


def test_undo_restores_the_original_files(boot):
    run(boot)
    assert run(boot, "--undo").returncode == 0
    assert {p.name: p.read_text() for p in boot.iterdir()} == {
        "cmdline.txt": CMDLINE,
        "config.txt": CONFIG,
    }


def test_does_not_touch_an_unexpected_cmdline(boot):
    (boot / "cmdline.txt").write_text("")
    assert run(boot).returncode != 0
    assert (boot / "cmdline.txt").read_text() == ""
    assert (boot / "config.txt").read_text() == CONFIG
