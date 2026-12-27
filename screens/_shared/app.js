// Shared by the system app screens: the bridge, and number/date formatting in the user's
// language and timezone.
const $ = (id) => document.getElementById(id);

// Resolve the QWebChannel object called `name`, then run `onState` with every state it pushes.
function connectBridge(name, onState) {
  return new Promise((resolve) => {
    new QWebChannel(qt.webChannelTransport, async (channel) => {
      const bridge = channel.objects[name];
      bridge.stateChanged.connect((json) => onState(JSON.parse(json)));
      onState(JSON.parse(await ask(bridge, "state")));
      resolve(bridge);
    });
  });
}

// Slots return through a callback; wrap them so the rest reads top to bottom.
const ask = (bridge, method, ...args) => new Promise((resolve) => bridge[method](...args, resolve));
const askJson = async (bridge, method, ...args) => JSON.parse(await ask(bridge, method, ...args));

const locale = (state) => (state.language === "bn" ? "bn-BD" : "en-GB");

function formatDate(iso, state) {
  if (!iso) return null;
  return new Intl.DateTimeFormat(locale(state), {
    timeZone: state.timezone, year: "numeric", month: "short", day: "numeric",
    hour: "2-digit", minute: "2-digit",
  }).format(new Date(iso));
}

function formatBytes(n, state) {
  if (n === null || n === undefined) return "—";
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let value = n, i = 0;
  while (value >= 1024 && i < units.length - 1) { value /= 1024; i++; }
  const text = new Intl.NumberFormat(locale(state), { maximumFractionDigits: i === 0 ? 0 : 1 }).format(value);
  return `${text} ${units[i]}`;
}

// Build an element; strings become text nodes, never HTML.
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node[key] = value;
    else if (key === "dataset") Object.assign(node.dataset, value);
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

// An icon from the shell's one set (window.BLU_ICONS, put there by the shell: bluaos/icons.py), as an
// inline <svg>. Never a font glyph, so it looks the same whatever fonts the machine has.
function icon(name, options = {}) {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "icon" + (options.filled ? " filled" : "") + (options.class ? " " + options.class : ""));
  svg.setAttribute("aria-hidden", "true");
  svg.dataset.icon = name;
  const path = document.createElementNS(NS, "path");
  path.setAttribute("d", (window.BLU_ICONS || {})[name] || "");
  svg.append(path);
  return svg;
}

// One of the shell's drawn icons (window.BLU_ART: the apps, power, and the six in the status area), in
// its own colours, `size` px square. `on: false` draws it quiet, for a thing that is switched off.
// In the new design these are the design's Lucide icons, in the accent's soft blue, in a disc.
const ART_ICONS = { wifi: "wifi", wired: "wired", bluetooth: "bluetooth", sound: "sound", microphone: "voice",
  "microphone-muted": "mic-off", "microphone-none": "mic-off", airplane: "airplane", brightness: "brightness",
  cellular: "cellular", screens: "display", files: "folder", settings: "settings", control_panel: "system",
  task_manager: "processes", library: "grid", browser: "globe", notifications: "bell", power: "power" };
function art(name, size = 24, on = true) {
  const box = el("span", { class: "art" + (on ? "" : " off"), style: `width:${size}px;height:${size}px` });
  box.dataset.art = name;
  box.append(icon(ART_ICONS[name] || name));
  return box;
}

// Put an icon and words (either may be left out) on something that already exists: a button, a heading.
function setFace(node, iconName, text = "", options = {}) {
  node.replaceChildren(...[iconName ? icon(iconName, options) : null, text ? document.createTextNode(text) : null]
    .filter(Boolean));
}

// "Nothing here", said on purpose: a picture and the words, in the middle of where the things would be.
function emptyState(text, iconName = "inbox", props = {}) {
  return el("div", { ...props, class: "empty" + (props.class ? " " + props.class : "") },
    el("span", { class: "empty-icon" }, icon(iconName)), el("span", { class: "empty-text" }, text));
}

// A badge with a mark in front of its words: fine (a tick), wrong (a warning), or just the words.
function mark(text, kind = "") {
  return el("span", { class: "badge" + (kind === "bad" ? " danger" : kind === "good" ? " good" : "") },
    kind === "bad" ? icon("warning") : kind === "good" ? icon("check") : null, text);
}

// "Needs attention: 2", with its warning sign.
function setAttention(node, text, on) {
  setFace(node, "warning", text);
  node.classList.toggle("on", on);
}

// Screens that poll re-read their snapshot every few seconds. Rebuilding the page each time would
// restart every hover and transition under the pointer, so only do it when something changed.
function changed(before, after) {
  return JSON.stringify(before) !== JSON.stringify(after);
}

// An action on a table's row: an icon and its word. In a narrow window the word gives way and the
// icon carries it (the tooltip still says it).
function actionButton(name, iconName, label, onclick) {
  return el("button", { dataset: { action: name }, title: label, onclick }, icon(iconName), el("span", { class: "words" }, label));
}
