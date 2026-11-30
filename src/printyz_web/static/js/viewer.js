// Shared 3D viewer for the configurators. The server builds the REAL clicker; this only draws the
// returned meshes. Display options (exploded view, switch, cut) never change the geometry.
import * as THREE from "three";
import { OrbitControls } from "/static/vendor/three/OrbitControls.js";
import { toCreasedNormals } from "/static/vendor/three/BufferGeometryUtils.js";

function b64(s, Type) {
  const bin = atob(s);
  const buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  return new Type(buf.buffer);
}

// engine (x, y, z) -> three (x, z, -y)
const VIEWS = {
  iso: { dir: [0.45, 0.95, 1.0], up: [0, 1, 0], ortho: false, zoom: 1.05 },   // front-right, from above
  top: { dir: [0, 1, 0], up: [0, 0, -1], ortho: true, zoom: 1.0 },
  side: { dir: [0, 0, 1], up: [0, 1, 0], ortho: true, zoom: 1.0 },
};
const LIFT = { cap: 1, legend: 1, stem: 1 };        // parts that ride up in the exploded view
// A part may bring its own exploded-view offset (engine x, y, z mm) - generators with many parts.
// Role "ghost" is a see-through stand-in for a bought item (e.g. the marker): shown, never printed.

export function createViewer(canvas, viewButtons = []) {
  // Matches the desktop studio viewer: same camera angles, a VTK-style "light kit" that moves with the
  // camera, Phong shading and crisp edges (normals split at 35 degrees, like split_sharp_edges there).
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  renderer.localClippingEnabled = true;
  const scene = new THREE.Scene();
  const persp = new THREE.PerspectiveCamera(30, 1, 1, 5000);
  const ortho = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 10000);
  let camera = persp;
  let controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;

  function lightKit(cam) {          // key / fill / two back lights / headlight, in camera space
    const add = (i, x, y, z) => { const l = new THREE.DirectionalLight(0xffffff, i); l.position.set(x, y, z); cam.add(l); };
    add(1.05, 0.45, 0.85, 0.35);
    add(0.28, -0.6, -0.5, 0.6);
    add(0.18, 0.9, 0.1, -0.4);
    add(0.18, -0.9, 0.1, -0.4);
    add(0.12, 0, 0, 1);
    cam.add(new THREE.AmbientLight(0xffffff, 0.16));
    scene.add(cam);
  }
  lightKit(persp);
  lightKit(ortho);

  const model = new THREE.Group();
  model.rotation.x = -Math.PI / 2;            // engine is Z-up, three.js is Y-up
  scene.add(model);
  let framed = false;
  const opts = { exploded: false, cut: false, lift: 18 };
  const cutPlane = new THREE.Plane(new THREE.Vector3(0, 0, -1), 0);   // keeps the back half (three z < 0)

  function applyOptions() {
    for (const m of model.children) {
      const e = m.userData.explode;
      if (e) m.position.set(...(opts.exploded ? e : [0, 0, 0]));                  // engine x, y, z
      else m.position.set(0, 0, opts.exploded && LIFT[m.userData.role] ? opts.lift : 0);   // engine Z = up
      m.material.clippingPlanes = opts.cut ? [cutPlane] : [];
      m.material.side = opts.cut || m.userData.role === "ghost" ? THREE.DoubleSide : THREE.FrontSide;
      m.material.needsUpdate = true;
    }
    if (opts.cut) {                                   // cut through the middle of the clicker
      const box = new THREE.Box3().setFromObject(model);
      cutPlane.constant = box.isEmpty() ? 0 : box.getCenter(new THREE.Vector3()).z;
    }
  }

  function showParts(parts) {
    for (const m of model.children) { m.geometry.dispose(); m.material.dispose(); }
    model.clear();
    for (const p of parts) {
      let g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.BufferAttribute(b64(p.positions, Float32Array), 3));
      g.setIndex(new THREE.BufferAttribute(b64(p.indices, Uint32Array), 1));
      g = toCreasedNormals(g, (35 * Math.PI) / 180);
      const sw = p.role === "switch" || p.role === "stem";
      const ghost = p.role === "ghost";
      const mat = new THREE.MeshPhongMaterial({ color: sw ? (p.role === "stem" ? "#C0392B" : "#3A3F47") : p.color,
        shininess: 20, specular: 0x222222, transparent: ghost, opacity: ghost ? 0.28 : 1, depthWrite: !ghost });
      const mesh = new THREE.Mesh(g, mat);
      mesh.userData.role = p.role;
      if (Array.isArray(p.explode) && p.explode.length === 3) mesh.userData.explode = p.explode.map(Number);
      if (ghost) mesh.renderOrder = 1;                 // drawn after the solid parts
      model.add(mesh);
    }
    applyOptions();
    if (!framed && parts.length) { setView("iso"); framed = true; }
  }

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
    viewButtons.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === v)));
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
  viewButtons.forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));

  return {
    showParts,
    setView,
    set(o) { Object.assign(opts, o); applyOptions(); },
  };
}
