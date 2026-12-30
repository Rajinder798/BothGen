// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
"use strict";

const $ = (id) => document.getElementById(id);
const KEY_NAMES = {up: "Up arrow", down: "Down arrow", left: "Left arrow", right: "Right arrow", enter: "Enter",
                   space: "Space", tab: "Tab", capslock: "Caps Lock", backspace: "Backspace", delete: "Delete",
                   insert: "Insert", home: "Home", end: "End", pgup: "Page Up", pgdown: "Page Down",
                   lshift: "Left Shift", rshift: "Right Shift", lctrl: "Left Ctrl", rctrl: "Right Ctrl",
                   lalt: "Left Alt", ralt: "Right Alt", minus: "-", equals: "=", lbracket: "[", rbracket: "]",
                   backslash: "\\", semicolon: ";", apostrophe: "'", comma: ",", period: ".", slash: "/", grave: "`",
                   kpenter: "Numpad Enter", kpplus: "Numpad +", kpminus: "Numpad -", kpasterisk: "Numpad *",
                   kpslash: "Numpad /", kpperiod: "Numpad ."};
// What the browser calls a key, and what the engine calls it. Letters and digits follow below.
const ENGINE_KEYS = {ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "enter",
                     Space: "space", Tab: "tab", CapsLock: "capslock", Backspace: "backspace", Delete: "delete",
                     Insert: "insert", Home: "home", End: "end", PageUp: "pgup", PageDown: "pgdown",
                     ShiftLeft: "lshift", ShiftRight: "rshift", ControlLeft: "lctrl", ControlRight: "rctrl",
                     AltLeft: "lalt", AltRight: "ralt", Minus: "minus", Equal: "equals", BracketLeft: "lbracket",
                     BracketRight: "rbracket", Backslash: "backslash", Semicolon: "semicolon", Quote: "apostrophe",
                     Comma: "comma", Period: "period", Slash: "slash", Backquote: "grave", NumpadEnter: "kpenter",
                     NumpadAdd: "kpplus", NumpadSubtract: "kpminus", NumpadMultiply: "kpasterisk",
                     NumpadDivide: "kpslash", NumpadDecimal: "kpperiod"};
const keyName = (key) => KEY_NAMES[key] ?? (/^kp\d$/.test(key) ? `Numpad ${key[2]}` : key.toUpperCase());

function engineKey(event) {
  // The engine goes by the letter that is printed on the key, not by its place on the keyboard.
  if (/^(Key|Digit)/.test(event.code) && /^[a-z0-9]$/i.test(event.key)) return event.key.toLowerCase();
  if (/^Digit\d$/.test(event.code)) return event.code[5];
  if (/^Numpad\d$/.test(event.code)) return `kp${event.code[6]}`;
  return ENGINE_KEYS[event.code] ?? null;
}
let state = null;
let selected = null;
let notice = null; // A problem with something just pressed; the next press clears it.
let drawn = "";

async function send(action, body = {}) {
  notice = null;
  try {
    const response = await fetch("/api/" + action, {method: "POST", headers: {"Content-Type": "application/json"},
                                                    body: JSON.stringify(body)});
    const result = await response.json();
    if (!result.ok) notice = result.error;
    await refresh();
    return result;
  } catch {
    return showLost();
  }
}

function showLost() {
  notice = "The app has stopped. Close this window and open it again.";
  if (state) draw();
  return {ok: false};
}

async function refresh() {
  try {
    const response = await fetch("/api/state");
    if (!response.ok) throw new Error();
    state = await response.json();
  } catch {
    return showLost();
  }
  const ids = state.games.map((game) => game.id);
  if (!ids.includes(selected)) {
    selected = state.games.find((game) => game.folder === state.last_folder)?.id ?? ids[0] ?? null;
  }
  draw();
}

const skipped = () => state.skipped.map((item) => `${item.name} can't be played. ${item.reason}`).join(" ");
const minutes = (value) => value < 60 ? `${value} min` : `${Math.floor(value / 60)} h ${value % 60} min`;
const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

function draw() {
  // Redraw only on a change, so focus and hover survive the regular refresh.
  const now = JSON.stringify([state, selected, notice]);
  if (now === drawn) return;
  drawn = now;
  drawEngines();
  const game = state.games.find((item) => item.id === selected);
  $("game").hidden = !game;
  $("empty").hidden = Boolean(game);
  $("shelf").hidden = !game;
  if (!game) {
    drawArt("");
    $("empty-problem").textContent = notice || skipped();
    return;
  }
  const running = state.running === game.id;

  document.title = game.title;
  $("title").textContent = game.title;
  $("facts").textContent = `${game.platform} game, version ${game.version}.` +
    (game.minutes ? ` You have played ${minutes(game.minutes)}.` : "");
  drawArt(game.art.back ? `/art/${game.id}/back` : "");
  const building = state.build.running;
  $("play").textContent = running ? "Playing" : "Play";
  $("play").disabled = Boolean(state.running || building || game.problem);
  $("controls-button").hidden = game.platform !== "PS4";
  $("screenshots-button").hidden = game.platform !== "PS4";
  $("saves-button").hidden = game.platform !== "PS4";

  const problem = notice || game.problem || state.message;
  $("status").textContent = running ? "Close the game window when you want to stop." :
    state.running ? "Another game is running. Close it first." :
    building ? "You can play when the engine is ready." : problem || "";
  $("status").classList.toggle("problem", !state.running && !building && Boolean(problem));
  drawLast(game);
  drawShelf();
}

function drawArt(source) {
  const old = $("art").lastElementChild;
  if ((old?.getAttribute("src") ?? "") === source) return;
  if (!source) return $("art").replaceChildren();
  // The new picture fades in over the old one, which then goes.
  const image = Object.assign(new Image(), {alt: "", src: source});
  image.onanimationend = () => { while (image.previousSibling) image.previousSibling.remove(); };
  $("art").append(image);
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) image.onanimationend();
}

function drawLast(game) {
  const last = game.last;
  $("last").hidden = !last;
  if (!last) return;
  $("sessions-button").hidden = !game.sessions.length; // Kept from the next session on.
  const rate = last.frame_rate;
  $("last-title").textContent = rate ? `Last time it ran at ${Math.round(rate.average)} FPS` : "Last time you played";
  const facts = [`${minutes(Math.max(1, Math.round(last.seconds / 60)))} on ${last.engine.replace("This", "this")}`];
  if (rate) {
    facts.push(rate.freezes ? plural(rate.freezes, "freeze") : "no freezes",
               `${Math.round(rate.worst_10_seconds)} FPS in the slowest part`);
  } else {
    facts.push("this engine does not record its frame rate");
  }
  const extra = last.frame_generation;
  if (extra?.made) facts.push(`${Math.round(extra.shown_fps)} FPS shown with frame generation`);
  if (last.gpu) facts.push(`graphics card ${last.gpu.average_percent}% busy`);
  if (last.crashed) facts.push("it stopped with an error");
  $("last-facts").textContent = facts.join(", ") + ".";
  $("trace").replaceChildren(...(rate && rate.timeline.length > 1 ? trace(rate) : []));
}

function trace(rate) {
  const make = (name, attributes) => {
    const element = document.createElementNS("http://www.w3.org/2000/svg", name);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
    return element;
  };
  const rows = rate.timeline;
  const start = rows[0].at_seconds;
  const length = rows.at(-1).at_seconds - start;
  const cap = Math.max(...rows.map((row) => row.average)) > 66 ? 120 : 60;
  const x = (at) => ((at - start) / length * 1000).toFixed(1);
  const y = (fps) => (100 - Math.min(fps / cap, 1) * 100).toFixed(1);
  const points = rows.map((row) => `${x(row.at_seconds)},${y(row.average)}`).join(" ");
  const svg = make("svg", {viewBox: "0 0 1000 100", preserveAspectRatio: "none", role: "img",
    "aria-label": `Frame rate over the session: ${Math.round(rate.average)} FPS on average, ` +
                  `${Math.round(rate.worst_10_seconds)} at worst.`});
  svg.append(make("line", {class: "cap", x1: 0, x2: 1000, y1: 0, y2: 0}),
             make("polygon", {class: "area", points: `0,100 ${points} 1000,100`}),
             make("polyline", {class: "average", points}));
  for (const freeze of rate.worst_freezes) {
    if (freeze.at_seconds < start) continue;
    const at = x(Math.min(freeze.at_seconds, start + length));
    const mark = make("line", {class: "freeze", x1: at, x2: at, y1: 0, y2: 100});
    const label = make("title", {});
    label.textContent = `Froze for ${(freeze.ms / 1000).toFixed(1)} seconds`;
    mark.append(label);
    svg.append(mark);
  }
  const scale = document.createElement("div");
  scale.className = "scale";
  const freezes = rate.freezes ? "Orange lines are freezes." : "";
  for (const text of [`Top line is ${cap} FPS. ${freezes}`, minutes(Math.max(1, Math.round(rows.at(-1).at_seconds / 60)))]) {
    scale.append(Object.assign(document.createElement("span"), {textContent: text}));
  }
  return [svg, scale];
}

function drawShelf() {
  const focused = document.activeElement?.dataset?.id;
  const items = state.games.map((game) => {
    const button = Object.assign(document.createElement("button"), {className: "game", title: game.title});
    button.dataset.id = game.id;
    button.setAttribute("aria-label", game.title);
    button.setAttribute("aria-current", game.id === selected);
    if (game.art.icon) button.append(Object.assign(new Image(), {src: `/art/${game.id}/icon`, alt: ""}));
    else button.textContent = game.title;
    button.onclick = () => { choose(game.id); $("play").focus(); };
    return button;
  });
  const add = Object.assign(document.createElement("button"), {className: "add", textContent: "Add a game", onclick: addGame});
  add.dataset.id = "add";
  items.push(add);
  $("shelf").replaceChildren(...items);
  if (state.skipped.length) {
    $("shelf").append(Object.assign(document.createElement("p"), {className: "problem", textContent: skipped()}));
  }
  if (focused) items.find((item) => item.dataset.id === focused)?.focus();
  $("shelf").querySelector("[aria-current=true]")?.scrollIntoView({block: "nearest", inline: "nearest"});
}

function choose(id) {
  selected = id;
  notice = null;
  draw();
}

// Moving with arrow keys or a controller: the buttons are one row, the games are the row below.
const canFocus = (item) => !item.disabled && item.offsetParent !== null;
const row = (selector) => [...document.querySelectorAll(selector)].filter(canFocus);

function move(direction) {
  const dialog = document.querySelector("dialog[open]");
  const active = document.activeElement;
  const step = direction === "left" || direction === "up" ? -1 : 1;
  if (dialog) {
    const items = [...dialog.querySelectorAll("button, input")].filter(canFocus);
    items[(items.indexOf(active) + step + items.length) % items.length].focus();
    dialog.scrollBy(0, step * 60);
    return;
  }
  const rows = [row("header button"), row(".actions button, #empty button"), row("#shelf button")].filter((items) => items.length);
  const at = rows.findIndex((items) => items.includes(active));
  if (at < 0) return start();
  if (direction === "up" || direction === "down") {
    const next = rows[at + step];
    if (next) (next.find((item) => item.dataset.id === selected) ?? next[0]).focus();
    return;
  }
  const next = rows[at][rows[at].indexOf(active) + step];
  if (!next) return;
  next.focus();
  if (next.classList.contains("game")) choose(next.dataset.id);
}

function start() {
  (row("#play")[0] ?? row(".actions button, #empty button")[0])?.focus();
}

document.addEventListener("keydown", (event) => {
  const direction = {ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down"}[event.key];
  // Inside a dialog the arrow keys keep their usual meaning: they change the chosen option.
  if (!direction || document.querySelector("dialog[open]") || event.altKey || event.ctrlKey) return;
  event.preventDefault();
  move(direction);
});

const held = new Map();
let controller = false;

function readController(now) {
  const pads = navigator.getGamepads().filter((pad) => pad?.connected && pad.mapping === "standard");
  if (controller !== pads.length > 0) {
    controller = pads.length > 0;
    drawHints();
  }
  // While a game is played, the controller belongs to the game.
  const listen = document.hasFocus() && !state?.running;
  const down = (button) => pads.some((pad) => pad.buttons[button]?.pressed);
  const stick = (axis, sign) => pads.some((pad) => pad.axes[axis] * sign > 0.6);
  const inputs = {left: down(14) || stick(0, -1), right: down(15) || stick(0, 1), up: down(12) || stick(1, -1),
                  down: down(13) || stick(1, 1), select: down(0), back: down(1)};
  for (const [name, pressed] of Object.entries(inputs)) {
    if (!pressed) { held.delete(name); continue; }
    const repeats = name !== "select" && name !== "back";
    if (held.has(name) && !(repeats && now > held.get(name))) continue;
    held.set(name, now + (held.has(name) ? 130 : 400));
    if (!listen) continue;
    if (name === "select") document.activeElement === document.body ? start() : document.activeElement.click();
    else if (name === "back") document.querySelector("dialog[open]")?.close("cancel");
    else move(name);
  }
}

function drawHints() {
  $("hints").textContent = controller ? "Move with the D-pad or left stick. Bottom button selects, right button goes back." :
    "Move with the arrow keys. Enter selects, Esc goes back.";
}

function drawClock() {
  $("clock").textContent = new Date().toLocaleTimeString([], {hour: "numeric", minute: "2-digit"});
}

async function addGame() {
  const result = await send("add");
  if (result.id) { selected = result.id; draw(); }
}

const current = () => state.games.find((game) => game.id === selected);

const UPSCALING = {off: "Off", quality: "Quality", balanced: "Balanced", performance: "Performance"};

function choices(name, items, chosen) {
  return items.map(([value, text]) => {
    const label = document.createElement("label");
    label.append(Object.assign(document.createElement("input"), {type: "radio", name, value, checked: value === chosen}), " " + text);
    return label;
  });
}

function openSettings() {
  const game = current();
  const form = $("settings").querySelector("form");
  form.fullscreen.checked = game.options.fullscreen;
  form.extra.checked = game.options.frame_generation;
  $("fps-choice").hidden = !game.high_fps;
  for (const item of form.querySelectorAll("[name=fps]")) item.checked = item.value === String(game.options.fps ?? "");
  $("engine-choice").hidden = game.engine_choices.length < 3;
  $("engines").replaceChildren(...choices("engine", game.engine_choices.map(({value, label}) => [value, label]),
                                          game.options.engine));
  const sizes = Object.entries(game.picture_sizes);
  $("upscaling-choice").hidden = !sizes.length;
  $("upscaling").replaceChildren(...choices("upscaling", sizes.map(([value, size]) => [value, `${UPSCALING[value]}, ${size}`]),
                                            game.options.upscaling ?? game.usual_upscaling));
  const offSharpens = () => { form.sharpening.disabled = form.querySelector("[name=upscaling]:checked")?.value === "off"; };
  form.sharpening.checked = game.options.sharpening;
  $("upscaling").onchange = offSharpens;
  offSharpens();
  $("folder").textContent = `Game folder: ${game.folder}`;
  $("settings").returnValue = "";
  $("settings").showModal();
}

let waitingFor = null; // The button that gets the next key pressed.

function openControls() {
  $("controls-result").textContent = "";
  drawControls();
  $("controls").showModal();
  $("controls").scrollTop = 0;
}

function drawControls() {
  const game = current();
  $("controls-note").textContent = game.controls.length ?
    "Choose a key to change it. F12 takes a screenshot and F11 is full screen, so those stay as they are." :
    "The keys appear here after you have started the game once.";
  $("reset-keys").hidden = !game.keys_changed;
  $("keys").replaceChildren(...game.controls.map(({id, button, keys}) => {
    const line = document.createElement("tr");
    const change = Object.assign(document.createElement("button"), {type: "button",
      textContent: waitingFor === id ? "Press a key" : keys.map(keyName).join(" or ")});
    change.classList.toggle("waiting", waitingFor === id);
    change.setAttribute("aria-label", `${button}: ${keys.map(keyName).join(" or ")}. Change.`);
    change.dataset.key = id;
    change.onclick = () => {
      waitingFor = id;
      $("controls-result").textContent = `Press the new key for ${button}. Esc leaves it as it is.`;
      drawControls();
      $("keys").querySelector(`[data-key="${id}"]`).focus();
    };
    const cell = document.createElement("td");
    cell.append(change);
    line.append(Object.assign(document.createElement("td"), {textContent: button}), cell);
    return line;
  }));
}

document.addEventListener("keydown", async (event) => {
  if (!waitingFor) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  const id = waitingFor;
  if (event.key === "Escape") {
    waitingFor = null;
    $("controls-result").textContent = "";
    drawControls();
    return;
  }
  const key = engineKey(event);
  if (!key) {
    $("controls-result").textContent = "That key cannot be used. Press another one, or Esc.";
    return;
  }
  waitingFor = null;
  const name = current().controls.find((item) => item.id === id).button;
  const result = await send("key", {id: selected, button: id, key});
  const moved = result.id?.moved ?? [];
  $("controls-result").textContent = !result.ok ? result.error : `${name} is now ${keyName(key)}.` +
    moved.map((other) => ` ${other} used that key and is now ` +
      `${current().controls.find((item) => item.button === other).keys.map(keyName).join(" or ")}.`).join("");
  drawControls();
  $("keys").querySelector(`[data-key="${id}"]`)?.focus();
}, true);

const when = (time) => time ? new Date(time).toLocaleString([], {day: "numeric", month: "short", hour: "numeric",
                                                                 minute: "2-digit"}) : "Unknown time";

function openSaves() {
  $("saves-result").textContent = "";
  drawSaves();
  $("saves").showModal();
}

function drawSaves(asked = null) {
  const copies = current().copies;
  $("copies").replaceChildren(...copies.map((copy) => {
    const line = document.createElement("li");
    const restore = Object.assign(document.createElement("button"), {type: "button",
      textContent: asked === copy.name ? "Yes, restore it" : "Restore"});
    restore.classList.toggle("play", asked === copy.name);
    restore.onclick = async () => {
      if (asked !== copy.name) {
        $("saves-result").textContent = `Go back to the saves of ${when(copy.time)}?`;
        drawSaves(copy.name);
        $("copies").querySelector(".play").focus();
        return;
      }
      const result = await send("restore", {id: selected, name: copy.name});
      $("saves-result").textContent = result.ok ? `Restored the saves of ${when(copy.time)}.` : result.error;
      drawSaves();
    };
    line.append(Object.assign(document.createElement("span"), {textContent: when(copy.time)}), restore);
    return line;
  }));
  if (!copies.length) {
    $("copies").replaceChildren(Object.assign(document.createElement("li"),
      {textContent: "There are no copies yet. The first one is made when you press Play."}));
  }
}

function openSessions() {
  $("session-rows").replaceChildren(...current().sessions.toReversed().map((item) => {
    const line = document.createElement("tr");
    const cells = [when(item.started_at), minutes(Math.max(1, Math.round(item.seconds / 60))),
                   item.engine + (item.crashed ? ", stopped with an error" : ""),
                   item.fps ? Math.round(item.fps) : "not recorded",
                   item.shown ? Math.round(item.shown) : "", item.slowest ? Math.round(item.slowest) : "",
                   item.freezes ?? ""];
    line.append(...cells.map((text) => Object.assign(document.createElement("td"), {textContent: text})));
    return line;
  }));
  $("sessions").showModal();
  $("sessions").scrollTop = 0;
}

const ENGINE_NAMES = {ps4: "PS4 engine", ps5: "PS5 engine"};

function drawEngines() {
  const {running, step, result, engines} = state.build;
  $("engines-button").hidden = !Object.keys(engines).length;
  const waiting = Object.keys(engines).some((kind) => engines[kind].built && !engines[kind].current);
  $("engines-button").textContent = running ? "Building the engine" : waiting ? "Engine update ready" : "Engines";
  $("engines-button").classList.toggle("play", waiting && !running);
  const focused = document.activeElement?.dataset?.engine;
  $("engine-rows").replaceChildren(...Object.entries(engines).map(([kind, {built, current: isCurrent}]) => {
    const line = document.createElement("li");
    const text = document.createElement("div");
    const about = Object.assign(document.createElement("small"), {textContent: running === kind ?
      (step ? `Building, step ${step[0]} of ${step[1]}` : "Getting ready to build") :
      !built ? "Not built yet. The first build can take an hour." :
      isCurrent ? "Up to date" : "A newer version is ready to build."});
    text.append(ENGINE_NAMES[kind], about);
    if (running === kind) {
      const bar = document.createElement("progress");
      if (step) Object.assign(bar, {max: step[1], value: step[0]});
      text.append(bar);
    }
    line.append(text);
    if (running === kind || !isCurrent) {
      const button = Object.assign(document.createElement("button"), {type: "button",
        textContent: running === kind ? "Stop" : built ? "Update" : "Build",
        disabled: Boolean(running ? running !== kind : state.running)});
      button.dataset.engine = kind;
      button.onclick = () => send(running === kind ? "stop-build" : "build", {kind});
      line.append(button);
    }
    return line;
  }));
  if (focused) $("engine-rows").querySelector(`[data-engine="${focused}"]`)?.focus();
  $("engine-result").textContent = notice ?? (result ? `${ENGINE_NAMES[result.kind]}: ${result.text}` :
    state.running ? "Close the game before you build. Building needs the whole PC." : "");
  $("engine-result").classList.toggle("problem", Boolean(notice || (result && !result.ok)));
}

$("play").onclick = () => send("play", {id: selected});
$("settings-button").onclick = openSettings;
$("controls-button").onclick = openControls;
$("controls").onclose = () => { waitingFor = null; };
$("reset-keys").onclick = async () => {
  const result = await send("reset-keys", {id: selected});
  waitingFor = null;
  $("controls-result").textContent = result.ok ? "All keys are back to how they were." : result.error;
  drawControls();
};
$("saves-button").onclick = openSaves;
$("sessions-button").onclick = openSessions;
$("engines-button").onclick = () => { $("engine-list").showModal(); };
$("engine-list").onclose = () => { if (state.build.result) send("dismiss"); };
$("screenshots-button").onclick = () => send("open", {id: selected, what: "screenshots"});
$("remove").onclick = () => { $("settings").close(); send("remove", {id: selected}); };
$("settings").onclose = () => {
  if ($("settings").returnValue !== "save") return;
  const form = new FormData($("settings").querySelector("form"));
  send("options", {id: selected, options: {fullscreen: form.has("fullscreen"), frame_generation: form.has("extra"),
                                           fps: Number(form.get("fps")) || null,
                                           engine: form.get("engine") ?? "auto", upscaling: form.get("upscaling"),
                                           sharpening: $("settings").querySelector("[name=sharpening]").checked}});
};
document.querySelector("#empty .add").onclick = addGame;
$("full-screen").onclick = async () => {
  try {
    await (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen());
  } catch { // Browsers may refuse this to a controller press.
    notice = "Press F11 on the keyboard for full screen.";
    draw();
  }
};
document.addEventListener("fullscreenchange", () => {
  $("full-screen").textContent = document.fullscreenElement ? "Exit full screen" : "Full screen";
});
drawHints();
drawClock();
refresh().then(start);
setInterval(refresh, 2000);
setInterval(drawClock, 5000);
setInterval(() => readController(performance.now()), 33);
