from __future__ import annotations

import os
import socket
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import main


def test_busy_port_falls_back_to_a_real_port():
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        with patch.object(main, "HostScreenManager", wraps=main.HostScreenManager) as manager:
            code = main.main(
                ["--host", "127.0.0.1", "--port", str(port), "--frames", "1", "--no-wifi-setup", "--mute"]
            )

    assert code == 0
    used = int(manager.call_args.args[0].rsplit(":", 1)[1])
    assert used not in (0, port)


def test_cursor_is_hidden_only_in_fullscreen():
    base = ["--port", "0", "--frames", "1", "--no-wifi-setup", "--mute"]
    with patch.object(main.pygame.mouse, "set_visible") as set_visible:
        main.main(base)
        set_visible.assert_not_called()
        main.main([*base, "--fullscreen"])
    set_visible.assert_called_once_with(False)
