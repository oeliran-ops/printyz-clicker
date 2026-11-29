// Shape clicker configurator. The server builds the REAL clicker (same engine as the print files);
// this page only collects choices and draws the returned meshes.
import { $, $$, el, optionGroup, swatchRow } from "pz-ui";
import { createViewer } from "pz-viewer";

const KINDS = { icon: "אייקון", icon_text: "אייקון + טקסט", text: "טקסט", svg: "תמונה", none: "ללא" };
const OUTLINE_NAME = "בצורת העיצוב";
const SIDES = { top: "למעלה", bottom: "למטה", right: "ימין", left: "שמאל" };
const STORE = "printyz.shape.design.v1";

let cfg = null;
const state = {
  shape: "heart", size: 40, content: "icon", icon: "star", lines: ["שם"], font: null, svg: "", svgName: "",
  scale_pct: 70, rotation: 0, offset_x: 0, offset_y: 0,
  colors: {}, keychain: { enabled: true, side: "bottom" }, iconCat: null,
};
let currentStep = "shape";
let view = { exploded: false, show_switch: false, cut: false };

// The design is kept for this visit only (sessionStorage), validated against the shop's options on load.
function saveDesign() {
  try { sessionStorage.setItem(STORE, JSON.stringify({ ...state, step: currentStep, t: Date.now() })); } catch (e) { /* full / private */ }
}
function loadDesign() {
  try {
    const d = JSON.parse(sessionStorage.getItem(STORE) || "null");
    return d && Date.now() - (d.t || 0) < 60 * 24 * 3600 * 1000 ? d : null;
  } catch (e) { return null; }
}
function restoreDesign(d) {
  const hexes = cfg.colors.map((c) => c.hex.toUpperCase());
  if (d.shape === "outline" || cfg.shapes.some((s) => s.id === d.shape)) state.shape = d.shape;
  if (+d.size >= cfg.min_size && +d.size <= cfg.max_size) state.size = +d.size;
  if (KINDS[d.content]) state.content = d.content;
  if (cfg.icons.some((i) => i.id === d.icon)) state.icon = d.icon;
  if (Array.isArray(d.lines)) state.lines = d.lines.map((x) => String(x).slice(0, 20)).slice(0, 3);
  if (cfg.fonts.some((f) => f.id === d.font)) state.font = d.font;
  if (typeof d.svg === "string" && d.svg.length < 200000) { state.svg = d.svg; state.svgName = String(d.svgName || ""); }
  for (const k of ["scale_pct", "rotation", "offset_x", "offset_y"]) if (Number.isFinite(+d[k])) state[k] = +d[k];
  for (const w of ["plate", "content", "body"]) {
    if (d.colors && hexes.includes(String(d.colors[w]).toUpperCase())) state.colors[w] = d.colors[w];
  }
  if (d.keychain) state.keychain = { enabled: d.keychain.enabled !== false, side: SIDES[d.keychain.side] ? d.keychain.side : "top" };
  if (typeof d.step === "string") currentStep = d.step;
}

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
toggle("#opt-switch", "show_switch", () => update(true));      // the switch model comes from the server

// ------------------------------------------------------------------ preview
let timer = null, seq = 0;
function update(now) {
  saveDesign();
  clearTimeout(timer);
  timer = setTimeout(requestPreview, now === true ? 0 : 300);
}

function design() {
  return { shape: state.shape, size: state.size, content: state.content === "icon_text" ? "icon" : state.content,
    with_text: state.content === "icon_text", icon: state.icon,
    text: state.lines.join("\n"), font: state.font, svg: state.content === "svg" ? state.svg : "",
    scale_pct: state.scale_pct, rotation: state.rotation, offset_x: state.offset_x, offset_y: state.offset_y,
    colors: state.colors, keychain: state.keychain, show_switch: view.show_switch };
}

// One request at a time: while the server is building, further changes only mark the design dirty, and
// the latest design is sent once the build is done - no queue of stale builds while the customer types.
let inFlight = false, dirty = false;
async function requestPreview() {
  if (inFlight) { dirty = true; return; }
  inFlight = true; dirty = false;
  const my = ++seq;
  $("#busy").classList.add("on");
  try {
    const r = await fetch("/api/shape/preview", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(design()) });
    const data = await r.json();
    if (my !== seq || dirty) return;          // a newer design is waiting: skip drawing this one
    showMessages(data.errors, data.warnings);
    if (data.parts.length) viewer.showParts(data.parts);
    if (data.size && data.size !== state.size) {        // the server raised it to the shape's minimum
      state.size = data.size; $("#size").value = $("#size-n").value = data.size; renderBands(); saveDesign();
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
    ...(warnings || []).slice(0, 2).map((m) => el("div", { class: "msg warn" }, m)));
}

// ------------------------------------------------------------------ controls
function slider(id, key, after) {
  const r = $(`#${id}`), n = $(`#${id}-n`);
  const set = (v, from) => {
    v = Math.min(+r.max, Math.max(+r.min, +v));
    if (!Number.isFinite(v)) return;
    state[key] = v;
    if (from !== r) r.value = v;
    if (from !== n) n.value = v;
    if (after) after(v);
    update();
  };
  r.value = n.value = state[key];
  r.addEventListener("input", () => set(r.value, r));
  n.addEventListener("change", () => set(n.value, n));
  return (v) => { r.value = n.value = v; state[key] = v; };
}

function renderShapes() {
  const box = $("#shape-cats");
  box.replaceChildren();
  const groups = [{ name: "", items: [{ id: "outline", name: OUTLINE_NAME,
    svg: '<svg viewBox="0 0 24 24" fill="none" stroke="#2B2F36" stroke-width="1.6" stroke-dasharray="2.5 2"><path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10Z"/></svg>' }] }];
  for (const [cid, cname] of Object.entries(cfg.shape_categories)) {
    groups.push({ name: cname, items: cfg.shapes.filter((s) => s.category === cid) });
  }
  groups[0].items.push(...groups[1].items);          // outline first, then the basic shapes
  groups.splice(1, 1);
  groups[0].name = cfg.shape_categories.basic;
  for (const g of groups) {
    const grid = el("div", { class: "opts shapes" });
    for (const s of g.items) {
      const b = el("button", { class: "opt", type: "button", "aria-pressed": String(s.id === state.shape), title: s.name },
        [el("span", { html: s.svg }), s.name]);
      b.addEventListener("click", () => {
        state.shape = s.id;
        if (s.id === "outline" && state.content === "none") { state.content = "text"; renderKinds(); renderContent(); }
        renderShapes(); outlineMode(); applyMinSize(); update();
      });
      grid.append(b);
    }
    box.append(el("h3", { class: "sub" }, g.name), grid);
    if (g === groups[0]) {
      box.append(el("p", { class: "shape-hint" },
        `"${OUTLINE_NAME}": הקליקר מקבל את הצורה של הטקסט או האייקון עצמם, עם מסגרת סביבם.`));
    }
  }
}

function outlineMode() {
  const ol = state.shape === "outline";
  $("#scale-box").hidden = ol || state.content === "none";
  $("#move-box").hidden = ol;
  $("#outline-note").hidden = !ol;
}

// every shape has a minimum size that holds the switch (the server enforces the same rule)
function minSize() {
  const s = cfg.shapes.find((x) => x.id === state.shape);
  return s ? Math.max(cfg.min_size, s.full) : cfg.min_size;
}
function applyMinSize() {
  const lo = minSize();
  $("#size").min = $("#size-n").min = lo;
  if (state.size < lo) { state.size = lo; $("#size").value = $("#size-n").value = lo; }
  renderBands();
}
function baseNote() {
  const s = cfg.shapes.find((x) => x.id === state.shape);
  $("#base-note").textContent = s && minSize() > cfg.min_size
    ? `ה${s.name} מתחיל מ־${minSize()} מ״מ, כדי שהמתג ייכנס בתוכו.`
    : s ? "" : `ב"${OUTLINE_NAME}" הגודל הוא הצלע הארוכה של הקליקר כולו.`;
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
    rows.push(el("button", { type: "button", "aria-pressed": String(on),
      onclick: () => { setSize(from); update(); } },
      [el("span", {}, from === top ? `${top} מ״מ` : `${from}–${top} מ״מ`), el("span", {}, `₪${price}`)]));
  }
  $("#bands").replaceChildren(...rows);
}
function setSize(v) {
  state.size = v; $("#size").value = $("#size-n").value = v; renderBands();
}

function renderContent() {
  const c = state.content;
  $("#c-icon").hidden = !(c === "icon" || c === "icon_text");
  $("#c-text").hidden = !(c === "text" || c === "icon_text");
  $("#c-svg").hidden = c !== "svg";
  $("#c-none").hidden = c !== "none";
  $("#scale-box").hidden = c === "none" || state.shape === "outline";
}
function renderKinds() {
  const kinds = Object.keys(KINDS).filter((k) => !k.startsWith("icon") || cfg.icons.length);
  optionGroup($("#content-kind"), kinds, state.content, (k) => { state.content = k; renderContent(); update(); }, (k) => KINDS[k]);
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
function renderFonts() {
  const usable = hebrew() ? cfg.fonts.filter((f) => f.hebrew) : cfg.fonts;
  if (!usable.some((f) => f.id === state.font) && usable.length) state.font = usable[0].id;
  optionGroup($("#fonts"), usable.map((f) => f.id), state.font, (id) => { state.font = id; update(); },
    (id) => [el("span", { class: "sample", style: `font-family:"${fontClass(id)}"` }, state.lines[0] || "שלום"),
      el("span", { class: "fname" }, cfg.fonts.find((x) => x.id === id).family)]);
}

function renderLines() {
  $("#lines").replaceChildren(...state.lines.map((ln, i) => {
    const inp = el("input", { type: "text", maxlength: "20", value: ln, "aria-label": `שורה ${i + 1}`, autocomplete: "off" });
    inp.addEventListener("input", () => { state.lines[i] = inp.value; renderFonts(); update(); });
    const del = el("button", { class: "opt", type: "button", "aria-label": `מחיקת שורה ${i + 1}`,
      onclick: () => { state.lines.splice(i, 1); if (!state.lines.length) state.lines.push(""); renderLines(); renderFonts(); update(); } }, "✕");
    return el("div", { class: "line-row" }, [inp, del]);
  }));
  $("#add-line").hidden = state.lines.length >= 3;
}

// ------------------------------------------------------------------ steps
const order = $$(".steps button").map((b) => b.dataset.step);
function go(step) {
  if (!document.querySelector(`.steps button[data-step="${step}"]:not([hidden])`)) step = "shape";
  currentStep = step;
  saveDesign();
  $$(".steps button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.step === step)));
  $$(".step").forEach((s) => s.classList.toggle("on", s.dataset.step === step));
  $("#next").textContent = step === "order" ? "שליחת ההזמנה" : "המשך";
  $("#back").hidden = order.indexOf(step) === 0;
  $(".cfg").classList.toggle("ordering", step === "order");
  document.querySelector(`.steps button[data-step="${step}"]`).scrollIntoView({ inline: "center", block: "nearest" });
}
$$(".steps button").forEach((b) => b.addEventListener("click", () => go(b.dataset.step)));
$("#back").addEventListener("click", () => {
  const cur = $(".steps button[aria-selected=true]").dataset.step;
  let i = order.indexOf(cur) - 1;
  while (i > 0 && document.querySelector(`.steps button[data-step="${order[i]}"]`).hidden) i--;
  go(order[Math.max(0, i)]);
});
$("#next").addEventListener("click", () => {
  const cur = $(".steps button[aria-selected=true]").dataset.step;
  if (cur === "order") return $("#order-form").requestSubmit();
  let i = order.indexOf(cur) + 1;
  while (i < order.length && document.querySelector(`.steps button[data-step="${order[i]}"]`).hidden) i++;
  go(order[Math.min(i, order.length - 1)]);
});

$("#order-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  if (!f.reportValidity()) return;
  const btn = $("#submit");
  btn.disabled = true; btn.textContent = "שולח…";
  try {
    const r = await fetch("/api/orders", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ product: "shape", design: design(), customer: { name: f.name.value, email: f.email.value,
        phone: f.phone.value, notes: f.notes.value, marketing: f.marketing.checked, terms: f.terms.checked } }) });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || "שגיאה");
    try { sessionStorage.removeItem(STORE); } catch (e) { /* ignore */ }
    location.href = data.track_url;
  } catch (e) {
    showMessages([String(e.message || e)], []);
    btn.disabled = false; btn.textContent = "שליחת ההזמנה";
  }
});

// ------------------------------------------------------------------ init
async function init() {
  cfg = await (await fetch("/api/shape/config")).json();
  state.colors = { plate: cfg.defaults.cap, content: cfg.defaults.legend, body: cfg.defaults.body };
  state.font = (cfg.fonts.find((f) => f.id === "gf:rubik-700") || cfg.fonts[0] || {}).id;
  if (!cfg.icons.some((i) => i.id === state.icon) && cfg.icons.length) state.icon = cfg.icons[0].id;
  const saved = loadDesign();
  if (saved) restoreDesign(saved);
  document.head.append(el("style", { html: cfg.fonts.map((f) =>
    `@font-face{font-family:"${fontClass(f.id)}";src:url(/fonts/${encodeURIComponent(f.id)});font-display:swap}`).join("\n") }));

  renderShapes(); outlineMode();
  slider("size", "size", () => { renderBands(); setMoveRange(); });
  applyMinSize();
  renderBands();
  renderKinds();
  renderContent(); renderIcons(); renderLines(); renderFonts();
  // a picture is traced on the server (background removed) into a one-colour drawing
  let lastImage = null, inverted = false;
  async function traceImage() {
    const fd = new FormData();
    fd.append("file", lastImage); fd.append("invert", inverted ? "1" : "");
    $("#busy").classList.add("on");
    try {
      const r = await fetch("/api/shape/image", { method: "POST", body: fd });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || "שגיאה");
      state.svg = data.svg; state.svgName = lastImage.name;
      $("#img-preview").src = data.preview; $("#img-preview").hidden = false;
      $("#img-invert").hidden = false;
      $("#svg-name").textContent = `תמונה: ${lastImage.name}`;
      update(true);
    } catch (e) {
      showMessages([String(e.message || e)], []);
      $("#busy").classList.remove("on");
    }
  }
  $("#img-file").addEventListener("change", (e) => {
    const file = e.target.files[0];
    if (!file) return;
    if (file.size > 6 * 1024 * 1024) { showMessages(["התמונה גדולה מדי (עד 6MB)."], []); return; }
    lastImage = file; inverted = false; $("#img-invert").setAttribute("aria-pressed", "false");
    traceImage();
  });
  $("#img-invert").addEventListener("click", () => {
    if (!lastImage) return;
    inverted = !inverted; $("#img-invert").setAttribute("aria-pressed", String(inverted));
    traceImage();
  });
  $("#add-line").addEventListener("click", () => { if (state.lines.length < 3) state.lines.push(""); renderLines(); });
  $("#svg-name").textContent = state.svgName ? `קובץ נוכחי: ${state.svgName}` : "";
  $("#svg-file").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    if (file.size > 200000) { showMessages(["קובץ ה־SVG גדול מדי (עד 200KB)."], []); return; }
    state.svg = await file.text(); state.svgName = file.name;
    $("#svg-name").textContent = `קובץ נוכחי: ${file.name}`;
    $("#img-preview").hidden = true; $("#img-invert").hidden = true; lastImage = null;
    update();
  });

  slider("scale", "scale_pct");
  const setRot = slider("rot", "rotation");
  const setX = slider("ox", "offset_x"), setY = slider("oy", "offset_y");
  function setMoveRange() {
    const lim = Math.round(state.size / 2);
    for (const id of ["ox", "oy"]) { $(`#${id}`).min = $(`#${id}-n`).min = -lim; $(`#${id}`).max = $(`#${id}-n`).max = lim; }
  }
  setMoveRange();
  $("#reset-pos").addEventListener("click", () => {
    setRot(0); setX(0); setY(0); state.scale_pct = 70; $("#scale").value = $("#scale-n").value = 70; update();
  });

  swatchRow($("#c-plate"), cfg.colors, state.colors.plate, (h) => { state.colors.plate = h; update(); });
  swatchRow($("#c-content"), cfg.colors, state.colors.content, (h) => { state.colors.content = h; update(); });
  swatchRow($("#c-body"), cfg.colors, state.colors.body, (h) => { state.colors.body = h; update(); });

  $("#tab-keychain").hidden = !cfg.keychain;
  optionGroup($("#kc"), ["on", "off"], state.keychain.enabled ? "on" : "off",
    (v) => { state.keychain.enabled = v === "on"; $("#kc-opts").hidden = v !== "on"; update(); },
    (v) => (v === "on" ? "🔑 עם מחזיק" : "בלי מחזיק"));
  $("#kc-opts").hidden = !state.keychain.enabled;
  optionGroup($("#kc-side"), Object.keys(SIDES), state.keychain.side, (v) => { state.keychain.side = v; update(); }, (v) => SIDES[v]);

  $("#reset-design").addEventListener("click", () => {
    if (!confirm("להתחיל עיצוב חדש? העיצוב הנוכחי יימחק.")) return;
    try { sessionStorage.removeItem(STORE); } catch (e) { /* ignore */ }
    location.reload();
  });
  go(currentStep);
  update(true);
}
init();
