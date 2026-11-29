// Printyz web configurator. The server builds the REAL clicker (same engine as the print files);
// this page only collects choices and draws the returned meshes.
import * as THREE from "three";
import { OrbitControls } from "/static/vendor/three/OrbitControls.js";
import { toCreasedNormals } from "/static/vendor/three/BufferGeometryUtils.js";

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const NAMES = {
  modes: { flush: "שטוח צבעוני", raised: "בולט", engraved: "חרוט" },
  keycaps: { standard: "רגיל", low_profile: "נמוך", thocky: "עבה" },
  layouts: { row: "שורה", column: "עמודה", grid: "רשת", wasd: "WASD", arrows: "חצים", custom: "חופשי" },
  textures: { smooth: "חלק", diamond: "יהלומים", ribs: "פסים", fluted: "חריצים", dots: "נקודות", chevron: "זיגזג" },
  sides: { top: "למעלה", bottom: "למטה", right: "ימין", left: "שמאל" },
  shapes: { rounded: "מעוגל", round: "עגול", square: "מרובע" },
};

let cfg = null;
const state = {
  text: "שלום", font: null, mode: "flush", size_pct: 100, keycap: "standard",
  layout: { style: "row", rows: 2, cols: 3 }, texture: "smooth",
  keychain: { enabled: false, side: "top", shape: "rounded" },
  colors: {}, extras: [],
};
let pickedSymbol = null;
const ARROW_GLYPH = { arrow_up: "↑", arrow_down: "↓", arrow_left: "←", arrow_right: "→" };
let lastPreview = null;

// The customer's design is kept for this visit only (sessionStorage, per browser tab): it survives moving
// between pages of the site, but a new visit to the link - or the link sent to someone else - starts fresh. Everything is validated against the shop's current options on load.
const STORE = "printyz.clicker.design.v1";
let currentStep = "text";
function saveDesign() {
  try { sessionStorage.setItem(STORE, JSON.stringify({ ...state, step: currentStep, t: Date.now() })); } catch (e) { /* private mode */ }
}
function loadDesign() {
  try {
    const d = JSON.parse(sessionStorage.getItem(STORE) || "null");
    if (!d || Date.now() - (d.t || 0) > 60 * 24 * 3600 * 1000) return null;   // forget after 60 days
    return d;
  } catch (e) { return null; }
}
function restoreDesign(d) {
  const ok = (v, list) => list.includes(v);
  const hexes = cfg.colors.map((c) => c.hex.toUpperCase());
  if (typeof d.text === "string") state.text = d.text.slice(0, 20);
  if (cfg.fonts.some((f) => f.id === d.font)) state.font = d.font;
  if (ok(d.mode, cfg.modes)) state.mode = d.mode;
  if (ok(d.keycap, cfg.keycaps)) state.keycap = d.keycap;
  if (ok(d.texture, cfg.textures)) state.texture = d.texture;
  if (d.layout && ok(d.layout.style, cfg.layouts)) state.layout = { style: d.layout.style, rows: +d.layout.rows || 2, cols: +d.layout.cols || 3 };
  if (+d.size_pct >= 50 && +d.size_pct <= 100) state.size_pct = +d.size_pct;
  if (d.keychain && cfg.keychain) state.keychain = { enabled: !!d.keychain.enabled, side: d.keychain.side || "top", shape: d.keychain.shape || "rounded" };
  for (const w of ["body", "cap", "legend"]) {
    if (d.colors && hexes.includes(String(d.colors[w]).toUpperCase())) state.colors[w] = d.colors[w];
  }
  const syms = new Set(cfg.symbols.map((s) => s.id));
  if (Array.isArray(d.extras)) state.extras = d.extras.filter((x) => x.kind === "blank" || (x.kind === "symbol" && syms.has(x.value))).slice(0, 10);
  if (typeof d.step === "string") currentStep = d.step;
}

// ------------------------------------------------------------------ helpers
function el(tag, attrs = {}, children = []) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k === "html") e.innerHTML = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const c of [].concat(children)) e.append(c);
  return e;
}

function optionGroup(container, items, current, onPick, render) {
  container.replaceChildren();
  for (const it of items) {
    const b = el("button", { class: "opt", type: "button", "aria-pressed": String(it === current) },
      render ? render(it) : String(it));
    b.addEventListener("click", () => { onPick(it); optionGroup(container, items, it, onPick, render); });
    container.append(b);
  }
}

const DOTS = {};
function dotImage(hex) {
  if (!DOTS[hex]) {
    const cv = document.createElement("canvas"); cv.width = cv.height = 48;
    const g = cv.getContext("2d");
    g.beginPath(); g.arc(24, 24, 22, 0, Math.PI * 2); g.fillStyle = hex; g.fill();
    g.lineWidth = 2; g.strokeStyle = "rgba(0,0,0,.25)"; g.stroke();
    DOTS[hex] = cv.toDataURL("image/png");
  }
  return DOTS[hex];
}

function swatches(container, which) {
  container.replaceChildren();
  for (const c of cfg.colors) {
    // the dot is a small picture: phones' forced "dark mode" recolours CSS and SVG, never photos
    const b = el("button", { class: "swatch", type: "button", "aria-pressed": String(state.colors[which] === c.hex) },
      [el("img", { class: "dot", src: dotImage(c.hex), alt: "", width: "24", height: "24" }), c.name]);
    b.addEventListener("click", () => { state.colors[which] = c.hex; swatches(container, which); update(); });
    container.append(b);
  }
}

// ------------------------------------------------------------------ 3D view
// Matches the desktop studio viewer: same camera angles, a VTK-style "light kit" that moves with the
// camera, Phong shading and crisp edges (normals split at 35 degrees, like split_sharp_edges there).
const canvas = $("#view");
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
const scene = new THREE.Scene();
const persp = new THREE.PerspectiveCamera(30, 1, 1, 5000);
const ortho = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 10000);
let camera = persp;
let controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;

function lightKit(cam) {          // key / fill / two back lights / headlight, in camera space
  const add = (i, x, y, z) => { const l = new THREE.DirectionalLight(0xffffff, i); l.position.set(x, y, z); cam.add(l); };
  add(1.05, 0.45, 0.85, 0.35);    // key: upper right
  add(0.28, -0.6, -0.5, 0.6);     // fill: lower left
  add(0.18, 0.9, 0.1, -0.4);      // back right
  add(0.18, -0.9, 0.1, -0.4);     // back left
  add(0.12, 0, 0, 1);             // headlight
  cam.add(new THREE.AmbientLight(0xffffff, 0.16));
  scene.add(cam);
}
lightKit(persp);
lightKit(ortho);

const model = new THREE.Group();
model.rotation.x = -Math.PI / 2;            // engine is Z-up, three.js is Y-up
scene.add(model);
let framed = false;

function b64(s, Type) {
  const bin = atob(s);
  const buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  return new Type(buf.buffer);
}

function showParts(parts) {
  for (const m of model.children) { m.geometry.dispose(); m.material.dispose(); }
  model.clear();
  for (const p of parts) {
    let g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(b64(p.positions, Float32Array), 3));
    g.setIndex(new THREE.BufferAttribute(b64(p.indices, Uint32Array), 1));
    g = toCreasedNormals(g, (35 * Math.PI) / 180);
    const mat = new THREE.MeshPhongMaterial({ color: p.color, shininess: 20, specular: 0x222222 });
    model.add(new THREE.Mesh(g, mat));
  }
  if (!framed && parts.length) { setView("iso"); framed = true; }
}

// engine (x, y, z) -> three (x, z, -y)
const VIEWS = {
  iso: { dir: [0.45, 0.95, 1.0], up: [0, 1, 0], ortho: false, zoom: 1.05 },   // front-right, from above
  top: { dir: [0, 1, 0], up: [0, 0, -1], ortho: true, zoom: 1.0 },
  side: { dir: [0, 0, 1], up: [0, 1, 0], ortho: true, zoom: 1.0 },
};

function setView(v) {
  const view = VIEWS[v] || VIEWS.iso;
  const box = new THREE.Box3().setFromObject(model);
  if (box.isEmpty()) return;
  const c = box.getCenter(new THREE.Vector3());
  const r = box.getSize(new THREE.Vector3()).length() / 2;
  const next = view.ortho ? ortho : persp;
  if (next !== camera) {
    controls.dispose();
    camera = next;
    controls = new OrbitControls(camera, canvas);
    controls.enableDamping = true;
  }
  const dir = new THREE.Vector3(...view.dir).normalize();
  const d = view.ortho ? r * 4 : (1.2 * r) / Math.sin((persp.fov * Math.PI) / 360) / view.zoom;
  camera.up.set(...view.up);
  camera.position.copy(c.clone().add(dir.multiplyScalar(d)));
  controls.target.copy(c);
  camera.near = d / 100; camera.far = d * 20;
  if (view.ortho) { ortho.userData.half = r / view.zoom; ortho.zoom = 1; }
  resize(true);
  controls.update();
  $$(".views button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === v)));
}

function resize(force) {
  const w = canvas.clientWidth, h = Math.max(1, canvas.clientHeight);
  const pr = renderer.getPixelRatio();
  if (force === true || canvas.width !== Math.floor(w * pr) || canvas.height !== Math.floor(h * pr)) {
    renderer.setSize(w, h, false);
    persp.aspect = w / h;
    persp.updateProjectionMatrix();
    const half = ortho.userData.half || 50, a = w / h;
    const hw = a >= 1 ? half * a : half, hh = a >= 1 ? half : half / a;
    Object.assign(ortho, { left: -hw, right: hw, top: hh, bottom: -hh });
    ortho.updateProjectionMatrix();
  }
}
(function loop() { resize(); controls.update(); renderer.render(scene, camera); requestAnimationFrame(loop); })();
$$(".views button").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));

// ------------------------------------------------------------------ preview requests
let timer = null, seq = 0;
function update() {
  saveDesign();
  clearTimeout(timer);
  timer = setTimeout(requestPreview, 300);
}

async function requestPreview() {
  const my = ++seq;
  $("#busy").classList.add("on");
  try {
    const r = await fetch("/api/preview", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(design()) });
    const data = await r.json();
    if (my !== seq) return;                    // a newer request is on its way
    lastPreview = data;
    showMessages(data.errors, data.warnings);
    if (data.parts.length) showParts(data.parts);
    renderKeys(data.keys || []);
    $("#price").textContent = data.errors.length ? "—" : `₪${data.price}`;
    $("#price-lines").innerHTML = (data.price_lines || []).map(([l, a]) => `<div>${l}: ₪${a}</div>`).join("") +
      `<div><strong>סה״כ: ₪${data.price}</strong></div>`;
  } catch (e) {
    showMessages(["אין חיבור לשרת — נסו שוב."], []);
  } finally {
    if (my === seq) $("#busy").classList.remove("on");
  }
}

function design() {
  return { text: state.text, font: state.font, mode: state.mode, size_pct: state.size_pct, keycap: state.keycap,
    layout: state.layout, texture: state.texture, keychain: state.keychain, colors: state.colors, extras: state.extras };
}

function showMessages(errors, warnings) {
  const box = $("#messages");
  box.replaceChildren(...errors.map((m) => el("div", { class: "msg err" }, m)),
    ...(warnings || []).slice(0, 2).map((m) => el("div", { class: "msg warn" }, m)));
}

function renderKeys(keys) {
  const chips = $("#keychips");
  chips.replaceChildren(...keys.map((k) => el("span", { class: "chip" },
    k.kind === "char" ? k.value : k.kind === "blank" ? "□" : (ARROW_GLYPH[k.value] || "★"))));
  $("#keycount").textContent = `${keys.length} מקשים (מקסימום ${cfg.max_keys}) · ₪${cfg.pricing.per_key} למקש`;
  const ex = $("#extras");
  ex.replaceChildren(...state.extras.map((x, i) => el("button", { class: "chip", type: "button",
    "aria-label": "הסרת מקש נוסף", onclick: () => { state.extras.splice(i, 1); update(); } },
    `${x.kind === "blank" ? "מקש ריק" : (cfg.symbols.find((s) => s.id === x.value) || {}).name} (${NAMES.sides[x.side]}) ✕`)));
}

// ------------------------------------------------------------------ steps
const order = $$(".steps button").map((b) => b.dataset.step);
function go(step) {
  if (!document.querySelector(`.steps button[data-step="${step}"]:not([hidden])`)) step = "text";
  currentStep = step;
  saveDesign();
  $$(".steps button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.step === step)));
  $$(".step").forEach((s) => s.classList.toggle("on", s.dataset.step === step));
  $("#next").textContent = step === "order" ? "שליחת ההזמנה" : "המשך";
  $(".cfg").classList.toggle("ordering", step === "order");
  document.querySelector(`.steps button[data-step="${step}"]`).scrollIntoView({ inline: "center", block: "nearest" });
}
$$(".steps button").forEach((b) => b.addEventListener("click", () => go(b.dataset.step)));
$("#next").addEventListener("click", () => {
  const cur = $(".steps button[aria-selected=true]").dataset.step;
  if (cur === "order") return $("#order-form").requestSubmit();
  let i = order.indexOf(cur) + 1;
  while (i < order.length && document.querySelector(`.steps button[data-step="${order[i]}"]`).hidden) i++;
  go(order[Math.min(i, order.length - 1)]);
});

// ------------------------------------------------------------------ order
$("#order-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  if (!f.reportValidity()) return;
  const btn = $("#submit");
  btn.disabled = true; btn.textContent = "שולח…";
  try {
    const r = await fetch("/api/orders", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ design: design(), customer: { name: f.name.value, email: f.email.value, phone: f.phone.value,
        notes: f.notes.value, marketing: f.marketing.checked, terms: f.terms.checked } }) });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || "שגיאה");
    try { sessionStorage.removeItem(STORE); } catch (e) { /* ignore */ }   // ordered: next design starts fresh
    location.href = data.track_url;
  } catch (e) {
    showMessages([String(e.message || e)], []);
    btn.disabled = false; btn.textContent = "שליחת ההזמנה";
  }
});

// ------------------------------------------------------------------ init
async function init() {
  cfg = await (await fetch("/api/config")).json();
  state.colors = { ...cfg.defaults };
  state.mode = cfg.modes.includes("flush") ? "flush" : cfg.modes[0];
  state.keycap = cfg.keycaps[0];
  state.layout.style = cfg.layouts.includes("row") ? "row" : cfg.layouts[0];
  state.texture = cfg.textures.includes("smooth") ? "smooth" : cfg.textures[0];

  // fonts: each card is drawn in its own font
  const css = cfg.fonts.map((f) => `@font-face{font-family:"pf-${f.id.replace(/[^a-z0-9]/gi, "")}";src:url(/fonts/${encodeURIComponent(f.id)});font-display:swap}`).join("\n");
  document.head.append(el("style", { html: css }));
  state.font = (cfg.fonts.find((f) => f.id === "gf:rubik-700") || cfg.fonts[0] || {}).id;
  const saved = loadDesign();
  if (saved) restoreDesign(saved);
  $("#text").value = state.text;
  $("#size").value = state.size_pct; $("#size-out").textContent = `${state.size_pct}%`;
  // Hebrew text: only fonts that have Hebrew letters
  const usableFonts = () => (/[\u0590-\u05FF]/.test(state.text) ? cfg.fonts.filter((f) => f.hebrew) : cfg.fonts);
  const renderFonts = () => optionGroup($("#fonts"), usableFonts().map((f) => f.id), state.font,
    (id) => { state.font = id; update(); },
    (id) => { const f = cfg.fonts.find((x) => x.id === id);
      return [el("span", { class: "sample", style: `font-family:"pf-${id.replace(/[^a-z0-9]/gi, "")}"` }, state.text || "שלום"),
        el("span", { class: "fname" }, f.family)]; });
  renderFonts();

  optionGroup($("#modes"), cfg.modes, state.mode, (m) => { state.mode = m; update(); }, (m) => NAMES.modes[m] || m);
  $("#modes-box").hidden = cfg.modes.length < 2;          // one style only: nothing to choose
  optionGroup($("#keycaps"), cfg.keycaps, state.keycap, (k) => { state.keycap = k; update(); },
    (k) => [el("img", { src: `/thumbs/keycap_${k}.png`, alt: "" }), NAMES.keycaps[k] || k]);
  const layoutNote = () => {
    const l = state.layout.style;
    $("#grid-size").hidden = l !== "grid";
    const note = l === "arrows" ? "בפריסת חצים המקשים הם ↑ ← ↓ → (הטקסט לא בשימוש)."
      : l === "wasd" ? "בפריסת WASD המקשים הם W A S D (הטקסט לא בשימוש)." : "";
    $("#layout-note").textContent = note; $("#layout-note").hidden = !note;
  };
  optionGroup($("#layouts"), cfg.layouts.filter((l) => l !== "custom"), state.layout.style,
    (l) => { state.layout.style = l; layoutNote(); update(); }, (l) => NAMES.layouts[l] || l);
  optionGroup($("#rows-opts"), [2, 3], Math.min(3, Math.max(2, state.layout.rows)),
    (r) => { state.layout.rows = r; update(); }, (r) => `${r} שורות`);
  layoutNote();
  optionGroup($("#textures"), cfg.textures, state.texture, (t) => { state.texture = t; update(); },
    (t) => [el("img", { src: `/thumbs/texture_${t}.png`, alt: "" }), NAMES.textures[t] || t]);
  ["body", "cap", "legend"].forEach((w) => swatches($(`#c-${w}`), w));

  $("#keychain-box").hidden = !cfg.keychain;
  $("#tab-keychain").hidden = !cfg.keychain;
  const kcPrice = cfg.pricing.keychain_extra ? ` (+₪${cfg.pricing.keychain_extra})` : "";
  optionGroup($("#kc"), ["off", "on"], state.keychain.enabled ? "on" : "off",
    (v) => { state.keychain.enabled = v === "on"; $("#kc-opts").hidden = v !== "on"; update(); },
    (v) => (v === "on" ? `🔑 עם מחזיק מפתחות${kcPrice}` : "בלי מחזיק"));
  $("#kc-opts").hidden = !state.keychain.enabled;
  optionGroup($("#kc-side"), ["top", "bottom", "right", "left"], state.keychain.side,
    (v) => { state.keychain.side = v; update(); }, (v) => NAMES.sides[v]);
  optionGroup($("#kc-shape"), ["rounded", "round", "square"], state.keychain.shape,
    (v) => { state.keychain.shape = v; update(); }, (v) => NAMES.shapes[v]);

  if (!cfg.symbols.length) { $("#tab-symbols").hidden = true; }
  const symBox = $("#symbols");
  for (const s of cfg.symbols) {
    const b = el("button", { class: "opt", type: "button", "aria-pressed": "false", title: s.name, "aria-label": s.name, html: s.svg });
    b.addEventListener("click", () => {
      pickedSymbol = s.id;
      $$("#symbols .opt").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      $("#sym-left").disabled = $("#sym-right").disabled = false;
    });
    symBox.append(b);
  }
  $("#sym-left").addEventListener("click", () => { state.extras.push({ kind: "symbol", value: pickedSymbol, side: "left" }); update(); });
  $("#sym-right").addEventListener("click", () => { state.extras.push({ kind: "symbol", value: pickedSymbol, side: "right" }); update(); });
  $("#blank-left").addEventListener("click", () => { state.extras.push({ kind: "blank", side: "left" }); update(); });
  $("#blank-right").addEventListener("click", () => { state.extras.push({ kind: "blank", side: "right" }); update(); });

  $("#text").addEventListener("input", (e) => {
    state.text = e.target.value;
    const ok = usableFonts();
    if (!ok.some((f) => f.id === state.font) && ok.length) state.font = ok[0].id;   // e.g. Hebrew typed into an English-only font
    renderFonts(); update();
  });
  $("#size").addEventListener("input", (e) => { state.size_pct = +e.target.value; $("#size-out").textContent = `${e.target.value}%`; update(); });
  $("#reset-design").addEventListener("click", () => {
    if (!confirm("להתחיל עיצוב חדש? העיצוב הנוכחי יימחק.")) return;
    try { sessionStorage.removeItem(STORE); } catch (e) { /* ignore */ }
    location.reload();
  });
  go(currentStep);
  update();
}
init();
