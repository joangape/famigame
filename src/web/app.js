(() => {
  const STORAGE_KEY = "famigame_nickname";
  const NEW_PLAYER = "new"; // valor de «Soy nuevo…» en el desplegable
  const KNOWN_PREFIX = "known:"; // y el de cada jugador conocido, seguido del nombre
  const RECONNECT_MS = 2000;
  const CONFIRM_MS = 4000; // tiempo para confirmar un borrado con un segundo toque
  const JOIN_TIMEOUT_MS = 6000;

  // Navigation screens
  const connectScreen = document.getElementById("connect-screen");
  const controllerScreen = document.getElementById("controller-screen");
  const connectedScreen = document.getElementById("connected-screen");

  // Connect Screen Elements
  const nameInput = document.getElementById("player-name");
  const knownPlayerGroup = document.getElementById("known-player-group");
  const knownPlayerSelect = document.getElementById("known-player");
  const newPlayerGroup = document.getElementById("new-player-group");
  const connectBtn = document.getElementById("connect-btn");
  const statusMsg = document.getElementById("status-msg");

  // Controller Screen Elements
  const ctrlAvatar = document.getElementById("ctrl-avatar");
  const ctrlBadge = document.getElementById("ctrl-badge");
  const ctrlCapitanBadge = document.getElementById("ctrl-capitan-badge");
  const ctrlName = document.getElementById("ctrl-name");
  const ctrlRoleBanner = document.getElementById("ctrl-role-banner");
  const ctrlRoleText = document.getElementById("ctrl-role-text");
  const ctrlRoleFullscreenBtn = document.getElementById("ctrl-role-fullscreen-btn");
  const ctrlPingBtn = document.getElementById("ctrl-ping-btn");
  const ctrlPauseBtn = document.getElementById("ctrl-pause-btn");
  const ctrlDisconnectBtn = document.getElementById("ctrl-disconnect-btn");
  const ctrlToast = document.getElementById("ctrl-toast");
  const toGamepadBtn = document.getElementById("to-gamepad-btn");

  // Gestión de jugadores
  const ctrlPlayersBtn = document.getElementById("ctrl-players-btn");
  const playersPanel = document.getElementById("players-panel");
  const playersCloseBtn = document.getElementById("players-close-btn");
  const playersStatus = document.getElementById("players-status");
  const renameInput = document.getElementById("rename-input");
  const renameBtn = document.getElementById("rename-btn");
  const deleteSelfBtn = document.getElementById("delete-self-btn");
  const savedPlayers = document.getElementById("saved-players");
  const savedPlayersList = document.getElementById("saved-players-list");

  // Gamepad Elements
  const dpad = document.getElementById("dpad");
  const dpadButtons = Array.from(document.querySelectorAll(".dpad-btn"));
  const btnA = document.getElementById("btn-a");
  const btnB = document.getElementById("btn-b");

  // Connected Screen (Legacy/Fallback) Elements
  const playerCard = document.getElementById("player-card");
  const playerBadge = document.getElementById("player-badge");
  const avatarContainer = document.getElementById("avatar-container");
  const playerNameDisplay = document.getElementById("player-name-display");
  const pongFeedback = document.getElementById("pong-feedback");
  const pingBtn = document.getElementById("ping-btn");
  const disconnectBtn = document.getElementById("disconnect-btn");

  // WebSocket and Session State
  let socket = null;
  let hasJoined = false;
  let pendingJoin = null; // entrada pedida, a la espera de conexión o de respuesta
  let joinTimer = null;
  let reconnectTimer = null;
  let suggestedName = "";
  let shownPlayers = "";
  let isCapitan = false;
  let fullscreenAvailable = true; // en la Raspberry Pi, no
  let playerChoiceTouched = false;
  let toastTimer = null;

  // Controller Input State
  let currentDirection = "none";
  const buttonStates = { a: false, b: false };
  let dpadTouchId = null;
  const buttonTouches = new Map(); // touchId -> "a" | "b"

  // Último nombre con el que se jugó en este móvil
  let lastName = "";
  try {
    lastName = localStorage.getItem(STORAGE_KEY) || "";
  } catch (_) {
    // Ignore storage restrictions
  }
  nameInput.value = lastName;

  // A y B: dos pulsos cortos (vibra, pausa, vibra). Por debajo de unos 30 ms
  // muchos móviles Android apenas mueven el motor y no se nota.
  const ACTION_BUTTON_VIBRATION = [45, 40, 35];
  let alertVibrationUntil = 0;

  // Los avisos del juego (isAlert) no los deben cortar los toques de los
  // botones: cada vibrate() cancela el anterior.
  function vibrate(ms = 15, isAlert = false) {
    if (isAlert) {
      alertVibrationUntil = Date.now() + ms.reduce((total, part) => total + part, 0);
    } else if (Date.now() < alertVibrationUntil) {
      return;
    }
    if (navigator.vibrate) {
      try {
        navigator.vibrate(ms);
      } catch (_) {}
    }
  }

  // Efectos sintetizados con Web Audio (sin archivos de sonido).
  const SFX = {
    // Golpe de bomba: caída grave y áspera
    hit: [
      { type: "sawtooth", from: 440, to: 55, duration: 0.45, volume: 0.5 },
      { type: "square", from: 160, to: 40, duration: 0.3, volume: 0.35 },
    ],
    // Choque entre jugadores: "boing" corto
    bump: [{ type: "triangle", from: 180, to: 420, duration: 0.14, volume: 0.45 }],
  };
  let audioCtx = null;

  // Los navegadores solo permiten sonar tras un gesto del usuario.
  function unlockAudio() {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) return;
    try {
      if (!audioCtx) audioCtx = new AudioContextClass();
      if (audioCtx.state !== "running") audioCtx.resume().catch(() => {});
    } catch (_) {}
  }

  ["pointerup", "touchend", "click", "keydown"].forEach((type) => {
    window.addEventListener(type, unlockAudio, { capture: true, passive: true });
  });

  function playSfx(name) {
    const voices = SFX[name];
    if (!voices || !audioCtx || audioCtx.state !== "running") return;
    const start = audioCtx.currentTime;
    voices.forEach(({ type, from, to, duration, volume }) => {
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(from, start);
      osc.frequency.exponentialRampToValueAtTime(to, start + duration);
      gain.gain.setValueAtTime(volume, start);
      gain.gain.exponentialRampToValueAtTime(0.001, start + duration);
      osc.connect(gain).connect(audioCtx.destination);
      osc.start(start);
      osc.stop(start + duration);
    });
  }

  function setElementVisible(el, visible, displayStyle = "inline-flex") {
    if (!el) return;
    if (visible) {
      el.removeAttribute("hidden");
      el.hidden = false;
      el.classList.remove("is-hidden");
      el.style.display = displayStyle;
    } else {
      el.setAttribute("hidden", "");
      el.hidden = true;
      el.classList.add("is-hidden");
      el.style.display = "none";
    }
  }

  function showStatus(text, isError = false, banner = statusMsg) {
    banner.textContent = text;
    banner.classList.toggle("is-error", Boolean(text) && isError);
    banner.hidden = !text;
  }

  function rememberName(name) {
    lastName = name;
    try {
      localStorage.setItem(STORAGE_KEY, name);
    } catch (_) {}
  }

  function showToast(text, durationMs = 1200) {
    if (!ctrlToast) return;
    ctrlToast.textContent = text;
    ctrlToast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      ctrlToast.hidden = true;
    }, durationMs);
  }

  function showConnectScreen(notice = "", isError = false) {
    document.body.classList.remove("has-controller-active");
    document.documentElement.classList.remove("has-controller-active");
    if (controllerScreen) setElementVisible(controllerScreen, false);
    if (connectedScreen) setElementVisible(connectedScreen, false);
    setElementVisible(connectScreen, true, "block");
    setConnecting(false);
    resetInputState();
    setElementVisible(ctrlCapitanBadge, false);
    setElementVisible(ctrlPauseBtn, false);
    setElementVisible(ctrlRoleFullscreenBtn, false);
    if (ctrlRoleBanner) {
      setElementVisible(ctrlRoleBanner, false);
      if (ctrlRoleText) {
        ctrlRoleText.textContent = "";
      }
    }
    showStatus(notice, isError);
  }

  function buildShapeMarkup(shape, color) {
    const stroke = "#2B2D42";
    const strokeWidth = "5";
    switch (shape) {
      case "square":
        return `<rect x="20" y="20" width="80" height="80" rx="18" fill="${color}" stroke="${stroke}" stroke-width="${strokeWidth}" stroke-linejoin="round" />`;
      case "triangle":
        return `<path d="M60 14 L106 96 Q109 102 102 102 L18 102 Q11 102 14 96 Z" fill="${color}" stroke="${stroke}" stroke-width="${strokeWidth}" stroke-linejoin="round" />`;
      case "star":
        return `<polygon points="60,10 73,40 106,43 81,65 88,98 60,81 32,98 39,65 14,43 47,40" fill="${color}" stroke="${stroke}" stroke-width="${strokeWidth}" stroke-linejoin="round" />`;
      case "diamond":
        return `<polygon points="60,12 106,60 60,108 14,60" fill="${color}" stroke="${stroke}" stroke-width="${strokeWidth}" stroke-linejoin="round" />`;
      case "drop":
        return `<path d="M60 12 C60 12 102 56 102 76 A42 42 0 1 1 18 76 C18 56 60 12 60 12 Z" fill="${color}" stroke="${stroke}" stroke-width="${strokeWidth}" stroke-linejoin="round" />`;
      case "circle":
      default:
        return `<circle cx="60" cy="60" r="44" fill="${color}" stroke="${stroke}" stroke-width="${strokeWidth}" />`;
    }
  }

  function createAvatarSvg(shape, color, size = 120) {
    const faceY = shape === "triangle" || shape === "drop" ? 68 : 60;
    const bodyMarkup = buildShapeMarkup(shape, color);

    return `
      <svg class="avatar-svg" viewBox="0 0 120 120" width="${size}" height="${size}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Avatar del jugador">
        ${bodyMarkup}
        <ellipse cx="39" cy="${faceY + 6}" rx="6.5" ry="4" fill="#FF758F" opacity="0.85" />
        <ellipse cx="81" cy="${faceY + 6}" rx="6.5" ry="4" fill="#FF758F" opacity="0.85" />
        <circle cx="45" cy="${faceY - 3}" r="5.5" fill="#2B2D42" />
        <circle cx="43.2" cy="${faceY - 5}" r="2" fill="#FFFFFF" />
        <circle cx="75" cy="${faceY - 3}" r="5.5" fill="#2B2D42" />
        <circle cx="73.2" cy="${faceY - 5}" r="2" fill="#FFFFFF" />
        <path d="M 51 ${faceY + 4} Q 60 ${faceY + 14} 69 ${faceY + 4}" fill="none" stroke="#2B2D42" stroke-width="4.5" stroke-linecap="round" />
      </svg>
    `;
  }

  function renderAvatar(shape, color) {
    if (avatarContainer) {
      avatarContainer.innerHTML = createAvatarSvg(shape, color, 120);
    }
    if (ctrlAvatar) {
      ctrlAvatar.innerHTML = createAvatarSvg(shape, color, 38);
    }
  }

  function renderPlayerJoined(player) {
    const rawColor = String(player.color || "#FF5964");
    const color = /^[#a-zA-Z0-9(),.\s%-]+$/.test(rawColor) ? rawColor : "#FF5964";
    const shape = player.shape || "circle";
    const number = player.number || 1;
    const name = player.name || `Jugador ${number}`;

    // Update Connected Screen
    if (playerCard) playerCard.style.setProperty("--player-accent", color);
    if (playerBadge) playerBadge.textContent = `JUGADOR #${number}`;
    if (playerNameDisplay) playerNameDisplay.textContent = name;
    if (pongFeedback) {
      pongFeedback.textContent = "¡Conectado a la tele! 📺";
      pongFeedback.classList.remove("is-pop");
    }

    // Update Controller Screen
    if (ctrlBadge) ctrlBadge.textContent = `JUGADOR #${number}`;
    if (ctrlName) ctrlName.textContent = name;
    renderAvatar(shape, color);

    const isCap = Boolean(player.is_capitan);
    setCapitan(isCap);
    setElementVisible(ctrlCapitanBadge, isCap);
    setElementVisible(ctrlPauseBtn, isCap, "inline-flex");
    setElementVisible(ctrlRoleFullscreenBtn, isCap && fullscreenAvailable, "inline-flex");
    if (ctrlRoleBanner) {
      setElementVisible(ctrlRoleBanner, true, "flex");
      ctrlRoleBanner.classList.toggle("is-capitan", isCap);
      if (ctrlRoleText) {
        setElementVisible(ctrlRoleText, !isCap, "inline");
        if (isCap) {
          ctrlRoleText.textContent = "👑 Eres el Capitán";
        } else {
          ctrlRoleText.textContent = "Esperando al Capitán para iniciar...";
        }
      }
    }

    // Direct controller activation
    setElementVisible(connectScreen, false);
    if (connectedScreen) setElementVisible(connectedScreen, false);
    setElementVisible(controllerScreen, true, "flex");
    document.body.classList.add("has-controller-active");
    document.documentElement.classList.add("has-controller-active");

    showToast("¡Mando listo! 🎮", 1000);
  }

  function sendWs(payload) {
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify(payload));
    }
  }

  // =========================================================================
  // Gamepad Input Logic (TASK-004)
  // =========================================================================

  function resetInputState() {
    currentDirection = "none";
    buttonStates.a = false;
    buttonStates.b = false;
    dpadTouchId = null;
    buttonTouches.clear();
    dpadButtons.forEach((btn) => btn.classList.remove("is-active"));
    if (btnA) btnA.classList.remove("is-active");
    if (btnB) btnB.classList.remove("is-active");
  }

  function setDpadDirection(newDir) {
    if (newDir === currentDirection) return;
    currentDirection = newDir;

    dpadButtons.forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.dir === currentDirection);
    });

    if (currentDirection !== "none") {
      vibrate(15);
    }

    sendWs({
      type: "input",
      action: "direction_change",
      direction: currentDirection,
    });
  }

  function calculateDpadDirection(clientX, clientY) {
    if (!dpad) return "none";
    const rect = dpad.getBoundingClientRect();
    const cx = rect.left + rect.width / 2;
    const cy = rect.top + rect.height / 2;
    const dx = clientX - cx;
    const dy = clientY - cy;

    // Deadzone in the center
    const deadzone = Math.min(rect.width, rect.height) * 0.16;
    if (Math.hypot(dx, dy) < deadzone) {
      return "none";
    }

    if (Math.abs(dx) > Math.abs(dy)) {
      return dx > 0 ? "right" : "left";
    } else {
      return dy > 0 ? "down" : "up";
    }
  }

  function setButtonState(button, isPressed) {
    if (button !== "a" && button !== "b") return;
    if (buttonStates[button] === isPressed) return;

    buttonStates[button] = isPressed;
    const targetBtn = button === "a" ? btnA : btnB;
    if (targetBtn) {
      targetBtn.classList.toggle("is-active", isPressed);
    }

    if (isPressed) {
      vibrate(ACTION_BUTTON_VIBRATION);
    }

    sendWs({
      type: "input",
      action: isPressed ? "press" : "release",
      button,
    });
  }

  // Multi-Touch Handlers for D-Pad
  if (dpad) {
    dpad.addEventListener("touchstart", (e) => {
      e.preventDefault();
      if (dpadTouchId === null && e.changedTouches.length > 0) {
        const touch = e.changedTouches[0];
        dpadTouchId = touch.identifier;
        setDpadDirection(calculateDpadDirection(touch.clientX, touch.clientY));
      }
    }, { passive: false });
  }

  // Prevent any scrolling gesture while controller screen is active
  if (controllerScreen) {
    controllerScreen.addEventListener("touchstart", (e) => {
      if (e.target.closest("#dpad") || e.target.closest(".action-cluster") || e.target.closest(".gamepad-surface")) {
        e.preventDefault();
      }
    }, { passive: false });

    controllerScreen.addEventListener("touchmove", (e) => {
      e.preventDefault();
    }, { passive: false });
  }

  window.addEventListener("touchmove", (e) => {
    if (controllerScreen && !controllerScreen.hidden && playersPanel.hidden) {
      e.preventDefault();
    }
    if (dpadTouchId === null) return;
    for (let i = 0; i < e.touches.length; i++) {
      const touch = e.touches[i];
      if (touch.identifier === dpadTouchId) {
        setDpadDirection(calculateDpadDirection(touch.clientX, touch.clientY));
        break;
      }
    }
  }, { passive: false });

  function handleTouchEndOrCancel(e) {
    if (dpadTouchId !== null) {
      for (let i = 0; i < e.changedTouches.length; i++) {
        if (e.changedTouches[i].identifier === dpadTouchId) {
          dpadTouchId = null;
          setDpadDirection("none");
          break;
        }
      }
    }

    for (let i = 0; i < e.changedTouches.length; i++) {
      const id = e.changedTouches[i].identifier;
      if (buttonTouches.has(id)) {
        const btnKey = buttonTouches.get(id);
        buttonTouches.delete(id);
        // Only release if no other touch is holding this button
        let stillHeld = false;
        for (const heldBtn of buttonTouches.values()) {
          if (heldBtn === btnKey) {
            stillHeld = true;
            break;
          }
        }
        if (!stillHeld) {
          setButtonState(btnKey, false);
        }
      }
    }
  }

  window.addEventListener("touchend", handleTouchEndOrCancel, { passive: true });
  window.addEventListener("touchcancel", handleTouchEndOrCancel, { passive: true });

  // Touch Handlers for Action Buttons A & B
  function setupActionButtonTouch(element, btnKey) {
    if (!element) return;
    element.addEventListener("touchstart", (e) => {
      e.preventDefault();
      for (let i = 0; i < e.changedTouches.length; i++) {
        const touch = e.changedTouches[i];
        buttonTouches.set(touch.identifier, btnKey);
      }
      setButtonState(btnKey, true);
    }, { passive: false });
  }

  setupActionButtonTouch(btnA, "a");
  setupActionButtonTouch(btnB, "b");

  // Mouse / Pointer fallback for D-Pad
  dpadButtons.forEach((btn) => {
    btn.addEventListener("mousedown", (e) => {
      e.preventDefault();
      setDpadDirection(btn.dataset.dir || "none");
    });
  });

  window.addEventListener("mouseup", () => {
    if (dpadTouchId === null && currentDirection !== "none") {
      setDpadDirection("none");
    }
    if (buttonStates.a && buttonTouches.size === 0) setButtonState("a", false);
    if (buttonStates.b && buttonTouches.size === 0) setButtonState("b", false);
  });

  // Mouse fallback for Action Buttons
  if (btnA) {
    btnA.addEventListener("mousedown", (e) => {
      e.preventDefault();
      setButtonState("a", true);
    });
  }
  if (btnB) {
    btnB.addEventListener("mousedown", (e) => {
      e.preventDefault();
      setButtonState("b", true);
    });
  }

  // Keyboard Desktop Fallback
  const KEY_DIR_MAP = {
    ArrowUp: "up",
    KeyW: "up",
    ArrowDown: "down",
    KeyS: "down",
    ArrowLeft: "left",
    KeyA: "left",
    ArrowRight: "right",
    KeyD: "right",
  };

  const KEY_BTN_MAP = {
    KeyJ: "a",
    KeyZ: "a",
    Space: "a",
    KeyK: "b",
    KeyX: "b",
  };

  window.addEventListener("keydown", (e) => {
    if (document.activeElement === nameInput) return;
    if (controllerScreen.hidden || !playersPanel.hidden) return;

    if (KEY_DIR_MAP[e.code]) {
      e.preventDefault();
      if (!e.repeat) {
        setDpadDirection(KEY_DIR_MAP[e.code]);
      }
    } else if (KEY_BTN_MAP[e.code]) {
      e.preventDefault();
      if (!e.repeat) {
        setButtonState(KEY_BTN_MAP[e.code], true);
      }
    }
  });

  window.addEventListener("keyup", (e) => {
    if (document.activeElement === nameInput) return;
    if (controllerScreen.hidden || !playersPanel.hidden) return;

    if (KEY_DIR_MAP[e.code] && currentDirection === KEY_DIR_MAP[e.code]) {
      setDpadDirection("none");
    } else if (KEY_BTN_MAP[e.code]) {
      setButtonState(KEY_BTN_MAP[e.code], false);
    }
  });

  // =========================================================================
  // Connection and Session Management
  // =========================================================================

  // Borrar pide un segundo toque en el mismo botón.
  let confirmingBtn = null;
  let confirmTimer = null;

  function cancelConfirm() {
    clearTimeout(confirmTimer);
    if (!confirmingBtn) return;
    confirmingBtn.textContent = confirmingBtn.dataset.label;
    confirmingBtn.classList.remove("is-confirming");
    confirmingBtn = null;
  }

  function confirmTap(btn) {
    const confirmed = btn === confirmingBtn;
    cancelConfirm();
    if (confirmed) return true;
    confirmingBtn = btn;
    btn.dataset.label = btn.textContent;
    btn.textContent = "¿Seguro?";
    btn.classList.add("is-confirming");
    confirmTimer = setTimeout(cancelConfirm, CONFIRM_MS);
    return false;
  }

  function setCapitan(value) {
    isCapitan = value;
    savedPlayers.hidden = !isCapitan || savedPlayersList.childElementCount === 0;
  }

  function renderSavedPlayers(players) {
    const others = players.filter((player) => player.name !== lastName);
    const received = JSON.stringify(others);
    if (received === shownPlayers) return; // no perder una confirmación a medias
    shownPlayers = received;
    if (confirmingBtn !== deleteSelfBtn) cancelConfirm();
    savedPlayersList.replaceChildren(
      ...others.map(({ name, connected }) => {
        const row = document.createElement("li");
        row.className = "saved-player";
        const label = document.createElement("span");
        label.className = "saved-player-name";
        label.textContent = connected ? `${name} (conectado)` : name;
        row.append(label);
        if (!connected) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "retro-btn btn-pill btn-secondary";
          btn.textContent = "Borrar";
          btn.setAttribute("aria-label", `Borrar a ${name}`);
          btn.addEventListener("click", () => {
            if (confirmTap(btn)) sendWs({ type: "delete_player", name });
          });
          row.append(btn);
        }
        return row;
      })
    );
    setCapitan(isCapitan);
  }

  function openPlayersPanel() {
    renameInput.value = lastName;
    showStatus("", false, playersStatus);
    playersPanel.hidden = false;
    shownPlayers = ""; // hasta ahora era la lista de la pantalla de entrada
    playersPanel.scrollTop = 0;
    sendWs({ type: "watch_players" });
  }

  function closePlayersPanel() {
    if (playersPanel.hidden) return;
    cancelConfirm();
    renameInput.blur();
    playersPanel.hidden = true;
    if (hasJoined) sendWs({ type: "unwatch_players" });
  }

  function requestRename() {
    renameInput.blur();
    sendWs({ type: "rename", name: renameInput.value });
  }

  ctrlPlayersBtn.addEventListener("click", openPlayersPanel);
  playersCloseBtn.addEventListener("click", closePlayersPanel);
  renameBtn.addEventListener("click", requestRename);
  renameInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      requestRename();
    }
  });
  deleteSelfBtn.addEventListener("click", () => {
    if (confirmTap(deleteSelfBtn)) sendWs({ type: "delete_self" });
  });

  function setConnecting(connecting) {
    connectBtn.disabled = connecting;
    connectBtn.textContent = connecting ? "CONECTANDO..." : "¡CONECTARME!";
  }

  function updateNewPlayerField() {
    newPlayerGroup.hidden = !knownPlayerGroup.hidden && knownPlayerSelect.value !== NEW_PLAYER;
  }

  function addPlayerOption(value, text, disabled = false) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = text;
    option.disabled = disabled;
    knownPlayerSelect.append(option);
  }

  function renderKnownPlayers(players, suggestion) {
    suggestedName = suggestion;
    nameInput.placeholder = suggestion;

    // Rehacer la lista cierra el desplegable: solo si ha cambiado algo.
    const received = JSON.stringify(players);
    if (received === shownPlayers) return;
    shownPlayers = received;

    const previousChoice = knownPlayerSelect.value || NEW_PLAYER;
    knownPlayerSelect.replaceChildren();
    addPlayerOption("", "Elige tu nombre…", true);
    players.forEach(({ name, connected }) => {
      addPlayerOption(KNOWN_PREFIX + name, connected ? `${name} (conectado)` : name, connected);
    });
    addPlayerOption(NEW_PLAYER, "Soy nuevo…");

    const isKnown = (name) => players.some((player) => player.name === name);
    if (playerChoiceTouched) {
      knownPlayerSelect.value = previousChoice;
    } else if (lastName) {
      knownPlayerSelect.value = isKnown(lastName) ? KNOWN_PREFIX + lastName : NEW_PLAYER;
    } else {
      knownPlayerSelect.value = "";
    }
    if (knownPlayerSelect.selectedIndex < 0) knownPlayerSelect.value = "";
    // El último nombre solo aparece escrito si la tele no lo conoce.
    if (!playerChoiceTouched) nameInput.value = isKnown(lastName) ? "" : lastName;

    knownPlayerGroup.hidden = players.length === 0;
    updateNewPlayerField();
  }

  function chosenPlayer() {
    if (!knownPlayerGroup.hidden) {
      const choice = knownPlayerSelect.value;
      if (!choice) return null;
      if (choice !== NEW_PLAYER) return { name: choice.slice(KNOWN_PREFIX.length), known: true };
    }
    const typed = nameInput.value.trim();
    return { name: typed || suggestedName, known: false, isSuggestion: !typed };
  }

  // Que una lista recién llegada no esconda el campo a quien ya lo está usando.
  function keepAsNewPlayer() {
    playerChoiceTouched = true;
    knownPlayerSelect.value = NEW_PLAYER;
  }

  // Tras bloquear el móvil la conexión puede parecer abierta y estar muerta.
  function abandonJoin() {
    if (!pendingJoin) return;
    pendingJoin = null;
    const deadSocket = socket;
    socket = null;
    if (deadSocket) deadSocket.close();
    showConnectScreen("La tele no responde. Inténtalo de nuevo.", true);
    openSocket();
  }

  function sendJoin() {
    sendWs({ type: "join", name: pendingJoin.name, known: pendingJoin.known });
  }

  function connectToGame() {
    if (hasJoined || pendingJoin) return;
    const choice = chosenPlayer();
    if (!choice) {
      showStatus("Elige tu nombre en la lista, o «Soy nuevo…».", true);
      return;
    }
    if (!choice.known) keepAsNewPlayer();
    pendingJoin = choice;
    clearTimeout(joinTimer);
    joinTimer = setTimeout(abandonJoin, JOIN_TIMEOUT_MS);
    setConnecting(true);
    showStatus("Conectando con la tele...", false);
    if (socket && socket.readyState === WebSocket.OPEN) {
      sendJoin();
    } else {
      openSocket();
    }
  }

  function scheduleReconnect() {
    clearTimeout(reconnectTimer);
    reconnectTimer = setTimeout(openSocket, RECONNECT_MS);
  }

  // La conexión se abre con la página: antes de entrar sirve para ver la lista de jugadores.
  function openSocket() {
    clearTimeout(reconnectTimer);
    if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
      return;
    }

    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${protocol}//${location.host}/ws`;

    try {
      socket = new WebSocket(wsUrl);
    } catch (_) {
      pendingJoin = null;
      showConnectScreen("No se pudo abrir la conexión. Inténtalo de nuevo.", true);
      return;
    }

    const ownSocket = socket;
    socket.addEventListener("open", () => {
      if (socket !== ownSocket) return;
      sendWs({ type: "watch_players" });
      if (pendingJoin) sendJoin();
    });

    socket.addEventListener("message", (event) => {
      if (socket !== ownSocket) return;
      let data;
      try {
        data = JSON.parse(event.data);
      } catch (_) {
        return;
      }

      if (data.type === "joined" && data.player) {
        hasJoined = true;
        pendingJoin = null;
        showStatus("");
        rememberName(data.player.name);
        fullscreenAvailable = data.fullscreen_available !== false;
        renderPlayerJoined(data.player);
      } else if (data.type === "join_rejected") {
        const takenSuggestion = data.reason === "name_taken" && pendingJoin && pendingJoin.isSuggestion;
        pendingJoin = null;
        setConnecting(false);
        showStatus(
          takenSuggestion
            ? `Otra persona acaba de coger ese nombre. Pulsa otra vez para ser «${suggestedName}».`
            : data.message,
          true
        );
      } else if (data.type === "known_players") {
        if (hasJoined) renderSavedPlayers(data.players);
        else renderKnownPlayers(data.players, data.suggested_name);
      } else if (data.type === "renamed") {
        rememberName(data.player.name);
        ctrlName.textContent = lastName;
        if (playerNameDisplay) playerNameDisplay.textContent = lastName;
        renameInput.value = lastName;
        showStatus(`Ahora te llamas «${lastName}».`, false, playersStatus);
      } else if (data.type === "player_deleted") {
        showStatus(`«${data.name}» borrado.`, false, playersStatus);
      } else if (data.type === "self_deleted") {
        rememberName("");
        returnToConnectScreen(`«${data.name}» ya no está guardado.`, false);
        sendWs({ type: "watch_players" });
      } else if (data.type === "manage_rejected") {
        showStatus(data.message, true, playersStatus);
      } else if (data.type === "pause_state") {
        const messages = {
          paused: "⏸ Juego en pausa",
          resumed: "▶ Juego reanudado",
          unavailable: "No hay ninguna partida en juego",
        };
        showToast(messages[data.status] || "", 1200);
      } else if (data.type === "role_update") {
        const isCap = Boolean(data.is_capitan);
        setCapitan(isCap);
        setElementVisible(ctrlCapitanBadge, isCap);
        setElementVisible(ctrlPauseBtn, isCap, "inline-flex");
        setElementVisible(ctrlRoleFullscreenBtn, isCap && fullscreenAvailable, "inline-flex");
        if (ctrlRoleBanner) {
          setElementVisible(ctrlRoleBanner, true, "flex");
          ctrlRoleBanner.classList.toggle("is-capitan", isCap);
          if (ctrlRoleText) {
            setElementVisible(ctrlRoleText, !isCap, "inline");
            if (isCap) {
              ctrlRoleText.textContent = "👑 Eres el Capitán";
              vibrate(30);
              showToast("¡Ahora eres el Capitán! 👑", 1500);
            } else {
              ctrlRoleText.textContent = "Esperando al Capitán " + (data.capitan_name || "") + " para iniciar...";
            }
          }
        }
      } else if (data.type === "pong") {
        if (pongFeedback) {
          pongFeedback.textContent = "¡Saludo enviado a la tele! ✨";
          pongFeedback.classList.add("is-pop");
        }
        showToast("¡Saludo enviado a la tele! 📺✨", 1000);
      } else if (data.type === "ping_rtt") {
        // Eco inmediato: la tele mide así el retardo de este móvil.
        sendWs({ type: "ping_rtt", id: data.id });
      } else if (data.type === "haptic") {
        vibrate(data.pattern, true);
      } else if (data.type === "sfx") {
        playSfx(data.name);
      } else if (data.type === "fullscreen_toggled") {
        showToast("⛶ Pantalla cambiada 📺", 1000);
      } else if (data.type === "error") {
        showToast(data.message || "Acción no permitida", 2000);
      }
    });

    // Un fallo de conexión también termina en "close".
    socket.addEventListener("close", () => {
      if (socket !== ownSocket) return;
      socket = null;
      if (hasJoined) {
        returnToConnectScreen("Se desconectó de la tele. ¡Toca para volver a entrar!", true);
      } else if (pendingJoin) {
        pendingJoin = null;
        showConnectScreen("No pudimos conectar con la tele. ¿Sigue encendida la partida?", true);
      }
      scheduleReconnect();
    });
  }

  // Tras haber jugado se vuelve a ofrecer el propio nombre.
  function returnToConnectScreen(notice, isError) {
    hasJoined = false;
    pendingJoin = null;
    playerChoiceTouched = false;
    shownPlayers = "";
    closePlayersPanel();
    showConnectScreen(notice, isError);
  }

  knownPlayerSelect.addEventListener("change", () => {
    playerChoiceTouched = true;
    showStatus("");
    updateNewPlayerField();
    if (knownPlayerSelect.value === NEW_PLAYER) nameInput.focus();
  });

  nameInput.addEventListener("input", keepAsNewPlayer);

  // Al volver a la página tras bloquear el móvil, no esperar al temporizador.
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && !hasJoined) openSocket();
  });

  connectBtn.addEventListener("click", connectToGame);

  nameInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      connectToGame();
    }
  });

  function triggerFullscreenToggle() {
    vibrate(25);
    showToast("⛶ Cambiando pantalla...", 900);
    sendWs({ type: "toggle_fullscreen" });
  }

  if (ctrlRoleFullscreenBtn) {
    ctrlRoleFullscreenBtn.addEventListener("click", triggerFullscreenToggle);
  }

  if (ctrlPauseBtn) {
    ctrlPauseBtn.addEventListener("click", () => {
      vibrate(25);
      sendWs({ type: "pause" });
    });
  }

  function triggerPing() {
    vibrate(35);
    showToast("👋 ¡Saludando en la tele!", 900);
    sendWs({ type: "ping" });
  }

  if (ctrlPingBtn) ctrlPingBtn.addEventListener("click", triggerPing);
  if (pingBtn) pingBtn.addEventListener("click", triggerPing);

  function handleDisconnect() {
    const ownSocket = socket;
    socket = null;
    if (ownSocket) ownSocket.close();
    returnToConnectScreen("¡Vuelve cuando quieras!", false);
    openSocket();
  }

  if (ctrlDisconnectBtn) ctrlDisconnectBtn.addEventListener("click", handleDisconnect);
  if (disconnectBtn) disconnectBtn.addEventListener("click", handleDisconnect);

  if (toGamepadBtn) {
    toGamepadBtn.addEventListener("click", () => {
      if (connectedScreen) connectedScreen.hidden = true;
      controllerScreen.hidden = false;
      document.body.classList.add("has-controller-active");
      document.documentElement.classList.add("has-controller-active");
    });
  }

  openSocket();
})();
