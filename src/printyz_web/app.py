"""PRINTYZ website (FastAPI). Run: uvicorn printyz_web.app:app  (settings via environment)."""

from __future__ import annotations

import asyncio
import hmac
import io
import secrets
import time
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from printyz_clicker.config.customer_policy import CustomerPolicy, FilamentColor
from printyz_clicker.edition import policy_path

from . import engine, notify, shape
from .db import DB, STATUSES
from .pricing import PricingRules
from .settings import Settings

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "printyz_clicker" / "assets"


def create_app(settings: Settings | None = None, workers: ProcessPoolExecutor | None = None) -> FastAPI:
    s = settings or Settings()
    db = DB(s.db_path)
    if db.get("policy") is None:                       # first start: the developer's customer policy
        pol0 = CustomerPolicy.load(policy_path())
        pol0.keycap_styles = [k for k in pol0.keycap_styles if k in ("standard", "low_profile")] or ["standard"]
        pol0.legend_modes = ["flush"]                  # website starts with flat colour legends only
        db.put("policy", pol0.to_dict())
    if db.get("pricing") is None:
        db.put("pricing", PricingRules().to_dict())
    if not db.get("applied_2026_11_29"):
        # owner's request (once): ₪5.5 per key, keychain +₪1, regular + low keycaps, flat legends only.
        # Later changes in the admin are kept - this never runs again.
        pr0 = db.get("pricing") | {"per_key": 5.5, "keychain_extra": 1.0}
        db.put("pricing", pr0)
        p0 = db.get("policy")
        p0["keycap_styles"] = [k for k in p0.get("keycap_styles", []) if k in ("standard", "low_profile")] or ["standard"]
        p0["legend_modes"] = ["flush"]
        db.put("policy", p0)
        db.put("applied_2026_11_29", True)
    if not db.get("applied_2026_11_29_fonts"):
        # owner's request (once): website fonts without look-alikes; changeable later in the admin
        keep = {"Rubik", "Heebo", "Secular One", "Suez One", "David Libre", "Karantina", "Rubik Mono One",
                "Alfa Slab One", "Anton", "Archivo Black", "Bagel Fat One", "Bangers", "Black Ops One", "Bungee",
                "Chewy", "Coiny", "Luckiest Guy", "Montserrat", "Orbitron", "Righteous", "Rowdies", "Russo One",
                "Shrikhand", "Sniglet", "Titan One"}
        p0 = db.get("policy")
        p0["fonts"] = [f.id for f in engine.fonts().customer_fonts() if f.family in keep]
        db.put("policy", p0)
        db.put("applied_2026_11_29_fonts", True)
    if not db.get("applied_2026_12_06_fonts"):
        # new printable fonts (Torah-scroll style, Bible print, serif and Rashi Hebrew, Baloo 2): offered
        # once to the customers; the owner can switch any of them off in the admin
        new = {"סת״ם אשכנזי", "סת״ם ספרדי", "Keter YG", "Frank Ruhl Libre", "Noto Serif Hebrew",
               "Noto Rashi Hebrew", "Baloo 2"}
        p1 = db.get("policy")
        if p1.get("fonts"):
            have = set(p1["fonts"])
            p1["fonts"] = p1["fonts"] + [f.id for f in engine.fonts().customer_fonts()
                                         if f.family in new and f.id not in have]
            db.put("policy", p1)
        db.put("applied_2026_12_06_fonts", True)
    if workers is None:
        import multiprocessing as mp

        # One single-process "lane" per worker. A visitor always uses the same lane, so the geometry that
        # worker cached for their design (base, button, text outline) is reused on every change.
        # "spawn": forking a server process that already runs threads can deadlock the worker.
        lanes = [ProcessPoolExecutor(max_workers=1, mp_context=mp.get_context("spawn"))
                 for _ in range(max(1, s.workers))]
        for lane in lanes:                      # warm up: OCC, fonts and the first shape before any customer
            lane.submit(engine.warm_up)
    else:
        lanes = [workers]
    pool = lanes[0]

    app = FastAPI(title=s.site_name, docs_url=None, redoc_url=None)
    import hashlib
    from urllib.parse import urlparse

    SKIP = ("/static", "/api", "/admin", "/thumbs", "/fonts", "/uploads", "/favicon")
    BOTS = ("bot", "crawl", "spider", "slurp", "preview", "facebookexternalhit", "whatsapp", "curl", "python")
    own_host = urlparse(s.base_url).hostname or ""
    db.prune_visits(time.strftime("%Y-%m-%d", time.localtime(time.time() - 400 * 86400)))

    @app.middleware("http")
    async def count_visits(request: Request, call_next):
        """Anonymous statistics: one row per page view. The visitor id is a hash of IP + browser with a
        salt that changes every day, so nobody can be followed across days and no IP is stored."""
        response = await call_next(request)
        try:
            path = request.url.path
            ua = request.headers.get("user-agent", "")
            if (request.method == "GET" and response.status_code == 200 and not path.startswith(SKIP)
                    and "text/html" in response.headers.get("content-type", "")
                    and not any(b in ua.lower() for b in BOTS)
                    and not request.session.get("admin")):          # the owner's own visits are not counted
                day = time.strftime("%Y-%m-%d")
                ip = request.client.host if request.client else ""
                vid = hashlib.sha256(f"{s.secret_key}|{day}|{ip}|{ua}".encode()).hexdigest()[:16]
                ref = urlparse(request.headers.get("referer", "")).hostname or ""
                ref = "" if ref.endswith(own_host) else ref.removeprefix("www.")
                db.add_visit(day, path, vid, ref, "Mobi" in ua)
        except Exception:  # noqa: BLE001 - statistics must never break a page
            pass
        return response

    app.add_middleware(SessionMiddleware, secret_key=s.secret_key, same_site="lax", https_only=s.base_url.startswith("https"))
    from starlette.middleware.gzip import GZipMiddleware

    app.add_middleware(GZipMiddleware, minimum_size=2000)    # settings and 3D previews are large JSON
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    tpl = Jinja2Templates(directory=HERE / "templates")
    tpl.env.globals.update(site=s.site_name, statuses=STATUSES)
    _asset_v: dict[str, str] = {}

    def asset(path: str) -> str:
        """URL of a static file with a content version, so browsers fetch it again after an update."""
        if path not in _asset_v:
            import hashlib

            f = HERE / "static" / path
            _asset_v[path] = hashlib.md5(f.read_bytes()).hexdigest()[:10] if f.exists() else "0"
        return f"/static/{path}?v={_asset_v[path]}"

    tpl.env.globals["asset"] = asset
    tpl.env.globals["order_label"] = order_label
    tpl.env.filters["datetime"] = lambda t: time.strftime("%d/%m/%Y %H:%M", time.localtime(t))
    app.state.db, app.state.settings, app.state.pool = db, s, pool

    def policy() -> CustomerPolicy:
        return CustomerPolicy.from_dict(db.get("policy"))

    def pricing() -> dict:
        return db.get("pricing")

    _rr = [0]

    async def in_pool(fn, *args, lane: int | None = None):
        loop = asyncio.get_running_loop()
        if lane is None:                       # no visitor to follow: take turns
            _rr[0] += 1
            lane = _rr[0]
        return await loop.run_in_executor(lanes[lane % len(lanes)], partial(fn, *args))

    def visitor_lane(request: Request) -> int:
        if "lane" not in request.session:
            request.session["lane"] = secrets.randbelow(1 << 30)
        return int(request.session["lane"])

    def page(request: Request, name: str, **ctx):
        ctx.setdefault("contact", db.get("contact", {}))
        ctx.setdefault("pricing", db.get("pricing", {}))
        ctx.setdefault("base_url", s.base_url)
        return tpl.TemplateResponse(request, name, ctx)

    # ======================================================================== public pages
    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        return page(request, "home.html", products=db.products()[:6], posts=db.posts()[:5])

    @app.get("/gallery", response_class=HTMLResponse)
    def gallery(request: Request):
        return page(request, "gallery.html", products=db.products())

    @app.get("/gallery/{pid}", response_class=HTMLResponse)
    def product(request: Request, pid: int):
        prod = db.product(pid)
        if not prod or not prod["visible"]:
            raise HTTPException(404)
        return page(request, "product.html", product=prod)

    @app.get("/clicker", response_class=HTMLResponse)
    def clicker_choose(request: Request):
        return page(request, "choose.html", bands=shape.bands(pricing()))

    @app.get("/clicker/name", response_class=HTMLResponse)
    def clicker(request: Request):
        return page(request, "clicker.html")

    @app.get("/clicker/shape", response_class=HTMLResponse)
    def clicker_shape(request: Request):
        return page(request, "shape.html")

    @app.get("/order/{token}", response_class=HTMLResponse)
    def track(request: Request, token: str):
        o = db.order_by_token(token)
        if not o:
            raise HTTPException(404)
        return page(request, "order_track.html", o=o, payment=db.get("payment", {}))

    @app.get("/uploads/{name}")
    def upload(name: str):
        f = (s.data_dir / "uploads" / Path(name).name)
        if not f.exists():
            raise HTTPException(404)
        return FileResponse(f)

    @app.get("/thumbs/{name}")
    def thumb(name: str):
        f = ASSETS / "thumbs" / Path(name).name
        if not f.exists():
            raise HTTPException(404)
        return FileResponse(f, headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/fonts/{fid}")
    def font_file(fid: str):
        e = engine.fonts().fonts.get(fid)
        if not e or not e.approved:
            raise HTTPException(404)
        return FileResponse(e.path, media_type="font/ttf")

    # ======================================================================== configurator API
    # The configurators' settings change only when the owner edits them, so they are computed once and
    # kept until the settings they come from change (drawings of shapes / icons are slow to make).
    import threading

    _memo: dict = {}
    _memo_lock = threading.RLock()               # one computation at a time (the geometry kernel is not
                                                 # thread safe)

    # Drawings of the shapes / icons depend only on the code, so they are kept on disk too: after an
    # update or restart the configurators open at once instead of after ~15-30 s of drawing.
    import json as _json

    _art_src = hashlib.sha1()
    for _mod in ("geometry/symbols.py", "geometry/shape_clicker.py", "config/mechanical.py"):
        _art_src.update((Path(engine.__file__).parents[1] / "printyz_clicker" / _mod).read_bytes())
    _art_path = s.data_dir / "cache" / f"art-{_art_src.hexdigest()[:16]}.json"
    try:
        _art: dict = _json.loads(_art_path.read_text("utf-8"))
    except (OSError, ValueError):
        _art = {}
    _art_dirty = [False]

    def art(key: str, make):
        """A shape / icon drawing (or other code-only value), cached in memory and on disk."""
        if key not in _art:
            _art[key] = make()
            _art_dirty[0] = True
        return _art[key]

    def art_save() -> None:
        if not _art_dirty[0]:
            return
        try:
            _art_path.parent.mkdir(parents=True, exist_ok=True)
            for old in _art_path.parent.glob("art-*.json"):
                if old != _art_path:
                    old.unlink(missing_ok=True)
            tmp = _art_path.with_suffix(".tmp")
            tmp.write_text(_json.dumps(_art), "utf-8")
            tmp.replace(_art_path)
            _art_dirty[0] = False
        except OSError:
            pass

    def icon_svg(k: str) -> str:
        from printyz_clicker.geometry.symbols import sketch_to_svg, symbol_sketch

        return art(f"icon:{k}", lambda: sketch_to_svg(symbol_sketch(k)))

    def memo(name: str, make):
        import json as _json

        key = _json.dumps([name, db.get("policy"), db.get("pricing"), db.get("hidden_symbols", []),
                           db.get("shape_icons", []), db.get("shape_features", {})], sort_keys=True, default=str)
        with _memo_lock:
            if _memo.get(name, (None,))[0] != key:
                _memo[name] = (key, make())
                art_save()
            return _memo[name][1]

    @app.get("/api/config")
    def config():
        return memo("config", make_config)

    def make_config():
        from printyz_clicker.geometry.symbols import SYMBOLS

        pol = policy()
        reg = engine.fonts()
        allowed = set(pol.fonts) if pol.fonts else {f.id for f in reg.customer_fonts()}
        fams: dict[str, dict] = {}
        for f in reg.customer_fonts():
            if f.id in allowed and (f.family not in fams or f.weight > fams[f.family]["weight"]):
                fams[f.family] = {"id": f.id, "family": f.family, "weight": f.weight, "hebrew": f.supports_hebrew,
                                  "latin": f.supports_latin}
        lib = db.get("hidden_symbols", [])
        symbols = ([{"id": k, "name": v[0], "svg": icon_svg(k)} for k, v in SYMBOLS.items()
                    if k not in lib] if pol.symbols_allowed else [])
        return {
            "colors": [{"name": c.name, "hex": c.hex} for c in pol.stock_colors()],
            "defaults": {"body": pol.default_body, "cap": pol.default_cap, "legend": pol.default_legend},
            "fonts": sorted(fams.values(), key=lambda f: (not f["hebrew"], f["family"].lower())),
            "textures": pol.textures, "keycaps": pol.keycap_styles, "layouts": pol.layouts,
            "modes": pol.legend_modes, "max_keys": pol.max_keys, "keychain": pol.keychain,
            "symbols": symbols, "pricing": pricing(), "shop": {"name": pol.shop_name, "contact": pol.shop_contact},
        }

    @app.post("/api/preview")
    async def api_preview(request: Request):
        data = await request.json()
        return JSONResponse(await in_pool(engine.preview, data, db.get("policy"), pricing(), lane=visitor_lane(request)))

    def icon_library() -> list[dict]:
        return db.get("shape_icons", [])

    @app.get("/api/shape/config")
    def shape_config():
        return memo("shape_config", make_shape_config)

    def make_shape_config():
        from printyz_clicker.geometry.shape_clicker import (MAX_SIZE, MIN_SIZE, SHAPE_CATEGORIES, SHAPES,
                                                             full_base_size, shape_outline)
        from printyz_clicker.geometry.symbols import SYMBOL_CATEGORIES, SYMBOLS, sketch_to_svg

        base = config()
        pol = policy()
        hidden = set(db.get("hidden_symbols", []))
        shapes = [{"id": k, "name": v[0], "category": v[1],
                   "svg": art(f"shape:{k}", lambda k=k: sketch_to_svg(shape_outline(k, 10))),
                   "full": art(f"full:{k}", lambda k=k: full_base_size(k))} for k, v in SHAPES.items()]
        icons, cats, seen = [], [], set()
        lib = icon_library()
        for cid, (cname, ids) in SYMBOL_CATEGORIES.items():
            members = [i for i in ids if i in SYMBOLS and i not in hidden and pol.symbols_allowed]
            members += [f"custom:{i['id']}" for i in lib if i.get("category") == cid]
            if members:
                cats.append({"id": cid, "name": cname, "icons": members})
                seen.update(members)
        rest = [k for k in SYMBOLS if k not in seen and k not in hidden and pol.symbols_allowed]
        rest += [f"custom:{i['id']}" for i in lib if f"custom:{i['id']}" not in seen]
        if rest:
            cats.append({"id": "more", "name": "עוד", "icons": rest})
        for c in cats:
            for i in c["icons"]:
                if i.startswith("custom:"):
                    it = next(x for x in lib if f"custom:{x['id']}" == i)
                    icons.append({"id": i, "name": it["name"], "svg": it["thumb"]})
                else:
                    icons.append({"id": i, "name": SYMBOLS[i][0], "svg": icon_svg(i)})
        uniq = {i["id"]: i for i in icons}
        keep = set(shape.shape_fonts(pol))
        return {"colors": base["colors"], "defaults": base["defaults"],
                "fonts": [f for f in base["fonts"] if f["id"] in keep],
                "keychain": base["keychain"], "shapes": shapes, "shape_categories": SHAPE_CATEGORIES,
                "icons": list(uniq.values()), "icon_categories": cats, "min_size": MIN_SIZE, "max_size": MAX_SIZE,
                "bands": shape.bands(pricing()), "svg_upload": True,
                "features": db.get("shape_features", {}),
                "max_colours": shape.max_colours(db.get("shape_features", {}))}

    picture_dir = s.data_dir / "pictures"           # customers' uploaded pictures, kept 30 days so a
    picture_dir.mkdir(parents=True, exist_ok=True)   # later "number of colours" works after a reload too

    @app.post("/api/shape/image")
    async def api_shape_image(request: Request, file: UploadFile | None = File(None), invert: str = Form(""),
                              color_count: str = Form(""), image_id: str = Form("")):
        """A customer's picture -> an SVG drawing in its own colours (as many as it really has, up to the
        shop's limit; or the number the customer picked), background removed, shown before use. A picture
        uploaded before is traced again by its `image_id` (no upload needed)."""
        import hashlib

        if file is not None:
            data = await file.read(shape.MAX_IMAGE_BYTES + 1)
            image_id = hashlib.sha256(data).hexdigest()[:24]
            if len(data) <= shape.MAX_IMAGE_BYTES:
                now = time.time()
                for old in picture_dir.glob("pic-*.bin"):
                    if now - old.stat().st_mtime > 30 * 24 * 3600:
                        old.unlink(missing_ok=True)
                (picture_dir / f"pic-{image_id}.bin").write_bytes(data)
        else:
            f = picture_dir / f"pic-{''.join(ch for ch in image_id if ch in '0123456789abcdef')[:24]}.bin"
            if not image_id or not f.exists():
                raise HTTPException(400, "התמונה המקורית כבר לא שמורה – העלו אותה שוב במסך 'עיצוב'.")
            data = f.read_bytes()
        stock = [(c.name, c.hex) for c in policy().stock_colors()]
        limit = shape.max_colours(db.get("shape_features", {}))
        want = shape.wanted_colours({"color_count": color_count}, limit)
        try:
            out = await in_pool(shape.image_to_svg, data, invert == "1", stock, limit, want)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return out | {"image_id": image_id}

    @app.post("/api/shape/svg")
    async def api_shape_svg(request: Request):
        """An uploaded SVG is checked (safe, printable, colours) before the page accepts it."""
        body = await request.json()
        stock = [(c.name, c.hex) for c in policy().stock_colors()]
        try:
            limit = shape.max_colours(db.get("shape_features", {}))
            return await in_pool(shape.check_svg_upload, str(body.get("svg", "")), stock, limit,
                                 shape.wanted_colours(body, limit))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/shape/paint")
    async def api_shape_paint(request: Request):
        """Colouring by hand: the area of the drawing at (x, y) gets the chosen filament. Without a point:
        the drawing for the colouring screen only."""
        body = await request.json()
        stock = [(c.name, c.hex) for c in policy().stock_colors()]
        limit = shape.max_colours(db.get("shape_features", {}))
        try:
            svg = shape.clean_svg(str(body.get("svg", "")), shape.MAX_DESIGN_SVG_BYTES)
            colours = [str(c) for c in (body.get("colors") or [])][:shape.MAX_SVG_COLOURS]
            if body.get("x") is None:
                want = shape.wanted_colours(body, limit) or limit
                return {"display": await in_pool(shape.paint_display, svg, stock, want)}
            return await in_pool(shape.paint_region, svg, float(body["x"]), float(body["y"]),
                                 str(body.get("color", "")), stock, limit, colours, bool(body.get("select")),
                                 lane=visitor_lane(request))
        except (ValueError, TypeError, KeyError) as e:
            raise HTTPException(400, str(e) or "לא ניתן לצבוע כאן.") from e

    @app.post("/api/shape/preview")
    async def api_shape_preview(request: Request):
        data = await request.json()
        data["_features"] = db.get("shape_features", {})       # never from the browser
        return JSONResponse(await in_pool(shape.preview, data, db.get("policy"), pricing(), icon_library(),
                                          lane=visitor_lane(request)))

    recent_orders: dict[str, tuple[float, dict]] = {}

    @app.post("/api/orders")
    async def api_order(request: Request, background: BackgroundTasks):
        body = await request.json()
        c = body.get("customer") or {}
        name, email, phone = (str(c.get(k, "")).strip()[:120] for k in ("name", "email", "phone"))
        if not name or "@" not in email or len("".join(ch for ch in phone if ch.isdigit())) < 9:
            raise HTTPException(400, "נא למלא שם, אימייל וטלפון תקינים.")
        if not c.get("terms"):
            raise HTTPException(400, "יש לאשר את תנאי השימוש.")
        customer = {"name": name, "email": email, "contact": phone, "notes": str(c.get("notes", ""))[:1000]}
        # the same order sent twice (double click, two buttons, a slow network retry) is one order
        import hashlib
        import json as _json

        dedupe = hashlib.sha256(_json.dumps([email.lower(), name, phone, customer["notes"], body.get("product"),
                                             body.get("design")], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        now = time.time()
        for k in [k for k, (t, _) in recent_orders.items() if now - t > 120]:
            recent_orders.pop(k, None)
        if dedupe in recent_orders and db.order_by_token(recent_orders[dedupe][1]["track_url"].rsplit("/", 1)[1]):
            return recent_orders[dedupe][1]
        tmp = s.data_dir / "orders" / f"tmp-{secrets.token_hex(8)}.printyz-order"
        if body.get("product") == "shape":
            design = dict(body.get("design") or {}) | {"_features": db.get("shape_features", {})}
            res = await in_pool(shape.make_order_file, design, db.get("policy"), pricing(),
                                icon_library(), customer, str(tmp), lane=visitor_lane(request))
        else:
            res = await in_pool(engine.make_order_file, body.get("design") or {}, db.get("policy"), pricing(),
                                customer, str(tmp))
        if res["errors"]:
            tmp.unlink(missing_ok=True)
            raise HTTPException(400, " ".join(res["errors"]))
        o = db.create_order(name=name, email=email, phone=phone, notes=customer["notes"],
                            marketing=bool(c.get("marketing")), summary=res["summary"], project=res["project"],
                            price=res["price"], breakdown=res["price_lines"])
        order_file = s.data_dir / "orders" / f"order-{o['id']}.printyz-order"
        tmp.rename(order_file)
        admin_url = f"{s.base_url}/admin/orders/{o['id']}"
        notify.whatsapp_owner(s, f"🛎 הזמנה חדשה #{o['num']} מ־{name}: {order_label(o)} ₪{o['price']:g}\n{admin_url}")
        background.add_task(order_emails, o, c.get("marketing"))      # after the reply: the customer never waits
        reply = {"ref": o["ref"], "track_url": f"/order/{o['token']}"}
        recent_orders[dedupe] = (now, reply)
        return reply

    def bambu_file(oid: int) -> Path:
        """The order's ready-to-print file, made once per geometry version: after a geometry fix an old
        order's file is built again from its saved design (older versions are removed)."""
        d = s.data_dir / "orders"
        f = d / f"order-{oid}_bambu_g{engine.GEOMETRY_VERSION}.3mf"
        for old in d.glob(f"order-{oid}_bambu*.3mf"):
            if old != f:
                old.unlink(missing_ok=True)
        return f

    def bambu_name(o: dict) -> str:
        t = "".join(ch for ch in o["summary"].get("text", "") if ch.isalnum())[:20] or "clicker"
        return f"printyz-{o['num']}-{t}.3mf"

    async def order_emails(o: dict, marketing) -> None:
        """Owner: picture + ready-to-print Bambu Studio 3MF + editable order file. Customer: picture + tracking."""
        import html as H
        import zipfile

        order_file = s.data_dir / "orders" / f"order-{o['id']}.printyz-order"
        with zipfile.ZipFile(order_file) as z:
            preview = z.read("preview_iso.png")
        track_url = f"{s.base_url}/order/{o['token']}"
        admin_url = f"{s.base_url}/admin/orders/{o['id']}"
        e = {k: H.escape(str(o[k] or "—")) for k in ("name", "phone", "email", "notes")}
        label = H.escape(order_label(o))
        cols = o["summary"].get("colors", {})
        colours = " · ".join(f"{lab} {H.escape(str(cols.get(k, '')))}" for k, lab in color_labels(o))
        img = ('<img src="cid:preview" alt="תצוגת הקליקר" width="520" '
               'style="max-width:100%;height:auto;border-radius:12px;background:#f3f4f6;display:block;margin:12px 0">')
        btn = ('<a href="{u}" style="display:inline-block;background:#FFAA33;color:#111;text-decoration:none;'
               'font-weight:bold;padding:12px 20px;border-radius:10px">{t}</a>')
        wrap = '<div dir="rtl" style="font-family:Arial,sans-serif;font-size:15px;line-height:1.6;color:#1f2328">{}</div>'
        if s.owner_email:
            atts = []
            try:
                f3 = bambu_file(o["id"])
                if not f3.exists():
                    await in_pool(engine.export_bambu, o["project"], str(f3))
                atts.append((bambu_name(o), f3.read_bytes(), "application/octet-stream"))
                note = "מצורף קובץ <b>מוכן להדפסה ב־Bambu Studio</b> (.3mf: פלטה 1 גוף, פלטה 2 כובעים)."
            except Exception:  # noqa: BLE001 - the order must still reach the owner
                note = "את קובץ ההדפסה מורידים מדף ההזמנה בניהול."
            if not is_shape(o):          # the desktop studio edits name clickers only
                atts.append((bambu_name(o)[:-4] + ".printyz-order", order_file.read_bytes(), "application/zip"))
                note += " מצורף גם קובץ עריכה לתוכנה במחשב."
            body = (f"<h2 style='margin:0'>הזמנה חדשה #{o['num']} ({o['ref']}) — ₪{o['price']:g}</h2>{img}"
                    f"<p><b>מוצר:</b> {label}<br>{style_line(o)}<b>צבעים:</b> {colours}<br>"
                    f"<b>לקוח:</b> {e['name']} · {e['phone']} · {e['email']}<br><b>הערות:</b> {e['notes']}<br>"
                    f"<b>דיוור:</b> {'כן' if marketing else 'לא'}</p><p>{note}</p>"
                    + btn.format(u=admin_url, t="לאישור ההזמנה"))
            notify.send_email(s, s.owner_email, f"הזמנה חדשה #{o['num']} — {o['summary'].get('text', '')} — ₪{o['price']:g}",
                              f"הזמנה חדשה #{o['num']} מ־{o['name']} ({o['phone']}, {o['email']}).\n"
                              f"מוצר: {order_label(o)}\nמחיר: ₪{o['price']:g}\nלאישור: {admin_url}\n",
                              html=wrap.format(body), attachments=atts, inline=[("preview", preview, "image/png")])
        body = (f"<h2 style='margin:0'>קיבלנו את ההזמנה שלך {o['ref']}</h2><p>שלום {e['name']},</p>{img}"
                f"<p>{label} · ₪{o['price']:g}<br>נבדוק את ההזמנה ונשלח לך אישור וקישור לתשלום.</p>"
                + btn.format(u=track_url, t="מעקב אחרי ההזמנה") + f"<p style='color:#5f6b7a'>{H.escape(s.site_name)}</p>")
        if mail_blocked(o["email"]):
            return
        notify.send_email(s, o["email"], f"קיבלנו את ההזמנה שלך {o['ref']} — {s.site_name}",
                          f"שלום {o['name']},\n\nקיבלנו את ההזמנה שלך ({order_label(o)}, "
                          f"₪{o['price']:g}).\nמעקב אחרי ההזמנה: {track_url}\n\n{s.site_name}",
                          html=wrap.format(body), inline=[("preview", preview, "image/png")])

    def _prepare_configs():                    # ready before the first visitor asks
        try:
            config()
            shape_config()
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=_prepare_configs, daemon=True).start()

    # ======================================================================== admin
    def require_admin(request: Request):
        if not request.session.get("admin"):
            raise HTTPException(303, headers={"Location": "/admin/login"})

    def check_csrf(request: Request, token: str):
        if not token or not hmac.compare_digest(token, request.session.get("csrf", "")):
            raise HTTPException(400, "Invalid form token")

    def admin_page(request: Request, name: str, **ctx):
        request.session.setdefault("csrf", secrets.token_urlsafe(16))
        ctx["csrf"] = request.session["csrf"]
        return page(request, name, **ctx)

    @app.get("/admin/login", response_class=HTMLResponse)
    def login_form(request: Request):
        return admin_page(request, "admin/login.html", error="")

    _fails: dict[str, list[float]] = {}

    @app.post("/admin/login")
    def login(request: Request, password: str = Form(...)):
        ip = request.client.host if request.client else "?"
        recent = [t for t in _fails.get(ip, []) if time.time() - t < 600]
        if len(recent) >= 8:
            return admin_page(request, "admin/login.html", error="יותר מדי ניסיונות. נסו שוב בעוד כמה דקות.")
        if s.admin_password and hmac.compare_digest(password, s.admin_password):
            request.session.clear()
            request.session["admin"] = True
            request.session["csrf"] = secrets.token_urlsafe(16)
            return RedirectResponse("/admin", 303)
        _fails[ip] = recent + [time.time()]
        return admin_page(request, "admin/login.html", error="סיסמה שגויה.")

    @app.get("/admin/logout")
    def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/", 303)

    @app.get("/admin", response_class=HTMLResponse)
    def admin_home(request: Request, status: str | None = None):
        require_admin(request)
        return admin_page(request, "admin/orders.html", orders=db.orders(status), status=status)

    @app.get("/admin/stats", response_class=HTMLResponse)
    def admin_stats(request: Request, days: int = 30):
        require_admin(request)
        days = max(1, min(365, days))
        since = time.strftime("%Y-%m-%d", time.localtime(time.time() - (days - 1) * 86400))
        return admin_page(request, "admin/stats.html", st=db.stats(since), days=days)

    @app.get("/admin/orders/{oid}", response_class=HTMLResponse)
    def admin_order(request: Request, oid: int):
        require_admin(request)
        o = db.order(oid)
        if not o:
            raise HTTPException(404)
        msg = customer_message(o)
        blocked = mail_blocked(o["email"])
        if blocked and not msg:                  # no mail goes out: WhatsApp is the way to reach them
            msg = f"שלום {o['name']}, קיבלנו את ההזמנה שלך {o['ref']}. מעקב: {s.base_url}/order/{o['token']}"
        return admin_page(request, "admin/order.html", o=o, wa=notify.wa_link(o["phone"], msg) if msg else "",
                          track=f"{s.base_url}/order/{o['token']}", mail_blocked=blocked)

    @app.get("/admin/orders/{oid}/file")
    def admin_order_file(request: Request, oid: int):
        require_admin(request)
        f = s.data_dir / "orders" / f"order-{oid}.printyz-order"
        o = db.order(oid)
        if not f.exists() or not o:
            raise HTTPException(404)
        return FileResponse(f, filename=bambu_name(o)[:-4] + ".printyz-order", media_type="application/zip")

    @app.get("/admin/orders/{oid}/bambu.3mf")
    async def admin_order_bambu(request: Request, oid: int):
        require_admin(request)
        o = db.order(oid)
        if not o:
            raise HTTPException(404)
        f = bambu_file(oid)
        if not f.exists():
            try:
                await in_pool(engine.export_bambu, o["project"], str(f))
            except Exception as e:  # noqa: BLE001 - the owner sees why, the order stays as it is
                f.unlink(missing_ok=True)
                import logging

                logging.getLogger("printyz").exception("bambu export failed for order %s", oid)
                return JSONResponse({"detail": "לא הצלחנו לבנות את קובץ ההדפסה: " + str(e).split(" / ")[0][:200]},
                                    status_code=500)
        name = bambu_name(o)
        return FileResponse(f, filename=name, media_type="application/vnd.ms-package.3dmanufacturing-3dmodel+xml")

    @app.get("/admin/orders/{oid}/preview.png")
    def admin_order_preview(request: Request, oid: int):
        require_admin(request)
        import zipfile

        f = s.data_dir / "orders" / f"order-{oid}.printyz-order"
        with zipfile.ZipFile(f) as z:
            return Response(z.read("preview_iso.png"), media_type="image/png")

    def customer_message(o: dict) -> str:
        track = f"{s.base_url}/order/{o['token']}"
        st = o["status"]
        name = o["name"]
        if st == "approved":
            pay = db.get("payment", {})
            how = (o["payment_link"] or
                   (f"בביט למספר {pay['bit_phone']} (בהערה: {o['ref']})" if pay.get("bit_phone") else "פרטים בדף המעקב"))
            return (f"שלום {name}, ההזמנה שלך {o['ref']} ({order_label(o)}) אושרה ✅\n"
                    f"לתשלום ₪{(o['final_price'] or o['price']):g}: {how}\nמעקב: {track}")
        if st == "in_production":
            return (f"שלום {name}, התשלום התקבל והקליקר שלך בייצור 🛠\n"
                    f"צפוי להיות מוכן בעוד כ־{o['ready_days'] or '?'} ימים.\nמעקב: {track}")
        if st == "ready":
            return f"שלום {name}, הקליקר שלך מוכן! 🎉\nמעקב: {track}"
        if st == "rejected":
            return f"שלום {name}, לגבי ההזמנה {o['ref']}: {o['admin_note'] or 'נשמח לדבר איתך על ההזמנה.'}"
        return ""

    def mail_blocked(email: str) -> bool:
        """Addresses the owner marked as not working: no more mails to them (and so no bounce notices)."""
        return (email or "").strip().lower() in db.get("blocked_emails", [])

    def email_customer(o: dict) -> None:
        msg = customer_message(o)
        if msg and not mail_blocked(o["email"]):
            notify.send_email(s, o["email"], f"עדכון להזמנה {o['ref']}: {STATUSES.get(o['status'])} — {s.site_name}",
                              msg + f"\n\n{s.site_name}")

    @app.post("/admin/orders/delete")
    async def admin_delete_orders(request: Request):
        """Delete selected orders (tests, rejected...) with their files. The others are renumbered."""
        require_admin(request)
        form = await request.form()
        check_csrf(request, form.get("csrf", ""))
        ids = [int(v) for v in form.getlist("ids") if str(v).isdigit()]
        n = db.delete_orders(ids)
        for oid in ids:
            (s.data_dir / "orders" / f"order-{oid}.printyz-order").unlink(missing_ok=True)
            for f in (s.data_dir / "orders").glob(f"order-{oid}_bambu*.3mf"):
                f.unlink(missing_ok=True)
        return RedirectResponse(f"/admin?deleted={n}", 303)

    @app.post("/admin/orders/{oid}")
    def admin_order_action(request: Request, oid: int, action: str = Form(...), csrf: str = Form(""),
                           final_price: str = Form(""), payment_link: str = Form(""), ready_days: str = Form(""),
                           admin_note: str = Form("")):
        require_admin(request)
        check_csrf(request, csrf)
        o = db.order(oid)
        if not o:
            raise HTTPException(404)
        f: dict = {}
        if admin_note:
            f["admin_note"] = admin_note[:1000]
        if action == "approve":
            f["final_price"] = float(final_price) if final_price else o["price"]
            f["payment_link"] = payment_link.strip()[:500] or db.get("payment", {}).get("bit_link", "")
            o = db.update_order(oid, status="approved", note="אושרה", **f)
        elif action == "reject":
            o = db.update_order(oid, status="rejected", note=admin_note or "נדחתה", **f)
        elif action == "paid":
            o = db.update_order(oid, status="paid", note="התשלום התקבל", **f)
        elif action == "production":
            f["ready_days"] = int(ready_days) if ready_days.isdigit() else None
            o = db.update_order(oid, status="in_production", note=f"בייצור, {ready_days} ימים", **f)
        elif action in ("ready", "delivered", "cancelled"):
            o = db.update_order(oid, status=action, note=STATUSES[action], **f)
        elif action == "note":
            o = db.update_order(oid, **f)
        elif action in ("block_email", "unblock_email"):
            blocked = [e for e in db.get("blocked_emails", []) if e != o["email"].strip().lower()]
            if action == "block_email":
                blocked.append(o["email"].strip().lower())
            db.put("blocked_emails", blocked)
            return RedirectResponse(f"/admin/orders/{oid}", 303)
        else:
            raise HTTPException(400)
        if action in ("approve", "reject", "production", "ready"):
            email_customer(o)
        return RedirectResponse(f"/admin/orders/{oid}", 303)

    # ---- shop settings: stock colours, pricing, contact ----------------------------------------
    @app.get("/admin/settings", response_class=HTMLResponse)
    def admin_settings(request: Request):
        require_admin(request)
        from .palette import STANDARD_PALETTE

        return admin_page(request, "admin/settings.html", pol=policy(), pr=PricingRules.from_dict(pricing()),
                          palette=STANDARD_PALETTE, mail=notify.email_status(s),
                          contact=db.get("contact", {}), fonts=engine.fonts().customer_fonts(),
                          payment=db.get("payment", {}), bands=shape.bands(pricing()),
                          features=db.get("shape_features", {}))

    @app.post("/admin/test-email")
    async def admin_test_email(request: Request, csrf: str = Form("")):
        require_admin(request)
        check_csrf(request, csrf)
        import urllib.parse

        if not s.owner_email:
            msg = "לא הוגדר PRINTYZ_OWNER_EMAIL בקובץ ההגדרות בשרת."
        elif s.email_backend != "smtp" or not s.smtp_host:
            msg = "שליחת מיילים לא מוגדרת (PRINTYZ_SMTP_HOST ריק)."
        else:
            try:
                await asyncio.to_thread(notify.deliver, s, s.owner_email, f"בדיקת מייל — {s.site_name}",
                                        "אם קיבלת את המייל הזה, שליחת המיילים מהאתר עובדת.")
                msg = "ok"
            except Exception as e:  # noqa: BLE001
                msg = notify.explain_error(e)
        return RedirectResponse("/admin/settings?mailtest=" + urllib.parse.quote(msg), 303)

    @app.post("/admin/settings/palette")
    def admin_add_palette(request: Request, csrf: str = Form("")):
        require_admin(request)
        check_csrf(request, csrf)
        from .palette import add_standard_palette

        pol = policy()
        n = add_standard_palette(pol)
        db.put("policy", pol.to_dict())
        return RedirectResponse(f"/admin/settings?palette={n}", 303)

    @app.post("/admin/settings")
    async def admin_settings_save(request: Request):
        require_admin(request)
        form = await request.form()
        check_csrf(request, form.get("csrf", ""))
        pol = policy()
        names, hexes, stock = form.getlist("color_name"), form.getlist("color_hex"), set(form.getlist("color_stock"))
        pol.colors = [FilamentColor(n.strip()[:40], h.upper()[:7], str(i) in stock)
                      for i, (n, h) in enumerate(zip(names, hexes)) if n.strip() and h.startswith("#")]
        if form.get("new_color_name", "").strip():
            pol.colors.append(FilamentColor(form["new_color_name"].strip()[:40], form.get("new_color_hex", "#9AA0A6").upper()))
        for k in ("textures", "keycap_styles", "layouts", "legend_modes"):
            v = form.getlist(k)
            if v:
                setattr(pol, k, v)
        pol.max_keys = max(1, min(10, int(form.get("max_keys", pol.max_keys))))
        pol.keychain = "keychain" in form
        pol.symbols_allowed = "symbols_allowed" in form
        stock_hex = [c.hex for c in pol.stock_colors()]
        def lum(h: str) -> float:
            r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        for k in ("default_body", "default_cap", "default_legend"):
            if form.get(k) in stock_hex:
                setattr(pol, k, form[k])
            elif stock_hex and getattr(pol, k).upper() not in {h.upper() for h in stock_hex}:
                # never default to a colour that is out of stock; legends get the stock colour that
                # stands out most against the caps, so the letters stay readable
                setattr(pol, k, max(stock_hex, key=lambda h: abs(lum(h) - lum(pol.default_cap)))
                        if k == "default_legend" else stock_hex[0])
        fams = set(form.getlist("font_family"))
        if fams:                                        # nothing ticked = keep the current list
            pol.fonts = [f.id for f in engine.fonts().customer_fonts() if f.family in fams]
        pol.shop_name = form.get("shop_name", pol.shop_name)[:60]
        db.put("policy", pol.to_dict())
        pr = PricingRules.from_dict({k: form.get(f"price_{k}", v) for k, v in PricingRules().to_dict().items()})
        prd = pr.to_dict()
        bands = []
        for i in range(4):
            try:
                bands.append([float(form.get(f"band_size_{i}", "")), float(form.get(f"band_price_{i}", ""))])
            except ValueError:
                continue
        prd["shape_bands"] = shape.bands({"shape_bands": bands})
        db.put("pricing", prd)
        db.put("contact", {k: form.get(f"contact_{k}", "")[:2000 if k == "about" else 200] for k in
                           ("phone", "whatsapp", "email", "instagram", "facebook", "about",
                            "legal_name", "business_id", "city", "delivery", "production_days")})
        db.put("payment", {k: form.get(f"pay_{k}", "").strip()[:300] for k in ("bit_phone", "bit_link", "note")})
        db.put("shape_features", {"bottom_text": "feat_bottom_text" in form,
                                  "max_colours": 3 if form.get("feat_max_colours") == "3" else 4})
        return RedirectResponse("/admin/settings?saved=1", 303)

    # ---- icon library (shape clicker) --------------------------------------------------------
    @app.get("/admin/icons", response_class=HTMLResponse)
    def admin_icons(request: Request, error: str = ""):
        require_admin(request)
        from printyz_clicker.geometry.symbols import SYMBOL_CATEGORIES

        cats = {k: v[0] for k, v in SYMBOL_CATEGORIES.items()} | {"more": "עוד"}
        return admin_page(request, "admin/icons.html", icons=icon_library(), cats=cats, error=error)

    @app.post("/admin/icons")
    async def admin_icons_save(request: Request, csrf: str = Form(""), name: str = Form(""),
                               category: str = Form("more"), file: UploadFile | None = File(None),
                               delete: str = Form("")):
        require_admin(request)
        check_csrf(request, csrf)
        lib = icon_library()
        if delete:
            db.put("shape_icons", [i for i in lib if i["id"] != delete])
            return RedirectResponse("/admin/icons", 303)
        import urllib.parse as U

        try:
            if not file or not file.filename:
                raise ValueError("בחרו קובץ SVG.")
            svg = shape.clean_svg((await file.read(shape.MAX_SVG_BYTES + 1)).decode("utf-8", "replace"))
            thumb = await in_pool(shape.svg_thumb, svg)
        except ValueError as e:
            return RedirectResponse("/admin/icons?error=" + U.quote(str(e)), 303)
        lib.append({"id": secrets.token_hex(4), "name": (name.strip() or "אייקון")[:40],
                    "category": category[:20], "svg": svg, "thumb": thumb})
        db.put("shape_icons", lib)
        return RedirectResponse("/admin/icons", 303)

    # ---- gallery ------------------------------------------------------------------------------
    @app.get("/admin/products", response_class=HTMLResponse)
    def admin_products(request: Request):
        require_admin(request)
        return admin_page(request, "admin/products.html", products=db.products(False))

    @app.post("/admin/products")
    async def admin_product_save(request: Request, csrf: str = Form(""), pid: str = Form(""), title: str = Form(...),
                                 description: str = Form(""), price: str = Form(""), visible: str = Form(""),
                                 images: list[UploadFile] = File(default=[]), delete: str = Form("")):
        require_admin(request)
        check_csrf(request, csrf)
        if delete and pid:
            db.delete_product(int(pid))
            return RedirectResponse("/admin/products", 303)
        current = db.product(int(pid))["images"] if pid else []
        for up in images:
            if up.filename:
                current.append(await save_image(up))
        db.save_product(int(pid) if pid else None, title=title[:120], description=description[:4000],
                        price=price[:40], visible=int(bool(visible)), images=current)
        return RedirectResponse("/admin/products", 303)

    async def save_image(up: UploadFile) -> str:
        from PIL import Image

        data = await up.read()
        if len(data) > 12 * 1024 * 1024:
            raise HTTPException(400, "Image too large (max 12 MB)")
        try:
            img = Image.open(io.BytesIO(data))
            img = img.convert("RGB")
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, "Not an image") from e
        img.thumbnail((1600, 1600))
        name = f"{secrets.token_hex(8)}.jpg"
        img.save(s.data_dir / "uploads" / name, "JPEG", quality=85, optimize=True)
        return name

    # ---- updates (posts) ----------------------------------------------------------------------
    @app.get("/admin/posts", response_class=HTMLResponse)
    def admin_posts(request: Request):
        require_admin(request)
        return admin_page(request, "admin/posts.html", posts=db.posts(False))

    @app.post("/admin/posts")
    def admin_post_save(request: Request, csrf: str = Form(""), pid: str = Form(""), title: str = Form(""),
                        body: str = Form(""), visible: str = Form(""), delete: str = Form("")):
        require_admin(request)
        check_csrf(request, csrf)
        if delete and pid:
            db.delete_post(int(pid))
        elif title.strip():
            db.save_post(int(pid) if pid else None, title[:200], body[:6000], bool(visible))
        return RedirectResponse("/admin/posts", 303)

    # ---- marketing list -----------------------------------------------------------------------
    @app.get("/admin/subscribers", response_class=HTMLResponse)
    def admin_subs(request: Request):
        require_admin(request)
        return admin_page(request, "admin/subscribers.html", subs=db.subscribers())

    @app.get("/admin/subscribers.csv")
    def admin_subs_csv(request: Request):
        require_admin(request)
        import csv

        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["name", "email", "phone"])
        for r in db.subscribers():                 # neutralise spreadsheet formulas
            w.writerow([("'" + v) if str(v)[:1] and str(v)[0] in "=+-@" else v for v in (r["name"], r["email"], r["phone"])])
        rows = [buf.getvalue()]
        return Response("\ufeff" + rows[0], media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=subscribers.csv"})

    @app.get("/contact", response_class=HTMLResponse)
    def contact_page(request: Request):
        return page(request, "contact.html", sent=request.query_params.get("sent"), error="")

    _contact_hits: dict[str, list[float]] = {}

    @app.post("/contact", response_class=HTMLResponse)
    def contact_send(request: Request, name: str = Form(""), email: str = Form(""), message: str = Form(""),
                     website: str = Form("")):
        ip = request.client.host if request.client else "?"
        recent = [t for t in _contact_hits.get(ip, []) if time.time() - t < 3600]
        name, email, message = name.strip()[:120], email.strip()[:200], message.strip()[:4000]
        if website:                                     # hidden field: only robots fill it
            return RedirectResponse("/contact?sent=1", 303)
        if len(recent) >= 5:
            return page(request, "contact.html", sent=None, error="נשלחו כבר כמה פניות. נסו שוב בעוד שעה.")
        if not name or "@" not in email or len(message) < 2:
            return page(request, "contact.html", sent=None, error="נא למלא שם, אימייל ותוכן הפנייה.")
        _contact_hits[ip] = recent + [time.time()]
        if s.owner_email:
            notify.send_email(s, s.owner_email, f"פנייה מהאתר — {name}",
                              f"פנייה חדשה מהאתר\n\nשם: {name}\nאימייל: {email}\n\n{message}\n\n"
                              f"(לחיצה על 'השב' עונה ישירות ל־{email})", reply_to=email)
        return RedirectResponse("/contact?sent=1", 303)

    # registered last: a catch-all path must not shadow /admin
    @app.get("/{doc}", response_class=HTMLResponse)
    def legal(request: Request, doc: str):
        if doc not in ("accessibility", "privacy", "terms"):
            raise HTTPException(404)
        return page(request, f"{doc}.html")

    def _prime() -> None:
        """Both configurators' settings are ready before the first visitor asks (after an update too)."""
        for name, make in (("shape_config", make_shape_config), ("config", make_config)):
            try:
                memo(name, make)
            except Exception:  # noqa: BLE001 - a visitor's request will build it (and show the error)
                pass

    if workers is None:
        threading.Thread(target=_prime, name="prime-config", daemon=True).start()
    return app


def is_shape(o: dict) -> bool:
    return (o.get("summary") or {}).get("product") == "shape"


def order_label(o: dict) -> str:
    """One readable line for any order (emails, admin, tracking page)."""
    sm = o.get("summary") or {}
    if sm.get("product") == "shape":
        under = f" · בתחתית: “{sm['bottom_text']}”" if sm.get("bottom_text") else ""
        return f"קליקר צורה {sm.get('shape', '')} {sm.get('size', 0):g} מ״מ — “{sm.get('text', '')}”{under}"
    return f"קליקר “{sm.get('text', '')}” · {sm.get('key_count', '')} מקשים"


def style_line(o: dict) -> str:
    """'סגנון: ...' for the order mail (escaped), or "" for name clickers."""
    import html as H

    sm = o.get("summary") or {}
    if not sm.get("style"):
        return ""
    font = f" · גופן: {H.escape(sm['font_name'])}" if sm.get("font_name") else ""
    return f"<b>סגנון:</b> {H.escape(sm['style'])}{font}<br>"


def color_labels(o: dict) -> tuple:
    if is_shape(o):
        return (("body", "גוף"), ("cap", "משטח"), ("legend", "עיצוב"))
    return (("body", "גוף"), ("cap", "כובעים"), ("legend", "אותיות"))


def __getattr__(name):            # `uvicorn printyz_web.app:app` creates the app lazily
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
