// Shape clicker configurator. The server builds the REAL clicker (same engine as the print files);
// this page only collects choices and draws the returned meshes.
import { $, $$, el, optionGroup, swatchRow, dotImage, loadConfig } from "pz-ui";
import { createViewer } from "pz-viewer";

const KINDS = { icon: "אייקון", icon_text: "אייקון + טקסט", text: "טקסט", image: "תמונה", svg: "SVG / לוגו", none: "ללא" };
const KIND_ICONS = {        // small line icons next to each option
  icon: '<circle cx="12" cy="12" r="9"/><path d="M8.5 14.5s1.3 1.8 3.5 1.8 3.5-1.8 3.5-1.8M9 9.5h.01M15 9.5h.01"/>',
  icon_text: '<path d="m7 3 1.6 3.3 3.6.5-2.6 2.5.6 3.6L7 11.2 3.8 12.9l.6-3.6L1.8 6.8l3.6-.5Z"/><path d="M14 9h8M18 9v12M15.5 21h5"/>',
  text: '<path d="M4 7V5h16v2M12 5v14M9 19h6"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="m21 16-5-5-9 9"/>',
  svg: '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9Z"/><path d="M12 12 20 7.5M12 12v9M12 12 4 7.5"/>',
  none: '<circle cx="12" cy="12" r="9"/><path d="M5.6 5.6 18.4 18.4"/>',
};
const SIDES = { top: "למעלה", bottom: "למטה", right: "ימין", left: "שמאל" };
const OUTLINE_NAME = "צורה מותאמת אישית";
const STORE = "printyz.shape.design.v2";

let cfg = null;
const state = {
  shape: "heart", size: 70, content: "icon", icon: "heart", lines: ["שם"], font: null,
  svg: "", svgName: "", svgSource: "", layerColors: [], colorCount: 0, detected: 0, imageId: "",
  text_scale: 60, lineColors: [], textLayout: "below",
  scale_pct: 100, rotation: 0, offset_x: 0, offset_y: 0,
  colors: {}, keychain: { enabled: true, side: "top" }, kcOffset: 0, iconCat: null, bottomText: "",
};
let currentStep = "shape";
const view = { exploded: false, show_switch: false, cut: false };

// ------------------------------------------------------------------ memory (this visit only)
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
    return d && Date.now() - (d.t || 0) < 60 * 24 * 3600 * 1000 ? d : null;
  } catch (e) { return null; }
}
function restoreDesign(d) {                      // everything checked against the shop's current options
  const hexes = cfg.colors.map((c) => c.hex.toUpperCase());
  const okHex = (h) => hexes.includes(String(h).toUpperCase());
  if (d.shape === "outline" || cfg.shapes.some((s) => s.id === d.shape)) state.shape = d.shape;
  if (+d.size >= cfg.min_size && +d.size <= cfg.max_size) state.size = +d.size;
  if (KINDS[d.content]) state.content = d.content;
  if (cfg.icons.some((i) => i.id === d.icon)) state.icon = d.icon;
  if (Array.isArray(d.lines)) state.lines = d.lines.map((x) => String(x).slice(0, 20)).slice(0, 3);
  if (!state.lines.length) state.lines = [""];
  if (cfg.fonts.some((f) => f.id === d.font)) state.font = d.font;
  if (typeof d.svg === "string" && d.svg.length < 800000) {
    state.svg = d.svg; state.svgName = String(d.svgName || ""); state.svgSource = d.svgSource === "image" ? "image" : "svg";
  }
  state.layerColors = Array.isArray(d.layerColors) ? d.layerColors.filter(okHex).slice(0, 4) : [];
  state.colorCount = Math.max(0, Math.min(4, Math.round(+d.colorCount) || 0));
  state.detected = Math.max(0, Math.min(4, Math.round(+d.detected) || 0));
  if (typeof d.imageId === "string") state.imageId = d.imageId.replace(/[^0-9a-f]/g, "").slice(0, 24);
  if (Number.isFinite(+d.text_scale)) state.text_scale = Math.max(30, Math.min(120, +d.text_scale));
  state.textLayout = d.textLayout === "around" ? "around" : "below";
  state.lineColors = Array.isArray(d.lineColors) ? d.lineColors.map((h) => (okHex(h) ? h : "")).slice(0, 3) : [];
  for (const k of ["scale_pct", "rotation", "offset_x", "offset_y"]) if (Number.isFinite(+d[k])) state[k] = +d[k];
  state.scale_pct = Math.max(20, Math.min(100, state.scale_pct));
  for (const w of ["plate", "content", "body", "bottom"]) if (d.colors && okHex(d.colors[w])) state.colors[w] = d.colors[w];
  if (d.colors && d.colors.plate === "auto") state.colors.plate = "auto";
  if (typeof d.bottomText === "string") state.bottomText = d.bottomText.slice(0, 40);
  if (d.keychain) state.keychain = { enabled: d.keychain.enabled !== false, side: SIDES[d.keychain.side] ? d.keychain.side : "top" };
  if (Number.isFinite(+d.kcOffset)) state.kcOffset = Math.max(-20, Math.min(20, +d.kcOffset));
  if (typeof d.iconCat === "string") state.iconCat = d.iconCat;
}

// ------------------------------------------------------------------ undo / redo: one step per change
const history = [], future = [];
let committed = null, lastPush = 0;
function snapshot() { const { iconCat, ...rest } = state; return JSON.stringify(rest); }
function undoButtons() {
  $("#undo").disabled = !history.length;
  $("#redo").disabled = !future.length;
}
function remember() {
  const now = snapshot();
  if (committed !== null && now !== committed) {
    // typing in a text box makes one step, not one per letter
    if (Date.now() - lastPush > 900 || !history.length) history.push(committed);
    lastPush = Date.now();
    if (history.length > 60) history.shift();
    future.length = 0;                               // a new change: what was undone is gone
  }
  committed = now;
  undoButtons();
}
function travel(from, to, note) {                   // undo: history -> future; redo: the other way
  if (!from.length) return;
  to.push(snapshot());
  const prev = JSON.parse(from.pop());
  for (const k of Object.keys(state)) if (k !== "iconCat" && !(k in prev)) delete state[k];
  Object.assign(state, prev, { colors: { ...prev.colors }, keychain: { ...prev.keychain } });
  committed = snapshot(); lastPush = 0;
  undoButtons();
  renderAll();
  update(true, false);
  toast(note);
}
$("#undo").addEventListener("click", () => travel(history, future, "↶ השינוי האחרון בוטל"));
$("#redo").addEventListener("click", () => travel(future, history, "↷ השינוי הוחזר"));

// ------------------------------------------------------------------ 3D view
const viewer = createViewer($("#view"), $$(".views button"));
function toggle(id, key, apply) {
  const b = $(id);
  b.addEventListener("click", () => {
    view[key] = !view[key];
    b.setAttribute("aria-pressed", String(view[key]));
    apply();
  });
}
toggle("#opt-explode", "exploded", () => viewer.set({ exploded: view.exploded }));
toggle("#opt-cut", "cut", () => viewer.set({ cut: view.cut }));
toggle("#opt-switch", "show_switch", () => update(true, false));     // the switch model comes from the server

// ------------------------------------------------------------------ preview
let timer = null, seq = 0;
let notes = [];                                    // about the last upload; kept until the next change
function update(now, record = true) {
  if (record) { remember(); notes = []; showMessages([], []); }
  saveDesign();
  if (lastRoles.length) viewer.recolor(partColours());
  clearTimeout(timer);
  timer = setTimeout(requestPreview, now === true ? 0 : 300);
}

function contentKind() {
  return { icon_text: "icon", image: "svg", svg: "svg" }[state.content] || state.content;
}
function design() {
  return { shape: state.shape, size: state.size, content: contentKind(), with_text: state.content === "icon_text",
    icon: state.icon, text: state.lines.join("\n"), font: state.font,
    svg: contentKind() === "svg" ? state.svg : "", layer_colors: state.layerColors, color_count: state.colorCount,
    text_scale: state.text_scale, line_colors: state.lineColors, text_layout: state.textLayout,
    svg_source: contentKind() === "svg" ? state.content : "",
    scale_pct: state.scale_pct, rotation: state.rotation, offset_x: state.offset_x, offset_y: state.offset_y,
    colors: state.colors, keychain: { ...state.keychain, offset: state.kcOffset }, show_switch: view.show_switch,
    bottom_text: cfg.features && cfg.features.bottom_text ? state.bottomText : "" };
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
      const r = await fetch("/api/shape/preview", { method: "POST", headers: { "Content-Type": "application/json" }, body });
      data = await r.json();
      if (r.ok && !data.errors.length) {
        previewCache.set(body, data);
        if (previewCache.size > 16) previewCache.delete(previewCache.keys().next().value);
      }
    }
    if (my !== seq || dirty) return;          // a newer design is waiting: skip drawing this one
    showMessages(data.errors, [...notes, ...(data.warnings || [])]);
    if (data.plate_color) { autoPlate = data.plate_color; renderPlate(); }
    if (data.parts.length) { viewer.showParts(data.parts); lastRoles = data.parts.map((x) => x.role); }
    if (data.size && data.size !== state.size) {        // the server raised it to what the design needs
      setSize(data.size); committed = snapshot(); saveDesign();
    }
    if (data.scale_pct && Math.abs(data.scale_pct - state.scale_pct) > 0.5) {   // the most that fits the shape
      state.scale_pct = Math.round(data.scale_pct); sliders.scale && sliders.scale(); committed = snapshot(); saveDesign();
    }
    if (contentKind() === "svg" && (data.layer_colors || []).length && state.layerColors.length !== data.layer_colors.length) {
      state.layerColors = data.layer_colors.slice(); committed = snapshot(); renderLayerColors(); saveDesign();
    }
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

function showMessages(errors, warnings) {
  $("#messages").replaceChildren(...errors.map((m) => el("div", { class: "msg err" }, m)),
    ...(warnings || []).slice(0, 3).map((m) => el("div", { class: "msg warn" }, m)));
}

// ------------------------------------------------------------------ controls
const sliders = {};
function slider(id, key, after) {
  const r = $(`#${id}`), n = $(`#${id}-n`);
  const set = (v, from) => {
    v = Math.min(+r.max, Math.max(+r.min, +v));
    if (!Number.isFinite(v)) return;
    const prev = state[key];
    state[key] = v;
    if (from !== r) r.value = v;
    if (from !== n) n.value = v;
    if (after) after(v, prev);
    update();
  };
  r.value = n.value = state[key];
  r.addEventListener("input", () => set(r.value, r));
  n.addEventListener("change", () => set(n.value, n));
  sliders[id] = () => { r.value = n.value = state[key]; };
}

function renderShapes() {
  const box = $("#shape-cats");
  box.replaceChildren();
  const custom = { id: "outline", name: OUTLINE_NAME,
    svg: '<svg viewBox="0 0 24 24" fill="none" stroke="#2B2F36" stroke-width="1.6" stroke-dasharray="2.5 2"><path d="M4 8h16v8H4z"/><path d="M7 11h2M11 11h6M7 13.5h8" stroke-dasharray="none"/></svg>' };
  const groups = Object.entries(cfg.shape_categories).map(([cid, name]) => ({ name, items: cfg.shapes.filter((s) => s.category === cid) }));
  groups[0].items = [custom, ...groups[0].items];
  for (const g of groups) {
    const grid = el("div", { class: "opts shapes" });
    for (const s of g.items) {
      const b = el("button", { class: "opt", type: "button", "aria-pressed": String(s.id === state.shape), title: s.name },
        [el("span", { html: s.svg }), s.name]);
      b.addEventListener("click", () => {
        state.shape = s.id;
        if (s.id === "outline" && (state.content === "none" || state.content === "icon")) state.content = "text";
        renderShapes(); renderKinds(); renderContent(); outlineMode(); applyMinSize(); update();
      });
      grid.append(b);
    }
    box.append(el("h3", { class: "sub" }, g.name), grid);
    if (g === groups[0]) {
      box.append(el("p", { class: "shape-hint" }, `"${OUTLINE_NAME}": הקליקר מקבל את הצורה של הטקסט או הציור עצמם.`));
    }
  }
}

function outlineMode() {
  const ol = state.shape === "outline";
  $("#move-box").hidden = ol;
  $("#outline-note").hidden = !ol;
  $("#outline-text").hidden = !(ol && (state.content === "text" || state.content === "icon_text"));
  $("#scale-box").hidden = ol || state.content === "none";
  $("#outline-size-note").hidden = !(ol && state.content !== "none");
}

// every shape has a minimum size that holds the switch (the server enforces the same rule)
function minSize() {
  const s = cfg.shapes.find((x) => x.id === state.shape);
  return s ? Math.max(cfg.min_size, s.full) : cfg.min_size;
}
function applyMinSize() {
  const lo = minSize();
  $("#size").min = $("#size-n").min = lo;
  if (state.size < lo) state.size = lo;
  sliders.size && sliders.size();
  renderBands();
}
function setSize(v) { state.size = v; sliders.size && sliders.size(); renderBands(); }
function baseNote() {
  const s = cfg.shapes.find((x) => x.id === state.shape);
  $("#base-note").textContent = s && minSize() > cfg.min_size
    ? `ה${s.name} מתחיל מ־${minSize()} מ״מ, כדי שהמתג ייכנס בתוכו.`
    : s ? "" : `ב"${OUTLINE_NAME}" הגודל הוא הצלע הארוכה של הקליקר. הוא גדל אוטומטית אם הכיתוב צריך יותר מקום.`;
}
function renderBands() {
  baseNote();
  const min = minSize();
  let lo = cfg.min_size;
  const rows = [];
  for (const [top, price] of cfg.bands) {
    const from = Math.max(lo, min);
    lo = top + 1;
    if (top < min) continue;                       // sizes this shape cannot have: not shown at all
    const on = state.size >= from && state.size <= top;
    rows.push(el("button", { type: "button", "aria-pressed": String(on), onclick: () => { setSize(from); update(); } },
      [el("span", {}, from === top ? `${top} מ״מ` : `${from}–${top} מ״מ`), el("span", {}, `₪${price}`)]));
  }
  $("#bands").replaceChildren(...rows);
}

function renderKinds() {
  const kinds = Object.keys(KINDS).filter((k) => !k.startsWith("icon") || cfg.icons.length);
  optionGroup($("#content-kind"), kinds, state.content, (k) => {
    state.content = k;
    if ((k === "image" || k === "svg") && state.svgSource !== k) { state.svg = ""; state.svgName = ""; state.layerColors = []; }
    renderContent(); outlineMode(); renderLayerColors(); update();
  }, (k) => {
    const box = el("span", { class: "kind", html: `<svg viewBox="0 0 24 24" aria-hidden="true">${KIND_ICONS[k]}</svg>` });
    box.append(el("span", {}, KINDS[k]));
    return box;
  });
}
function renderContent() {
  const c = state.content;
  $("#c-icon").hidden = !(c === "icon" || c === "icon_text");
  $("#c-text").hidden = !(c === "text" || c === "icon_text");
  $("#c-image").hidden = c !== "image";
  $("#c-svg").hidden = c !== "svg";
  $("#text-scale-box").hidden = c !== "icon_text";
  const what = { icon: "גודל האייקון", icon_text: "גודל האייקון", text: "גודל הכיתוב", image: "גודל הציור", svg: "גודל הלוגו" }[c];
  if (what) $("#scale").closest("label").querySelector("span").textContent = what;
  optionGroup($("#text-layout"), ["below", "around"], state.textLayout,
    (v) => { state.textLayout = v; update(); }, (v) => (v === "below" ? "מתחת לאייקון" : "מסביב לאייקון (עגול)"));
  $("#c-none").hidden = c !== "none";
  $("#img-name").textContent = c === "image" && state.svgName ? `תמונה: ${state.svgName}` : "";
  $("#svg-name").textContent = c === "svg" && state.svgName ? `קובץ: ${state.svgName}` : "";
  // the traced picture as it will print: shown for the picture in the design (after undo / redo too)
  const pv = c === "image" ? previews.get(state.svg) : null;
  if (pv) $("#img-preview").src = pv;
  $("#img-preview").hidden = !pv;
  $("#tab-font").hidden = !(c === "text" || c === "icon_text");
  $("#pos-box").hidden = c === "none";
}

function renderIcons() {
  const cats = cfg.icon_categories;
  if (!cats.some((c) => c.id === state.iconCat)) {
    state.iconCat = (cats.find((c) => c.icons.includes(state.icon)) || cats[0] || {}).id;
  }
  $("#icon-cats").replaceChildren(...cats.map((c) => el("button", { class: "chip", type: "button",
    "aria-pressed": String(c.id === state.iconCat), onclick: () => { state.iconCat = c.id; renderIcons(); } }, c.name)));
  const byId = Object.fromEntries(cfg.icons.map((i) => [i.id, i]));
  const cat = cats.find((c) => c.id === state.iconCat) || { icons: [] };
  $("#icons").replaceChildren(...cat.icons.filter((id) => byId[id]).map((id) => {
    const i = byId[id];
    return el("button", { class: "opt", type: "button", "aria-pressed": String(id === state.icon), title: i.name,
      "aria-label": i.name, html: i.svg, onclick: () => { state.icon = id; renderIcons(); update(); } });
  }));
}

const fontClass = (id) => `pf-${id.replace(/[^a-z0-9]/gi, "")}`;
const hebrew = () => /[֐-׿]/.test(state.lines.join(""));
function usableFonts() {                 // only fonts that have every letter typed (Hebrew / English)
  const latin = /[A-Za-z]/.test(state.lines.join(""));
  return cfg.fonts.filter((f) => (!hebrew() || f.hebrew) && (!latin || f.latin !== false));
}
function renderFonts() {
  const usable = usableFonts();
  if (!usable.some((f) => f.id === state.font) && usable.length) state.font = usable[0].id;
  optionGroup($("#fonts"), usable.map((f) => f.id), state.font, (id) => { state.font = id; renderFonts(); update(); },
    (id) => [el("span", { class: "sample", style: `font-family:"${fontClass(id)}"` }, state.lines[0] || "שלום"),
      el("span", { class: "fname" }, cfg.fonts.find((x) => x.id === id).family)]);
  const name = (cfg.fonts.find((f) => f.id === state.font) || {}).family || "";
  $("#font-name").textContent = name;
  $("#font-shape-name").textContent = name;
  $("#font-name").style.fontFamily = $("#font-shape-name").style.fontFamily = `"${fontClass(state.font || "")}"`;
}

// the text lines editor appears in "עיצוב" and, for a custom shape, also on the shape screen
function renderLines() {
  for (const box of [$("#lines"), $("#lines-shape")]) {
    const rows = state.lines.map((ln, i) => {
      const inp = el("input", { type: "text", maxlength: "20", value: ln, "aria-label": `שורה ${i + 1}`, autocomplete: "off" });
      inp.addEventListener("input", () => {
        state.lines[i] = inp.value;
        for (const other of $$(`input[aria-label="שורה ${i + 1}"]`)) if (other !== inp) other.value = inp.value;
        renderFonts(); renderLineColors(); update();
      });
      const del = el("button", { class: "opt", type: "button", "aria-label": `מחיקת שורה ${i + 1}`,
        onclick: () => { state.lines.splice(i, 1); state.lineColors.splice(i, 1); if (!state.lines.length) state.lines.push("");
          renderLines(); renderFonts(); renderLineColors(); update(); } }, "✕");
      return el("div", { class: "line-row" }, [inp, del]);
    });
    const add = el("button", { class: "opt", type: "button", onclick: () => { state.lines.push(""); renderLines(); } }, "+ הוספת שורה");
    add.hidden = state.lines.length >= 3;
    box.replaceChildren(...rows, add);
  }
}

// how many colours the drawing is printed in: its real colours by default, the customer may pick
function renderColorCount() {
  const show = contentKind() === "svg" && !!state.svg && state.content !== "icon" && state.content !== "icon_text";
  $("#count-box").hidden = !show;
  if (!show) return;
  const isImage = state.svgSource === "image";
  const real = Math.max(1, state.detected || state.layerColors.length || 1);
  // an SVG has only its own colours; a picture can be split further, up to the shop's limit and stock
  const top = isImage ? Math.max(real, Math.min(cfg.max_colours || 4, cfg.colors.length)) : real;
  const current = Math.max(1, state.layerColors.length || 1);
  const items = Array.from({ length: top }, (_, i) => i + 1);
  optionGroup($("#color-count"), items, current, (n) => pickColorCount(n),
    (n) => (n === 1 ? "צבע אחד" : `${n} צבעים`) + (n === real ? (isImage ? " (כמו בתמונה)" : " (כמו בקובץ)") : ""));
  $("#count-note").textContent = isImage
    ? `בתמונה זוהו ${real === 1 ? "צבע אחד" : real + " צבעים"}. יותר צבעים = יותר פרטים, פחות צבעים = ציור פשוט יותר.`
    : (real > 1 ? "אפשר לאחד צבעים: הצבעים הקטנים מצטרפים לצבע הקרוב אליהם." : "בקובץ יש צבע אחד.");
}
async function pickColorCount(n) {
  state.colorCount = n;
  if (state.svgSource === "image") {
    if (!state.imageId) { showMessages(["כדי לשנות את מספר הצבעים של תמונה, העלו אותה שוב במסך 'עיצוב'."], []); renderColorCount(); return; }
    $("#count-box").classList.add("busy");
    try { await traceImage(); } finally { $("#count-box").classList.remove("busy"); }
    renderColorCount();
    return;
  }
  $("#busy").classList.add("on");
  try {
    const r = await fetch("/api/shape/svg", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ svg: state.svg, color_count: n }) });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || "שגיאה");
    state.layerColors = data.colors || [];
    renderLayerColors(); update(true);
  } catch (e) {
    showMessages([`לא ניתן לשנות את מספר הצבעים: ${e.message || e}`], []);
    $("#busy").classList.remove("on");
  }
}

// ------------------------------------------------------------------ button colour: automatic or chosen
let autoPlate = "";                                       // what the server chose for "auto"
function renderPlate() {
  const auto = state.colors.plate === "auto";
  $("#plate-auto").setAttribute("aria-pressed", String(auto));
  const c = cfg.colors.find((x) => x.hex === autoPlate);
  $("#plate-auto-name").textContent = auto && c ? `(${c.name})` : "";
  swatchRow($("#c-plate"), cfg.colors, auto ? "" : state.colors.plate,
    (h) => { state.colors.plate = h; renderPlate(); update(); });
}
$("#plate-auto").addEventListener("click", () => { state.colors.plate = "auto"; renderPlate(); update(); });

// colours are shown in the 3D view at once (the geometry does not change); the server confirms
let lastRoles = [];
function partColours() {
  let li = 0;
  const multi = contentKind() === "svg" && state.layerColors.length > 1;
  return lastRoles.map((r) => {
    if (r === "body") return state.colors.body;
    if (r === "cap") return state.colors.plate === "auto" ? autoPlate : state.colors.plate;
    if (r === "base_text") return state.colors.bottom;
    if (r === "legend") {
      let c = multi ? state.layerColors[li] : state.colors.content;
      const lineIdx = li - (state.content === "icon_text" ? 1 : 0);
      if (!multi && (state.content === "text" || state.content === "icon_text") && lineIdx >= 0 && state.lineColors[lineIdx]) c = state.lineColors[lineIdx];
      li++; return c;
    }
    return null;
  });
}
function toast(text) {
  const t = $("#toast");
  t.textContent = text; t.classList.add("on");
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.classList.remove("on"), 1600);
}

// ------------------------------------------------------------------ colouring areas by hand
// A tap only marks the area in the colouring window; "צביעת האזור" applies it to the design.
let brush = null, paintKey = "", paintSvg = "", picked = null;
function layerHexes() {                                  // the colours the customer sees, layer by layer
  return state.layerColors.length > 1 ? state.layerColors.slice() : [state.colors.content];
}
function paintStyle() {
  return layerHexes().map((h, i) => `.pz-l${i}{fill:${h}}`).join("");
}
function paintShown() {
  return contentKind() === "svg" && !!state.svg && state.content !== "icon" && state.content !== "icon_text";
}
function unmark() {
  $$("#paint-view .pz-r.sel").forEach((x) => { x.classList.remove("sel"); x.style.removeProperty("fill"); });
}
function clearPick() {
  picked = null;
  $("#paint-actions").hidden = true;
  unmark();
}
function drawPick() {
  unmark();
  if (!picked || !picked.el || !picked.el.isConnected) { $("#paint-actions").hidden = true; return; }
  picked.el.classList.add("sel");
  picked.el.style.setProperty("fill", brush, "important");   // the colour it would get - here only
  $("#paint-actions").hidden = false;
}
// zoom and pan of the colouring window (wheel, +/- buttons, drag; two fingers on a phone)
let vbFull = null, vb = null, paintFresh = true;
function setVB(svg) { svg.setAttribute("viewBox", vb.join(" ")); }
function zoomAt(svg, k, cx, cy) {
  const w = Math.min(vbFull[2], Math.max(vbFull[2] / 12, vb[2] / k)), h = w * vbFull[3] / vbFull[2];
  const fx = (cx - vb[0]) / vb[2], fy = (cy - vb[1]) / vb[3];
  vb = [cx - fx * w, cy - fy * h, w, h];
  setVB(svg);
}
function svgPoint(svg, x, y) {
  const pt = svg.createSVGPoint(); pt.x = x; pt.y = y;
  return pt.matrixTransform(svg.getScreenCTM().inverse());
}
function wirePaintView(svg) {
  vbFull = svg.getAttribute("viewBox").split(/\s+/).map(Number);
  if (!vb || vb.length !== 4 || paintFresh) vb = vbFull.slice();
  paintFresh = false;
  setVB(svg);
  svg.addEventListener("wheel", (e) => {
    e.preventDefault();
    const p = svgPoint(svg, e.clientX, e.clientY);
    zoomAt(svg, e.deltaY < 0 ? 1.25 : 0.8, p.x, p.y);
  }, { passive: false });
  const pts = new Map();
  let moved = false, pinch = 0;
  svg.addEventListener("pointerdown", (e) => {
    svg.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]);
    if (pts.size === 1) moved = false;
    pinch = 0;
  });
  svg.addEventListener("pointermove", (e) => {
    if (!pts.has(e.pointerId)) return;
    const [ox, oy] = pts.get(e.pointerId);
    pts.set(e.pointerId, [e.clientX, e.clientY]);
    if (pts.size === 2) {                                   // pinch
      const [a, b] = [...pts.values()];
      const d = Math.hypot(a[0] - b[0], a[1] - b[1]);
      if (pinch) { const m = svgPoint(svg, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2); zoomAt(svg, d / pinch, m.x, m.y); }
      pinch = d; moved = true; return;
    }
    if (moved || Math.hypot(e.clientX - ox, e.clientY - oy) > 3) {
      const k = vb[2] / svg.getBoundingClientRect().width;
      vb[0] -= (e.clientX - ox) * k; vb[1] -= (e.clientY - oy) * k; setVB(svg); moved = true;
    }
  });
  svg.addEventListener("pointerup", (e) => {
    const was = pts.has(e.pointerId);
    pts.delete(e.pointerId);
    if (!was || moved || pts.size) return;
    const target = document.elementFromPoint(e.clientX, e.clientY);
    const p = svgPoint(svg, e.clientX, e.clientY);
    if (target && target.classList && target.classList.contains("pz-r")) {
      picked = { x: p.x, y: p.y, el: target }; drawPick(); $("#paint-msg").replaceChildren();
    } else {
      clearPick();
      $("#paint-msg").replaceChildren(el("div", { class: "msg warn" }, "כאן אין ציור – לחצו על אזור צבוע בציור."));
    }
  });
  svg.addEventListener("pointercancel", (e) => pts.delete(e.pointerId));
}
$("#paint-zoom-in").addEventListener("click", () => { const s = $("#paint-view svg"); if (s && vb) zoomAt(s, 1.5, vb[0] + vb[2] / 2, vb[1] + vb[3] / 2); });
$("#paint-zoom-out").addEventListener("click", () => { const s = $("#paint-view svg"); if (s && vb) zoomAt(s, 1 / 1.5, vb[0] + vb[2] / 2, vb[1] + vb[3] / 2); });
$("#paint-zoom-reset").addEventListener("click", () => { const s = $("#paint-view svg"); if (s && vbFull) { vb = vbFull.slice(); setVB(s); } });

async function renderPaint() {
  const show = paintShown();
  $("#paint-box").hidden = !show;
  if (!show) { clearPick(); return; }
  if (!brush || !cfg.colors.some((c) => c.hex === brush)) brush = cfg.colors[0].hex;
  swatchRow($("#paint-colors"), cfg.colors, brush, (h) => { brush = h; drawPick(); });
  const key = state.svg.length + ":" + state.svg.slice(-200) + "|" + state.colorCount;
  if (key !== paintKey) {
    paintKey = key; picked = null; paintFresh = true;
    $("#paint-view").classList.add("busy");
    try {
      const r = await fetch("/api/shape/paint", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ svg: state.svg, color_count: state.colorCount }) });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || "שגיאה");
      paintSvg = data.display;
    } catch (e) { paintSvg = ""; paintKey = ""; }
    $("#paint-view").classList.remove("busy");
  }
  const view = $("#paint-view");
  const keepPick = picked && picked.el ? [...view.querySelectorAll(".pz-r")].indexOf(picked.el) : -1;
  view.innerHTML = paintSvg;
  const svg = view.querySelector("svg");
  if (!svg) return;
  const st = document.createElementNS("http://www.w3.org/2000/svg", "style");
  st.textContent = paintStyle();
  svg.prepend(st);
  wirePaintView(svg);
  if (picked && keepPick >= 0) picked.el = view.querySelectorAll(".pz-r")[keepPick];
  drawPick();
}
async function paintCall(extra) {
  const r = await fetch("/api/shape/paint", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ svg: state.svg, colors: layerHexes(), color_count: state.colorCount, color: brush, ...extra }) });
  const data = await r.json();
  if (!r.ok) throw new Error(data.detail || "שגיאה");
  return data;
}
$("#paint-clear").addEventListener("click", clearPick);
$("#paint-apply").addEventListener("click", async () => {
  if (!picked) return;
  const view = $("#paint-view");
  view.classList.add("busy"); $("#paint-apply").disabled = true;
  try {
    const data = await paintCall({ x: picked.x, y: picked.y });
    state.svg = data.svg; state.layerColors = data.colors || []; state.colorCount = 0;
    state.detected = Math.max(1, state.layerColors.length);
    if (!state.layerColors.length) state.colors.content = brush;      // the whole drawing is one colour now
    picked = null;
    paintKey = state.svg.length + ":" + state.svg.slice(-200) + "|0"; paintSvg = data.display;
    $("#paint-msg").replaceChildren();
    renderLayerColors(); update(true);
    toast("האזור נצבע");
  } catch (e) {
    $("#paint-msg").replaceChildren(el("div", { class: "msg warn" }, String(e.message || e)));
  } finally {
    view.classList.remove("busy"); $("#paint-apply").disabled = false;
  }
});

function renderLineColors() {
  const lines = state.lines.map((x) => x.trim()).filter(Boolean);
  const show = (state.content === "text" || state.content === "icon_text") && lines.length > 0;
  $("#line-color-box").hidden = !show;
  if (!show) return;
  $("#line-color-rows").replaceChildren(...lines.map((ln, i) => {
    const row = el("div", { class: "swatches" });
    const same = el("button", { class: "swatch", type: "button", "aria-pressed": String(!state.lineColors[i]) }, "כמו העיצוב");
    same.addEventListener("click", () => { state.lineColors[i] = ""; renderLineColors(); update(); });
    const sw = el("span", { class: "swatches", style: "display:contents" });
    swatchRow(sw, cfg.colors, state.lineColors[i] || "", (h) => { state.lineColors[i] = h; renderLineColors(); update(); });
    row.append(same, sw);
    return el("div", { class: "layer-row" }, [el("div", { class: "lbl" }, `שורה ${i + 1}: ${ln}`), row]);
  }));
}

function renderLayerColors() {
  renderColorCount();
  renderLineColors();
  renderPaint();
  const multi = contentKind() === "svg" && state.layerColors.length > 1;
  $("#layer-box").hidden = !multi;
  $("#content-color-box").hidden = multi;
  if (!multi) return;
  $("#layer-rows").replaceChildren(...state.layerColors.map((hex, i) => {
    const row = el("div", { class: "swatches" });
    swatchRow(row, cfg.colors, hex, (h) => { state.layerColors[i] = h; renderLayerColors(); update(); });
    return el("div", { class: "layer-row" }, [el("div", { class: "lbl" }, [el("img", { src: dotImage(hex), alt: "" }), `צבע ${i + 1} בציור`]), row]);
  }));
}

function renderColors() {
  renderPlate();
  swatchRow($("#c-content"), cfg.colors, state.colors.content, (h) => { state.colors.content = h; renderPaint(); update(); });
  swatchRow($("#c-body"), cfg.colors, state.colors.body, (h) => { state.colors.body = h; update(); });
  const bottom = !!(cfg.features && cfg.features.bottom_text);
  $("#bottom-box").hidden = !bottom;
  $("#bottom-color-box").hidden = !(bottom && state.bottomText.trim());
  if (bottom) {
    swatchRow($("#c-bottom"), cfg.colors, state.colors.bottom || cfg.defaults.legend,
      (h) => { state.colors.bottom = h; update(); });
    $("#bottom-text").value = state.bottomText;
  }
  renderLayerColors();
}

function renderKeychain() {
  optionGroup($("#kc"), ["on", "off"], state.keychain.enabled ? "on" : "off",
    (v) => { state.keychain.enabled = v === "on"; $("#kc-opts").hidden = v !== "on"; update(); },
    (v) => (v === "on" ? "🔑 עם מחזיק" : "בלי מחזיק"));
  $("#kc-opts").hidden = !state.keychain.enabled;
  optionGroup($("#kc-side"), Object.keys(SIDES), state.keychain.side, (v) => {
    state.keychain.side = v; state.kcOffset = 0; sliders.kcoff && sliders.kcoff(); kcLabel(); update();
  }, (v) => SIDES[v]);
  kcLabel();
}

function kcLabel() {                                    // the slider moves the tab along its side
  const along = state.keychain.side === "left" || state.keychain.side === "right";
  $("#kcoff-label").textContent = along ? "הזזה למעלה / למטה" : "הזזה ימינה / שמאלה";
}
function setMoveRange() {
  const lim = Math.round(state.size / 2);
  for (const id of ["ox", "oy"]) { $(`#${id}`).min = $(`#${id}-n`).min = -lim; $(`#${id}`).max = $(`#${id}-n`).max = lim; }
}

function renderAll() {                               // every control from `state` (start, undo)
  renderShapes(); renderKinds(); renderContent(); renderIcons(); renderLines(); renderFonts();
  outlineMode(); applyMinSize(); setMoveRange();
  for (const f of Object.values(sliders)) f();
  renderColors(); renderKeychain();
}

// ------------------------------------------------------------------ steps
const order = $$(".steps button").map((b) => b.dataset.step);
function go(step) {
  if (!document.querySelector(`.steps button[data-step="${step}"]:not([hidden])`)) step = "shape";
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

// ------------------------------------------------------------------ order (both "send" buttons act together)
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
  if (sending) return;                             // one order, however many clicks
  const f = ev.target;
  if (!f.reportValidity()) return;
  setSending(true);
  $("#order-msg").replaceChildren();
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), 180000);     // never "sending…" forever
  try {
    const r = await fetch("/api/orders", { method: "POST", signal: stop.signal, headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ product: "shape", design: design(), customer: { name: f.name.value, email: f.email.value,
        phone: f.phone.value, notes: f.notes.value, marketing: f.marketing.checked, terms: f.terms.checked } }) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.detail || "השרת לא הצליח לקבל את ההזמנה כרגע. נסו שוב בעוד דקה.");
    try { forget(STORE); } catch (e) { /* ignore */ }
    location.href = data.track_url;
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

// ------------------------------------------------------------------ uploads (checked by the server first)
const previews = new Map();                         // traced drawing -> its print preview (this visit)
async function traceImage(file = null) {
  const fd = new FormData();
  // a new picture is uploaded; otherwise the design's own picture is traced again (also after undo)
  if (file) fd.append("file", file); else fd.append("image_id", state.imageId);
  fd.append("color_count", String(state.colorCount || ""));
  $("#busy").classList.add("on");
  try {
    const r = await fetch("/api/shape/image", { method: "POST", body: fd });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || "שגיאה");
    state.svg = data.svg; state.svgName = file ? file.name : state.svgName; state.svgSource = "image";
    state.layerColors = data.colors || []; state.imageId = data.image_id || state.imageId;
    state.detected = data.detected || 1;
    previews.set(state.svg, data.preview);
    if (previews.size > 40) previews.delete(previews.keys().next().value);
    renderContent();
    renderLayerColors(); update(true);
    const n = Math.max(1, state.layerColors.length);
    const msg = state.colorCount && state.colorCount > n
      ? `עם צבעי הפילמנט שבמלאי, התמונה יוצאת לכל היותר ב־${n === 1 ? "צבע אחד" : n + " צבעים"} (צבעים דומים מקבלים אותו פילמנט).`
      : `התמונה תודפס ב־${n === 1 ? "צבע אחד" : n + " צבעים"}${state.colorCount ? "" : " – כמו שזוהו בתמונה"}. `
        + `אפשר לבחור מספר צבעים אחר ולשנות אותם במסך "צבעים".`;
    setTimeout(() => showMessages([], [msg]), 50);
  } catch (e) {
    showMessages([`התמונה לא התקבלה: ${e.message || e}`], []);
    $("#busy").classList.remove("on");
  }
}
function takeImage(file) {
  if (!file) return;
  if (!/^image\/(png|jpeg|webp)$/.test(file.type)) { showMessages(["אפשר להעלות תמונה מסוג PNG, JPG או WEBP."], []); return; }
  if (file.size > 6 * 1024 * 1024) { showMessages(["התמונה גדולה מדי (עד 6MB)."], []); return; }
  state.colorCount = 0;                                     // a new picture: its own colours first
  traceImage(file);
}
$("#img-file").addEventListener("change", (e) => { const f = e.target.files[0]; e.target.value = ""; takeImage(f); });
$("#svg-file").addEventListener("change", (e) => { const f = e.target.files[0]; e.target.value = ""; takeSvg(f); });
async function takeSvg(file) {
  if (!file) return;
  if (!/\.svg$/i.test(file.name) && file.type !== "image/svg+xml") { showMessages(["כאן מעלים קובץ SVG. תמונה רגילה מעלים ב'תמונה'."], []); return; }
  if (file.size > 200000) { showMessages(["קובץ ה־SVG גדול מדי (עד 200KB)."], []); return; }
  $("#busy").classList.add("on");
  try {
    const r = await fetch("/api/shape/svg", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ svg: await file.text() }) });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || "שגיאה");
    state.svg = data.svg; state.svgName = file.name; state.svgSource = "svg"; state.layerColors = data.colors || [];
    state.colorCount = 0; state.detected = data.detected || 1;
    renderContent(); renderLayerColors(); update(true);
    const notes = [];
    if (state.layerColors.length > 1) notes.push(`הקובץ צבעוני: ${state.layerColors.length} צבעים, כמו בקובץ. אפשר לבחור פחות צבעים ולשנות אותם במסך "צבעים".`);
    if (data.note) notes.push(data.note);
    if (notes.length) setTimeout(() => showMessages([], notes), 50);
  } catch (err) {
    showMessages([`הקובץ לא התקבל: ${err.message || err}`], []);
    $("#busy").classList.remove("on");
  }
}
// drag & drop onto the picture / SVG areas
for (const [id, take] of [["#img-drop", takeImage], ["#svg-drop", takeSvg]]) {
  const zone = $(id);
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => {
    e.preventDefault(); zone.classList.remove("over");
    take(e.dataTransfer.files && e.dataTransfer.files[0]);
  });
}

// ------------------------------------------------------------------ init
async function init() {
  cfg = await loadConfig("/api/shape/config");
  state.colors = { plate: "auto", content: cfg.defaults.legend, body: cfg.defaults.body, bottom: cfg.defaults.cap };
  $("#bottom-text").addEventListener("input", (e) => {
    state.bottomText = e.target.value.slice(0, 40);
    $("#bottom-color-box").hidden = !state.bottomText.trim();
    update();
  });
  state.font = (cfg.fonts.find((f) => f.id === "gf:rubik-700") || cfg.fonts[0] || {}).id;
  if (!cfg.shapes.some((s) => s.id === state.shape) && cfg.shapes.length) state.shape = cfg.shapes[0].id;
  if (!cfg.icons.some((i) => i.id === state.icon) && cfg.icons.length) state.icon = cfg.icons[0].id;
  const saved = loadDesign();
  state.size = cfg.max_size;                       // a new design starts at the largest size
  if (saved) { restoreDesign(saved); if (typeof saved.step === "string") currentStep = saved.step; }
  document.head.append(el("style", { html: cfg.fonts.map((f) =>
    `@font-face{font-family:"${fontClass(f.id)}";src:url(/fonts/${encodeURIComponent(f.id)});font-display:swap}`).join("\n") }));

  slider("size", "size", () => { renderBands(); setMoveRange(); });
  slider("scale", "scale_pct", (v, prev) => {
    // icon + text: the icon grows, the text keeps its own size (the text size is kept relative to the icon)
    if (state.content === "icon_text" && prev > 0) {
      state.text_scale = Math.max(30, Math.min(120, Math.round(state.text_scale * prev / v)));
      sliders.tscale && sliders.tscale();
    }
  });
  slider("rot", "rotation");
  slider("ox", "offset_x"); slider("oy", "offset_y");
  slider("kcoff", "kcOffset");
  slider("tscale", "text_scale");
  $("#font-shape").addEventListener("click", () => go("font"));
  $("#font-open").addEventListener("click", () => go("font"));
  $("#reset-pos").addEventListener("click", () => {
    Object.assign(state, { rotation: 0, offset_x: 0, offset_y: 0, scale_pct: 100 });
    for (const f of Object.values(sliders)) f();
    update();
  });
  $("#tab-keychain").hidden = !cfg.keychain;
  $("#reset-design").addEventListener("click", () => {
    if (!confirm("להתחיל עיצוב חדש? העיצוב הנוכחי יימחק.")) return;
    resetting = true;                                // leaving the page must not save it again
    try { forget(STORE); } catch (e) { /* ignore */ }
    location.reload();
  });
  renderAll();
  committed = snapshot();
  go(currentStep);
  update(true, false);
}
init();
