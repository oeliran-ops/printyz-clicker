// Printyz web configurator. The server builds the REAL clicker (same engine as the print files);
// this page only collects choices and draws the returned meshes.
import { $, $$, el, optionGroup, dotImage, loadConfig } from "pz-ui";
import { createViewer } from "pz-viewer";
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
  keychain: { enabled: false, side: "top", shape: "rounded", offset: 0 },
  colors: {}, extras: [],
};
let pickedSymbol = null;
const ARROW_GLYPH = { arrow_up: "↑", arrow_down: "↓", arrow_left: "←", arrow_right: "→" };
let lastPreview = null;

// The customer's design is kept for this visit only (sessionStorage, per browser tab): it survives moving
// between pages of the site, but a new visit to the link - or the link sent to someone else - starts fresh. Everything is validated against the shop's current options on load.
const STORE = "printyz.clicker.design.v1";
let currentStep = "text";
// The design is kept in localStorage (it survives the phone browser recreating the tab - e.g. when the
// phone switches between day and night mode) and in sessionStorage; the newest copy wins.
function keep(key, text) {
  for (const st of [() => localStorage, () => sessionStorage]) { try { st().setItem(key, text); } catch (e) { /* full / private */ } }
}
function recall(key) {
  let best = null;
  for (const st of [() => localStorage, () => sessionStorage]) {
    try { const d = JSON.parse(st().getItem(key) || "null"); if (d && (!best || (d.t || 0) > (best.t || 0))) best = d; } catch (e) { /* ignore */ }
  }
  return best;
}
function forget(key) {
  for (const st of [() => localStorage, () => sessionStorage]) { try { st().removeItem(key); } catch (e) { /* ignore */ } }
}
document.addEventListener("visibilitychange", () => { if (document.hidden) saveDesign(); });
window.addEventListener("pagehide", () => saveDesign());
let resetting = false;                            // "new design": nothing may save the old one again
function saveDesign() {
  if (resetting) return;
  keep(STORE, JSON.stringify({ ...state, step: currentStep, t: Date.now() }));
}
function loadDesign() {
  try {
    const d = recall(STORE);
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
  if (d.keychain && cfg.keychain) state.keychain = { enabled: !!d.keychain.enabled, side: d.keychain.side || "top", shape: d.keychain.shape || "rounded",
    offset: Number.isFinite(+d.keychain.offset) ? Math.max(-40, Math.min(40, +d.keychain.offset)) : 0 };
  for (const w of ["body", "cap", "legend"]) {
    if (d.colors && hexes.includes(String(d.colors[w]).toUpperCase())) state.colors[w] = d.colors[w];
  }
  const syms = new Set(cfg.symbols.map((s) => s.id));
  if (Array.isArray(d.extras)) state.extras = d.extras.filter((x) => x.kind === "blank" || (x.kind === "symbol" && syms.has(x.value))).slice(0, 10);
  if (typeof d.step === "string") currentStep = d.step;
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
const viewer = createViewer($("#view"), $$(".views button"));
const showParts = viewer.showParts;

// ------------------------------------------------------------------ preview requests
let timer = null, seq = 0;
function update() {
  remember();
  saveDesign();
  clearTimeout(timer);
  timer = setTimeout(requestPreview, 300);
}

// ------------------------------------------------------------------ undo: one step back per change
// The steps are kept for this visit (sessionStorage); undo puts the previous design back and redraws
// the page from it.
const UNDO = "printyz.clicker.undo.v1", REDO = "printyz.clicker.redo.v1";
let committed = null, lastPush = 0;
function stack(key) { try { return JSON.parse(sessionStorage.getItem(key) || "[]"); } catch (e) { return []; } }
function setStack(key, st) { try { sessionStorage.setItem(key, JSON.stringify(st.slice(-60))); } catch (e) { /* full */ } }
function undoStack() { return stack(UNDO); }
function undoButtons() {
  $("#undo").disabled = !stack(UNDO).length;
  $("#redo").disabled = !stack(REDO).length;
}
function remember() {
  const now = JSON.stringify(state);
  if (committed !== null && now !== committed) {
    const st = undoStack();
    if (Date.now() - lastPush > 900 || !st.length) st.push(committed);   // typing = one step
    lastPush = Date.now();
    setStack(UNDO, st);
    setStack(REDO, []);                              // a new change: what was undone is gone
  }
  committed = now;
  undoButtons();
}
function travel(fromKey, toKey, note) {             // undo: UNDO -> REDO; redo: the other way
  const from = stack(fromKey);
  if (!from.length) return;
  const to = stack(toKey);
  to.push(JSON.stringify(state));
  const prev = JSON.parse(from.pop());
  setStack(fromKey, from); setStack(toKey, to);
  Object.assign(state, prev, { colors: { ...prev.colors }, keychain: { ...prev.keychain },
    layout: { ...prev.layout }, extras: [...(prev.extras || [])] });
  committed = JSON.stringify(state); lastPush = 0;
  undoButtons();
  renderControls();
  saveDesign();
  clearTimeout(timer); requestPreview();
  toast(note);
}
$("#undo").addEventListener("click", () => travel(UNDO, REDO, "↶ השינוי האחרון בוטל"));
$("#redo").addEventListener("click", () => travel(REDO, UNDO, "↷ השינוי הוחזר"));
function toast(text) {
  const t = $("#toast");
  if (!t) return;
  t.textContent = text; t.classList.add("on");
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.classList.remove("on"), 1600);
}

// One request at a time: while the server is building, further changes only mark the design dirty, and
// the latest design is sent once the build is done - no queue of stale builds while the customer types.
let inFlight = false, dirty = false;
const previewCache = new Map();                   // design -> server answer, the last few
async function requestPreview() {
  if (inFlight) { dirty = true; return; }
  inFlight = true; dirty = false;
  const my = ++seq;
  $("#busy").classList.add("on");
  try {
    const body = JSON.stringify(design());
    let data = previewCache.get(body);                  // undo / going back: shown at once
    if (!data) {
      const r = await fetch("/api/preview", { method: "POST", headers: { "Content-Type": "application/json" }, body });
      data = await r.json();
      if (r.ok && !data.errors.length) {
        previewCache.set(body, data);
        if (previewCache.size > 16) previewCache.delete(previewCache.keys().next().value);
      }
    }
    if (my !== seq || dirty) return;          // a newer design is waiting: skip drawing this one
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
    inFlight = false;
    if (dirty) requestPreview();
    else if (my === seq) $("#busy").classList.remove("on");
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
  if (!sending) $("#next").textContent = step === "order" ? "שליחת ההזמנה" : "המשך";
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
// both "send" buttons act together: one order, however many clicks
let sending = false;
function setSending(on) {
  sending = on;
  for (const b of [$("#submit"), $("#next")]) {
    b.disabled = on;
    b.textContent = on ? "שולח…" : (b.id === "next" && currentStep !== "order" ? "המשך" : "שליחת ההזמנה");
  }
}
$("#order-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (sending) return;
  const f = ev.target;
  if (!f.reportValidity()) return;
  setSending(true);
  $("#order-msg").replaceChildren();
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), 180000);     // never "sending…" forever
  try {
    const r = await fetch("/api/orders", { method: "POST", signal: stop.signal, headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ design: design(), customer: { name: f.name.value, email: f.email.value, phone: f.phone.value,
        notes: f.notes.value, marketing: f.marketing.checked, terms: f.terms.checked } }) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.detail || "השרת לא הצליח לקבל את ההזמנה כרגע. נסו שוב בעוד דקה.");
    try { forget(STORE); sessionStorage.removeItem(UNDO); } catch (e) { /* ignore */ }
    location.href = data.track_url;                                 // ordered: next design starts fresh
  } catch (e) {
    const msg = e.name === "AbortError" ? "השליחה לקחה יותר מדי זמן ולא הושלמה. נסו שוב."
      : (e instanceof TypeError ? "אין חיבור לשרת. בדקו את החיבור לאינטרנט ונסו שוב." : String(e.message || e));
    showMessages([msg], []);
    $("#order-msg").replaceChildren(el("div", { class: "msg err" }, "ההזמנה לא נשלחה: " + msg));
    $("#order-msg").scrollIntoView({ block: "center", behavior: "smooth" });
    setSending(false);
  } finally {
    clearTimeout(timer);
  }
});

// keychain fine position: along its side, 0 = the middle
function kcOffsetUI() {
  const along = state.keychain.side === "left" || state.keychain.side === "right";
  $("#kcoff-label").textContent = along ? "הזזה למעלה / למטה" : "הזזה ימינה / שמאלה";
  $("#kcoff").value = $("#kcoff-n").value = state.keychain.offset || 0;
}
for (const id of ["#kcoff", "#kcoff-n"]) {
  $(id).addEventListener(id === "#kcoff" ? "input" : "change", (e) => {
    const v = Math.max(-40, Math.min(40, +e.target.value));
    if (!Number.isFinite(v)) return;
    state.keychain.offset = v; kcOffsetUI(); update();
  });
}

// ------------------------------------------------------------------ init
// every control drawn from `state` (at the start and after undo)
let usableFonts = () => [], renderFonts = () => {};
function renderControls() {
  $("#text").value = state.text;
  $("#size").value = state.size_pct; $("#size-out").textContent = `${state.size_pct}%`;
  // Hebrew text: only fonts that have Hebrew letters
  usableFonts = () => cfg.fonts.filter((f) => (!/[\u0590-\u05FF]/.test(state.text) || f.hebrew)
    && (!/[A-Za-z]/.test(state.text) || f.latin !== false));
  renderFonts = () => optionGroup($("#fonts"), usableFonts().map((f) => f.id), state.font,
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
    (v) => { state.keychain.side = v; state.keychain.offset = 0; kcOffsetUI(); update(); }, (v) => NAMES.sides[v]);
  kcOffsetUI();
  optionGroup($("#kc-shape"), ["rounded", "round", "square"], state.keychain.shape,
    (v) => { state.keychain.shape = v; update(); }, (v) => NAMES.shapes[v]);

}

async function init() {
  cfg = await loadConfig("/api/config");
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
  renderControls();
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
    resetting = true;                                // leaving the page must not save it again
    try { forget(STORE); sessionStorage.removeItem(UNDO); sessionStorage.removeItem(REDO); } catch (e) { /* ignore */ }
    location.reload();
  });
  committed = JSON.stringify(state);
  undoButtons();
  go(currentStep);
  update();
}
init();
