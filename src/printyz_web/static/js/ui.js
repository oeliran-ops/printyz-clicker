// Small DOM helpers shared by the configurators.
export const $ = (s) => document.querySelector(s);
export const $$ = (s) => [...document.querySelectorAll(s)];

export function el(tag, attrs = {}, children = []) {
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

export function optionGroup(container, items, current, onPick, render) {
  container.replaceChildren();
  for (const it of items) {
    const b = el("button", { class: "opt", type: "button", "aria-pressed": String(it === current) },
      render ? render(it) : String(it));
    b.addEventListener("click", () => { onPick(it); optionGroup(container, items, it, onPick, render); });
    container.append(b);
  }
}

// colour dots are small pictures: phones' forced "dark mode" recolours CSS and SVG, never photos
const DOTS = {};
export function dotImage(hex) {
  if (!DOTS[hex]) {
    const cv = document.createElement("canvas"); cv.width = cv.height = 48;
    const g = cv.getContext("2d");
    g.beginPath(); g.arc(24, 24, 22, 0, Math.PI * 2); g.fillStyle = hex; g.fill();
    g.lineWidth = 2; g.strokeStyle = "rgba(0,0,0,.25)"; g.stroke();
    DOTS[hex] = cv.toDataURL("image/png");
  }
  return DOTS[hex];
}

export function swatchRow(container, colors, current, onPick) {
  container.replaceChildren();
  for (const c of colors) {
    const b = el("button", { class: "swatch", type: "button", "aria-pressed": String(current === c.hex) },
      [el("img", { class: "dot", src: dotImage(c.hex), alt: "", width: "24", height: "24" }), c.name]);
    b.addEventListener("click", () => { onPick(c.hex); swatchRow(container, colors, c.hex, onPick); });
    container.append(b);
  }
}
