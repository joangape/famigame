from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

import main
from src import boot_intro
from src.audio import BOOT_CHORD_AT, BOOT_NOTE_STEP, BOOT_NOTES
from src.boot_intro import BootIntro
from src.host_ui import BG_CREAM

SIZE = (1280, 720)


@pytest.fixture
def screen():
    pygame.init()
    return pygame.display.set_mode(SIZE)


@pytest.fixture
def intro(screen):
    now = [100.0]
    result = BootIntro(SIZE, MagicMock(), clock=lambda: now[0])
    result.now = now
    return result


def _corners_and_center(screen):
    w, h = SIZE
    return {tuple(screen.get_at(p))[:3] for p in ((0, 0), (w - 1, h - 1), (w // 2, h // 2))}


def test_goes_from_black_to_the_lobby_background(intro, screen):
    intro.render(screen)
    assert _corners_and_center(screen) == {(0, 0, 0)}
    assert not intro.finished
    intro.now[0] += boot_intro.DURATION - 0.001
    intro.render(screen)
    assert _corners_and_center(screen) == {BG_CREAM}
    intro.now[0] += 0.002
    assert intro.finished


def test_plays_its_sound_once(intro, screen):
    for _ in range(int(boot_intro.DURATION * 10)):
        intro.render(screen)
        intro.now[0] += 0.1
    intro._sound_engine.play.assert_called_once_with("boot")


def test_can_be_skipped(intro, screen):
    intro.render(screen)
    intro.skip()
    assert intro.finished


def test_one_note_per_letter_before_the_chord():
    assert len(BOOT_NOTES) == len(boot_intro.TITLE)
    assert (len(BOOT_NOTES) - 1) * BOOT_NOTE_STEP < BOOT_CHORD_AT


@pytest.mark.parametrize(
    "args, expected",
    [([], False), (["--fullscreen"], True), (["--fullscreen", "--no-intro"], False), (["--intro"], True)],
)
def test_only_fullscreen_has_intro_by_default(args, expected):
    assert main.parse_args(args).intro is expected


def test_a_key_skips_the_intro_without_reaching_the_lobby():
    pygame.init()
    base = ["--port", "0", "--no-wifi-setup", "--mute", "--intro"]
    keys = [[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)], []]
    with (
        patch.object(main.pygame.event, "get", side_effect=keys),
        patch.object(main.HostScreenManager, "handle_input") as handle_input,
        patch.object(main.HostScreenManager, "render") as render,
    ):
        main.main([*base, "--frames", "2"])
    handle_input.assert_not_called()
    assert render.call_count == 2


def test_the_lobby_is_not_drawn_during_the_intro():
    with patch.object(main.HostScreenManager, "render") as render:
        main.main(["--port", "0", "--no-wifi-setup", "--mute", "--intro", "--frames", "2"])
    render.assert_not_called()
