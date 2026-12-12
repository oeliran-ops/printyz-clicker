"""Website: configurator API builds REAL geometry, order flow, admin workflow, notifications, security."""

from __future__ import annotations

import base64
from pathlib import Path
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from printyz_web import notify  # noqa: E402
from printyz_web.app import create_app  # noqa: E402
from printyz_web.settings import Settings  # noqa: E402

pytestmark = pytest.mark.slow

DESIGN = {"text": "אבג", "mode": "flush", "layout": {"style": "row"}, "keycap": "standard", "texture": "smooth",
          "keychain": {"enabled": False}, "colors": {}, "extras": []}
CUSTOMER = {"name": "בדיקה", "email": "test@example.com", "phone": "050-1234567", "notes": "",
            "marketing": True, "terms": True}


_n = [0]


def new_customer() -> dict:
    """The test customer; each call is a separate order (identical orders within 2 minutes are one order)."""
    _n[0] += 1
    return CUSTOMER | {"notes": f"test {_n[0]}"}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("site")
    s = Settings(data_dir=d, admin_password="secret-test-pw", secret_key="k" * 32, email_backend="memory",
                 owner_email="owner@example.com", base_url="http://testserver")
    s.__post_init__()
    app = create_app(s, workers=ThreadPoolExecutor(1))
    with TestClient(app) as c:
        c.settings = s
        yield c


def login(c):
    r = c.post("/admin/login", data={"password": "secret-test-pw"}, follow_redirects=False)
    assert r.status_code == 303
    page = c.get("/admin").text
    return re.search(r'name="csrf" value="([^"]+)"', c.get("/admin/settings").text).group(1), page


def test_public_pages(client):
    for path in ("/", "/gallery", "/clicker", "/privacy", "/terms", "/accessibility", "/static/js/clicker.js",
                 "/static/favicon.png"):
        assert client.get(path).status_code == 200, path
    assert client.get("/nope").status_code == 404


def test_config_lists_only_stock_and_prices(client):
    cfg = client.get("/api/config").json()
    assert cfg["colors"] and all(c["hex"].startswith("#") for c in cfg["colors"])
    assert cfg["pricing"]["per_key"] == 5.5 and cfg["pricing"]["keychain_extra"] == 1.0
    assert cfg["keycaps"] == ["standard", "low_profile"] and cfg["modes"] == ["flush"]
    assert cfg["fonts"] and cfg["max_keys"] <= 10


def test_preview_builds_real_meshes_and_prices(client):
    r = client.post("/api/preview", json=DESIGN).json()
    assert r["errors"] == []
    assert r["price"] == 16.5                      # 3 keys x 5.5
    assert len(r["keys"]) == 3
    body = [p for p in r["parts"] if p["role"] == "body"][0]
    pos = np.frombuffer(base64.b64decode(body["positions"]), np.float32).reshape(-1, 3)
    idx = np.frombuffer(base64.b64decode(body["indices"]), np.uint32)
    assert len(pos) > 100 and idx.max() < len(pos)


def test_preview_rejects_too_many_keys_and_unlisted_colour(client):
    r = client.post("/api/preview", json=DESIGN | {"text": "אבגדהוזחטיכל"}).json()
    assert r["errors"] and r["parts"] == []        # never silently truncated
    r = client.post("/api/preview", json=DESIGN | {"colors": {"body": "#123456"}}).json()
    body = [p for p in r["parts"] if p["role"] == "body"][0]
    assert body["color"].upper() != "#123456"      # forced back to a stock colour


def test_order_requires_contact_and_terms(client):
    r = client.post("/api/orders", json={"design": DESIGN, "customer": CUSTOMER | {"terms": False}})
    assert r.status_code == 400
    r = client.post("/api/orders", json={"design": DESIGN, "customer": CUSTOMER | {"email": "bad"}})
    assert r.status_code == 400


def test_full_order_flow(client):
    notify.OUTBOX.clear()
    r = client.post("/api/orders", json={"design": DESIGN, "customer": new_customer()})
    assert r.status_code == 200, r.text
    track = r.json()["track_url"]
    oid = client.app.state.db.order_by_token(r.json()["track_url"].rsplit("/", 1)[1])["id"]
    f = client.settings.data_dir / "orders" / f"order-{oid}.printyz-order"
    with zipfile.ZipFile(f) as z:
        assert "project.printyz.json" in z.namelist()
    to = [m["to"] for m in notify.OUTBOX]
    assert "owner@example.com" in to and "test@example.com" in to
    owner = [m for m in notify.OUTBOX if m["to"] == "owner@example.com"][0]
    assert any(a.endswith(".3mf") for a in owner["attachments"])           # ready to print in Bambu Studio
    assert any(a.endswith(".printyz-order") for a in owner["attachments"])
    assert owner["inline"] == ["preview"] and 'cid:preview' in owner["html"]
    cust = [m for m in notify.OUTBOX if m["to"] == "test@example.com"][0]
    assert cust["inline"] == ["preview"] and "/order/" in cust["html"]
    assert "ממתינה לאישור" in client.get(track).text

    # admin is protected
    assert client.get(f"/admin/orders/{oid}", follow_redirects=False).status_code == 303
    csrf, listing = login(client)
    assert f"#{oid}" in listing
    # CSRF required
    assert client.post(f"/admin/orders/{oid}", data={"action": "approve"}).status_code == 400

    notify.OUTBOX.clear()
    client.post(f"/admin/orders/{oid}", data={"action": "approve", "csrf": csrf, "final_price": "20",
                                              "payment_link": "https://pay.example/abc"})
    page = client.get(track).text
    assert "https://pay.example/abc" in page and "₪20" in page
    assert notify.OUTBOX and "https://pay.example/abc" in notify.OUTBOX[-1]["body"]
    assert "wa.me/972501234567" in client.get(f"/admin/orders/{oid}").text

    client.post(f"/admin/orders/{oid}", data={"action": "paid", "csrf": csrf})
    client.post(f"/admin/orders/{oid}", data={"action": "production", "csrf": csrf, "ready_days": "4"})
    assert "4 ימים" in client.get(track).text
    assert client.get(f"/admin/orders/{oid}/file").status_code == 200
    assert client.get(f"/admin/orders/{oid}/preview.png").headers["content-type"] == "image/png"

    subs = client.get("/admin/subscribers.csv").text
    assert "test@example.com" in subs


def test_admin_settings_change_prices_immediately(client):
    csrf, _ = login(client)
    page = client.get("/admin/settings").text
    form = {"csrf": csrf, "price_per_key": "7", "max_keys": "10", "keychain": "on", "symbols_allowed": "on"}
    names = re.findall(r'name="color_name" value="([^"]*)"', page)
    hexes = re.findall(r'name="color_hex" value="([^"]*)"', page)
    data = form | {"color_name": names, "color_hex": hexes, "color_stock": [str(i) for i in range(len(names))]}
    assert client.post("/admin/settings", data=data, follow_redirects=False).status_code == 303
    assert client.get("/api/config").json()["pricing"]["per_key"] == 7.0
    assert client.post("/api/preview", json=DESIGN).json()["price"] == 21.0


def test_wrong_password_rejected(client):
    c2 = TestClient(client.app)
    r = c2.post("/admin/login", data={"password": "nope"})
    assert "סיסמה שגויה" in r.text
    assert c2.get("/admin", follow_redirects=False).status_code == 303


def test_admin_adds_standard_palette(client):
    csrf, _ = login(client)
    assert client.post("/admin/settings/palette", data={"csrf": "bad"}).status_code == 400
    r = client.post("/admin/settings/palette", data={"csrf": csrf}, follow_redirects=False)
    assert r.status_code == 303
    cfg = client.get("/api/config").json()
    hexes = {c["hex"].upper() for c in cfg["colors"]}
    assert {"#C62828", "#1E5BD8", "#FF6F00", "#2E7D32", "#000000"} <= hexes
    assert len(cfg["colors"]) >= 16
    # a newly added colour really builds into the body
    body = [p for p in client.post("/api/preview", json=DESIGN | {"colors": {"body": "#1E5BD8"}}).json()["parts"]
            if p["role"] == "body"][0]
    assert body["color"].upper() == "#1E5BD8"
    # running it twice adds nothing
    client.post("/admin/settings/palette", data={"csrf": csrf})
    assert len(client.get("/api/config").json()["colors"]) == len(cfg["colors"])


def test_defaults_fall_back_to_stock_and_readable_legend(client):
    csrf, _ = login(client)
    # only black and red in stock; legend default (yellow) disappears
    data = {"csrf": csrf, "max_keys": "10", "keychain": "on", "symbols_allowed": "on",
            "color_name": ["שחור", "אדום", "צהוב"], "color_hex": ["#2B2B2B", "#C62828", "#FFD400"],
            "color_stock": ["0", "1"], "default_cap": "#2B2B2B"}
    assert client.post("/admin/settings", data=data, follow_redirects=False).status_code == 303
    d = client.get("/api/config").json()["defaults"]
    stock = {c["hex"] for c in client.get("/api/config").json()["colors"]}
    assert set(d.values()) <= stock
    assert d["legend"].upper() != d["cap"].upper()          # letters never vanish into the caps
    assert client.get("/api/config").json()["keychain"] is True


def test_admin_test_email_reports_errors(client, monkeypatch):
    import smtplib

    csrf, _ = login(client)
    s = client.settings
    page = client.get("/admin/settings").text
    assert "שליחת מייל בדיקה" in page
    monkeypatch.setattr(s, "email_backend", "smtp")
    monkeypatch.setattr(s, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(s, "smtp_user", "shop@example.com")
    monkeypatch.setattr(s, "smtp_password", "abcd efgh ijkl mnop")

    def bad(*a, **k):
        raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")
    monkeypatch.setattr(notify, "deliver", bad)
    r = client.post("/admin/test-email", data={"csrf": csrf})
    assert "Gmail" in r.text and "המייל לא נשלח" in r.text
    assert "abcd" not in r.text                                    # the password is never shown

    sent = []
    monkeypatch.setattr(notify, "deliver", lambda st, to, subj, body, *a, **k: sent.append(to))
    r = client.post("/admin/test-email", data={"csrf": csrf})
    assert sent == ["owner@example.com"] and "מייל בדיקה נשלח" in r.text


def test_admin_downloads_bambu_project(client):
    r = client.post("/api/orders", json={"design": DESIGN, "customer": new_customer()})
    oid = client.app.state.db.order_by_token(r.json()["track_url"].rsplit("/", 1)[1])["id"]
    login(client)
    f = client.get(f"/admin/orders/{oid}/bambu.3mf")
    assert f.status_code == 200 and ".3mf" in f.headers["content-disposition"]
    import io
    with zipfile.ZipFile(io.BytesIO(f.content)) as z:
        names = z.namelist()
        assert "3D/3dmodel.model" in names and "Metadata/project_settings.config" in names
        assert "Metadata/model_settings.config" in names


def test_email_message_has_inline_picture_and_attachments(monkeypatch):
    import smtplib

    sent = {}

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): pass
        def login(self, u, p): sent["login"] = (u, p)
        def send_message(self, m): sent["msg"] = m

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    s = Settings(data_dir=Path("/tmp/printyz-mailtest"), smtp_host="smtp.example.com", smtp_user="u@gmail.com",
                 smtp_password="abcd efgh ijkl mnop")
    png = b"\x89PNG\r\n\x1a\nfake"
    notify.deliver(s, "o@example.com", "s", "plain", "<img src='cid:preview'>",
                   [("a.3mf", b"zip", "application/octet-stream")], [("preview", png, "image/png")])
    m = sent["msg"]
    assert sent["login"] == ("u@gmail.com", "abcdefghijklmnop")             # spaces removed
    kinds = [part.get_content_type() for part in m.walk()]
    assert "multipart/related" in kinds and "image/png" in kinds and "text/html" in kinds
    assert any(part.get_filename() == "a.3mf" for part in m.walk())
    assert any(part.get("Content-ID") == "<preview>" for part in m.walk())


def test_customer_never_sees_the_internal_order_count(client):
    notify.OUTBOX.clear()
    r = client.post("/api/orders", json={"design": DESIGN, "customer": new_customer()})
    assert "id" not in r.json() and r.json()["ref"].startswith("PZ-")
    o = client.app.state.db.order_by_token(r.json()["track_url"].rsplit("/", 1)[1])
    page = client.get(r.json()["track_url"]).text
    assert o["ref"] in page and f"#{o['id']}" not in page
    cust = [m for m in notify.OUTBOX if m["to"] == CUSTOMER["email"]][0]
    assert o["ref"] in cust["subject"] and f"#{o['id']}" not in cust["subject"] + cust["body"] + cust["html"]


def test_admin_deletes_orders_and_renumbers(client):
    db = client.app.state.db
    tok = lambda r: r.json()["track_url"].rsplit("/", 1)[1]           # noqa: E731
    made = [db.order_by_token(tok(client.post("/api/orders", json={"design": DESIGN, "customer": new_customer()})))
            for _ in range(3)]
    before = {o["id"]: o["num"] for o in db.orders()}
    csrf, _ = login(client)
    assert client.post("/admin/orders/delete", data={"ids": [str(made[0]["id"])]}).status_code == 400   # CSRF
    gone = [made[0]["id"], made[1]["id"]]
    r = client.post("/admin/orders/delete", data={"csrf": csrf, "ids": [str(i) for i in gone]}, follow_redirects=False)
    assert r.status_code == 303
    assert db.order(gone[0]) is None and db.order(gone[1]) is None
    assert not (client.settings.data_dir / "orders" / f"order-{gone[0]}.printyz-order").exists()
    nums = [o["num"] for o in sorted(db.orders(), key=lambda o: o["created"])]
    assert nums == list(range(1, len(nums) + 1))                       # numbering has no gaps
    assert db.order(made[2]["id"])["num"] == before[made[2]["id"]] - 2
    assert client.get(made[2]["token"] and f"/order/{made[2]['token']}").status_code == 200
    assert client.get(f"/order/{made[0]['token']}").status_code == 404


def test_arrows_wasd_and_grid_layouts(client):
    r = client.post("/api/preview", json=DESIGN | {"text": "שלום", "layout": {"style": "arrows"}}).json()
    assert r["errors"] == [] and [k["value"] for k in r["keys"]] == ["arrow_up", "arrow_left", "arrow_down", "arrow_right"]
    r = client.post("/api/preview", json=DESIGN | {"text": "שלום", "layout": {"style": "wasd"}}).json()
    assert r["errors"] == [] and [k["value"] for k in r["keys"]] == ["W", "A", "S", "D"]
    r = client.post("/api/preview", json=DESIGN | {"text": "אלירן", "layout": {"style": "grid", "rows": 2}}).json()
    assert r["errors"] == [] and len(r["keys"]) == 5
    caps = [p for p in r["parts"] if p["role"] == "cap"]
    assert len(caps) == 6                                   # 2x3 grid: the free cell gets a blank key


def test_keychain_adds_one_shekel():
    from printyz_web.pricing import PricingRules, price
    from printyz_web.engine import sanitize
    from printyz_clicker.config.customer_policy import CustomerPolicy

    p, _ = sanitize(DESIGN | {"keychain": {"enabled": True}}, CustomerPolicy())
    total, lines = price(p, PricingRules())
    assert total == 3 * 5.5 + 1.0 and any("מחזיק" in label for label, _ in lines)


def test_one_time_update_of_live_settings(tmp_path):
    from printyz_web.db import DB

    s = Settings(data_dir=tmp_path, admin_password="x", secret_key="k" * 32, email_backend="memory")
    db = DB(s.db_path)                                  # a live site from before the change
    db.put("pricing", {"per_key": 6.0, "keychain_extra": 0.0, "base": 0.0})
    db.put("policy", {"keycap_styles": ["standard", "low_profile", "thocky"], "legend_modes": ["flush", "raised", "engraved"]})
    create_app(s, workers=ThreadPoolExecutor(1))
    assert db.get("pricing")["per_key"] == 5.5 and db.get("pricing")["keychain_extra"] == 1.0
    assert db.get("policy")["keycap_styles"] == ["standard", "low_profile"] and db.get("policy")["legend_modes"] == ["flush"]
    db.put("pricing", db.get("pricing") | {"per_key": 7.0})   # owner changes it later in the admin...
    create_app(s, workers=ThreadPoolExecutor(1))
    assert db.get("pricing")["per_key"] == 7.0                # ...and a restart keeps the owner's value


def test_website_fonts_are_curated(client):
    fams = {f["family"] for f in client.get("/api/config").json()["fonts"]}
    assert {"Rubik", "Heebo", "Chewy", "Sniglet", "Rowdies", "Coiny"} <= fams
    assert not fams & {"Assistant", "Alef", "Noto Sans Hebrew", "Oswald", "Teko", "Kanit", "Arvo"}
    r = client.post("/api/preview", json=DESIGN | {"text": "PRINTYZ"[:5], "font": next(
        f["id"] for f in client.get("/api/config").json()["fonts"] if f["family"] == "Sniglet")}).json()
    assert r["errors"] == []


def test_visit_statistics_are_anonymous(client):
    c2 = TestClient(client.app)
    for _ in range(3):
        c2.get("/", headers={"user-agent": "Mozilla/5.0 (iPhone) Mobile", "referer": "https://www.instagram.com/p/x"})
    c2.get("/clicker", headers={"user-agent": "Mozilla/5.0 (iPhone) Mobile"})
    c2.get("/", headers={"user-agent": "Googlebot/2.1"})                       # bots are not counted
    import time as _t
    st = client.app.state.db.stats(_t.strftime("%Y-%m-%d"))
    assert st["views"] >= 4 and st["designers"] >= 1 and st["mobile"] >= 1
    assert any(r["ref"] == "instagram.com" for r in st["refs"])
    with client.app.state.db.conn() as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(visits)")]
        assert "ip" not in cols and all(len(r[0]) == 16 for r in c.execute("SELECT visitor FROM visits"))
    login(client)
    assert "סטטיסטיקת כניסות" in client.get("/admin/stats").text


def test_bit_payment_details_reach_the_customer(client):
    csrf, _ = login(client)
    page = client.get("/admin/settings").text
    names = re.findall(r'name="color_name" value="([^"]*)"', page)
    hexes = re.findall(r'name="color_hex" value="([^"]*)"', page)
    data = {"csrf": csrf, "max_keys": "10", "keychain": "on", "symbols_allowed": "on", "color_name": names,
            "color_hex": hexes, "color_stock": [str(i) for i in range(len(names))], "pay_bit_phone": "050-1112223"}
    client.post("/admin/settings", data=data)
    r = client.post("/api/orders", json={"design": DESIGN, "customer": new_customer()})
    o = client.app.state.db.order_by_token(r.json()["track_url"].rsplit("/", 1)[1])
    notify.OUTBOX.clear()
    client.post(f"/admin/orders/{o['id']}", data={"action": "approve", "csrf": csrf})
    track = client.get(r.json()["track_url"]).text
    assert "050-1112223" in track and o["ref"] in track and "תשלום" in track
    assert "050-1112223" in notify.OUTBOX[-1]["body"]


def test_contact_form_emails_the_owner(client):
    notify.OUTBOX.clear()
    c2 = TestClient(client.app)
    assert c2.get("/contact").status_code == 200
    r = c2.post("/contact", data={"name": "דנה", "email": "dana@example.com", "message": "שאלה על הזמנה"},
                follow_redirects=False)
    assert r.status_code == 303
    m = notify.OUTBOX[-1]
    assert m["to"] == "owner@example.com" and m["reply_to"] == "dana@example.com" and "שאלה על הזמנה" in m["body"]
    n = len(notify.OUTBOX)
    c2.post("/contact", data={"name": "x", "email": "x@x.com", "message": "spam", "website": "http://spam"})
    assert len(notify.OUTBOX) == n                                   # robots filling the hidden field are ignored


def test_pages_have_link_preview_and_legal_content(client):
    home = client.get("/").text
    assert 'property="og:image"' in home and "/static/og.png" in home
    assert "גיל 8" in home and "₪5.5 לכל מקש" in home
    assert "טובין שיוצרו במיוחד" in client.get("/terms").text
    priv = client.get("/privacy").text
    assert "Hetzner" in priv and "IP" in priv


# ---------------------------------------------------------------------------------- shape clicker
SHAPE = {"shape": "heart", "size": 40, "content": "icon", "icon": "star", "colors": {},
         "keychain": {"enabled": True, "side": "bottom"}}
TRIANGLE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M12 2 L22 22 L2 22 Z"/></svg>'


def test_chooser_and_both_configurators(client):
    page = client.get("/clicker").text
    assert 'href="/clicker/shape"' in page and 'href="/clicker/name"' in page
    assert "₪15–30" in page and "לפי הגודל" in page             # one short price range up front
    assert "shape.js" in client.get("/clicker/shape").text
    assert "clicker.js" in client.get("/clicker/name").text
    for js in ("shape.js", "viewer.js", "ui.js"):
        assert client.get(f"/static/js/{js}").status_code == 200


def test_shape_config_lists_shapes_icons_and_bands(client):
    cfg = client.get("/api/shape/config").json()
    ids = {s["id"] for s in cfg["shapes"]}
    assert {"circle", "heart", "star", "magen_david"} <= ids
    assert any(c["id"] == "hanukkah" and {"chanukiah", "dreidel", "sufganiya"} <= set(c["icons"]) for c in cfg["icon_categories"])
    assert cfg["bands"][0] == [35, 15.0] and cfg["min_size"] == 20 and cfg["max_size"] == 70


@pytest.mark.parametrize("size,price", [(20, 15), (35, 15), (36, 20), (50, 20), (60, 25), (70, 30)])
def test_shape_price_follows_size_band(size, price):
    from printyz_web.shape import shape_price

    assert shape_price(size, {})[0] == price


def test_shape_preview_builds_real_parts(client):
    r = client.post("/api/shape/preview", json=SHAPE).json()
    assert r["errors"] == [] and r["price"] == 20
    roles = {p["role"] for p in r["parts"]}
    assert roles == {"body", "cap", "legend"}
    r = client.post("/api/shape/preview", json=SHAPE | {"show_switch": True, "size": 500}).json()
    assert {"switch", "stem"} <= {p["role"] for p in r["parts"]}
    assert r["size"] == 70 and r["price"] == 30                    # clamped, never trusted


def test_shape_preview_text_and_svg(client):
    r = client.post("/api/shape/preview", json=SHAPE | {"content": "text", "text": "שנה\nטובה",
                                                        "shape": "outline"}).json()
    assert r["errors"] == [] and any(p["role"] == "legend" for p in r["parts"])
    r = client.post("/api/shape/preview", json=SHAPE | {"content": "svg", "svg": TRIANGLE}).json()
    assert r["errors"] == []
    for bad in ('<!DOCTYPE svg [<!ENTITY x "y">]><svg/>', "<svg><script>alert(1)</script></svg>", "x" * 300_000):
        r = client.post("/api/shape/preview", json=SHAPE | {"content": "svg", "svg": bad}).json()
        assert r["errors"] and r["parts"] == []


def test_shape_order_flow(client):
    notify.OUTBOX.clear()
    r = client.post("/api/orders", json={"product": "shape", "design": SHAPE | {"size": 60}, "customer": new_customer()})
    assert r.status_code == 200, r.text
    o = client.app.state.db.order_by_token(r.json()["track_url"].rsplit("/", 1)[1])
    assert o["price"] == 25 and o["summary"]["product"] == "shape" and o["project"]["product"] == "shape"
    owner = [m for m in notify.OUTBOX if m["to"] == "owner@example.com"][0]
    assert any(a.endswith(".3mf") for a in owner["attachments"])
    assert not any(a.endswith(".printyz-order") for a in owner["attachments"])     # desktop edits name clickers only
    assert "קליקר צורה לב 60" in owner["html"]
    assert "קליקר צורה" in client.get(r.json()["track_url"]).text
    login(client)
    assert client.get(f"/admin/orders/{o['id']}/bambu.3mf").status_code == 200
    assert client.get(f"/admin/orders/{o['id']}/preview.png").headers["content-type"] == "image/png"


def test_admin_icon_library_and_shape_bands(client):
    csrf, _ = login(client)
    r = client.post("/admin/icons", data={"csrf": csrf, "name": "משולש", "category": "holidays"},
                    files={"file": ("t.svg", TRIANGLE.encode(), "image/svg+xml")}, follow_redirects=False)
    assert r.status_code == 303 and "error" not in r.headers["location"]
    lib = client.app.state.db.get("shape_icons")
    assert lib and lib[-1]["name"] == "משולש" and "<svg" in lib[-1]["thumb"]
    icon_id = f"custom:{lib[-1]['id']}"
    cfg = client.get("/api/shape/config").json()
    assert any(c["id"] == "holidays" and icon_id in c["icons"] for c in cfg["icon_categories"])
    assert client.post("/api/shape/preview", json=SHAPE | {"icon": icon_id}).json()["errors"] == []
    r = client.post("/admin/icons", data={"csrf": csrf, "name": "רע"},
                    files={"file": ("x.svg", b"<svg><script/></svg>", "image/svg+xml")}, follow_redirects=False)
    assert "error=" in r.headers["location"]
    client.post("/admin/icons", data={"csrf": csrf, "delete": lib[-1]["id"]})
    assert not any(i["id"] == lib[-1]["id"] for i in client.app.state.db.get("shape_icons"))

    page = client.get("/admin/settings").text
    names = re.findall(r'name="color_name" value="([^"]*)"', page)
    hexes = re.findall(r'name="color_hex" value="([^"]*)"', page)
    data = {"csrf": csrf, "max_keys": "10", "keychain": "on", "symbols_allowed": "on", "color_name": names,
            "color_hex": hexes, "color_stock": [str(i) for i in range(len(names))],
            "band_size_0": "40", "band_price_0": "18", "band_size_1": "70", "band_price_1": "28"}
    client.post("/admin/settings", data=data)
    assert client.get("/api/shape/config").json()["bands"] == [[40.0, 18.0], [70.0, 28.0]]
    assert client.post("/api/shape/preview", json=SHAPE | {"size": 45}).json()["price"] == 28


def test_customer_picture_becomes_a_printable_drawing(client):
    import io

    from PIL import Image, ImageDraw

    im = Image.new("RGB", (400, 300), "white")
    ImageDraw.Draw(im).ellipse((100, 50, 300, 250), fill=(20, 20, 20))
    buf = io.BytesIO()
    im.save(buf, "JPEG")
    r = client.post("/api/shape/image", files={"file": ("cat.jpg", buf.getvalue(), "image/jpeg")})
    assert r.status_code == 200, r.text
    svg = r.json()["svg"]
    assert svg.startswith("<svg") and r.json()["preview"].startswith("data:image/png")
    p = client.post("/api/shape/preview", json=SHAPE | {"content": "svg", "svg": svg}).json()
    assert p["errors"] == [] and any(x["role"] == "legend" for x in p["parts"])
    bad = client.post("/api/shape/image", files={"file": ("x.jpg", b"not an image", "image/jpeg")})
    assert bad.status_code == 400


def test_colourful_picture_keeps_its_details(client):
    """A cartoon on white: not one silhouette - the eyes / outline come out in their own colour."""
    import io

    from PIL import Image, ImageDraw

    im = Image.new("RGB", (500, 500), "white")
    d = ImageDraw.Draw(im)
    d.ellipse((60, 60, 440, 440), fill=(250, 205, 40), outline=(20, 20, 20), width=12)
    d.ellipse((160, 170, 220, 250), fill=(20, 20, 20))
    d.ellipse((280, 170, 340, 250), fill=(20, 20, 20))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    r = client.post("/api/shape/image", files={"file": ("face.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200, r.text
    cols = r.json()["colors"]
    assert len(cols) == 2
    p = client.post("/api/shape/preview", json=SHAPE | {"content": "svg", "svg": r.json()["svg"],
                                                       "layer_colors": cols}).json()
    assert p["errors"] == []
    assert {x["color"] for x in p["parts"] if x["role"] == "legend"} == set(cols)
    o = client.post("/api/orders", json={"product": "shape", "customer": new_customer(),
                                         "design": SHAPE | {"content": "svg", "svg": r.json()["svg"],
                                                            "layer_colors": cols}})
    assert o.status_code == 200, o.text


def test_icon_with_text_and_shape_fonts(client):
    r = client.post("/api/shape/preview", json=SHAPE | {"with_text": True, "text": "נועה", "font": "gf:rubik-700",
                                                        "size": 50}).json()
    assert r["errors"] == []
    names = {f["family"] for f in client.get("/api/shape/config").json()["fonts"]}
    assert "Rubik" in names and "Heebo" not in names                # near-duplicates left out


def test_button_top_is_thick_enough_for_an_inlay():
    from printyz_clicker.config.mechanical import SHAPE_CLICKER

    assert SHAPE_CLICKER.top >= 2.3 and SHAPE_CLICKER.shell == 1.4


COLOURFUL = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><g fill="#d11"><circle cx="50" cy="50" r="45"/></g>'
             '<rect x="20" y="40" width="60" height="20" style="fill:#fafafa"/><circle cx="50" cy="50" r="8" fill="#1060c0"/>'
             '<circle cx="85" cy="85" r="6" fill="#0a8a0a"/></svg>')


def test_colourful_svg_is_checked_and_printed_in_up_to_three_colours(client):
    r = client.post("/api/shape/svg", json={"svg": COLOURFUL})
    assert r.status_code == 200, r.text
    cols = r.json()["colors"]
    assert 2 <= len(cols) <= 3                                        # 4 colours merged into at most 3
    p = client.post("/api/shape/preview", json=SHAPE | {"content": "svg", "svg": COLOURFUL, "layer_colors": cols}).json()
    assert p["errors"] == []
    legends = [x for x in p["parts"] if x["role"] == "legend"]
    assert len(legends) == len(cols) and {x["color"] for x in legends} == set(cols)
    thin = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect x="0" y="0" width="100" height="0.5"/><rect x="0" y="20" width="100" height="20"/></svg>'
    ok = client.post("/api/shape/svg", json={"svg": thin})
    assert ok.status_code == 200                                           # thin lines are kept, not refused
    p = client.post("/api/shape/preview", json=SHAPE | {"content": "svg", "svg": ok.json()["svg"]}).json()
    assert p["errors"] == [] and any(x["role"] == "legend" for x in p["parts"])


def test_svg_with_four_colours_keeps_four():
    from printyz_web.shape import MAX_SVG_COLOURS, clean_svg, svg_color_layers

    four = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="#F2F2F2"/>'
            '<rect x="10" y="10" width="35" height="35" fill="#2B2B2B"/><rect x="55" y="10" width="35" height="35" fill="#FFD400"/>'
            '<rect x="10" y="55" width="80" height="35" fill="#D32F2F"/><circle cx="50" cy="72" r="12" fill="#1565C0"/></svg>')
    stock = [("w", "#F2F2F2"), ("k", "#2B2B2B"), ("y", "#FFD400"), ("r", "#D32F2F"), ("b", "#1565C0")]
    cols = [h for h, _ in svg_color_layers(clean_svg(four), stock)]
    assert MAX_SVG_COLOURS == 4 and len(cols) == 4 and len(set(cols)) == 4      # 5 colours -> the 4 largest


def test_same_order_twice_is_one_order(client):
    before = len(client.app.state.db.orders())
    body = {"product": "shape", "design": SHAPE | {"size": 52}, "customer": CUSTOMER | {"email": "twice@example.com"}}
    a = client.post("/api/orders", json=body).json()
    b = client.post("/api/orders", json=body).json()
    assert a["ref"] == b["ref"]
    assert len(client.app.state.db.orders()) == before + 1


def test_custom_shape_never_lets_the_design_out():
    from printyz_clicker.geometry.shape_clicker import ShapeSpec, build_shape_clicker
    from printyz_web import engine

    res = build_shape_clicker(ShapeSpec(shape="outline", size=43, content="icon", icon="star", keychain=False), engine.fonts())
    cap = next(p for p in res.parts if p.role == "cap").solid.bounding_box()
    leg = next(p for p in res.parts if p.role == "legend").solid.bounding_box()
    assert leg.min.X > cap.min.X and leg.max.X < cap.max.X and leg.min.Y > cap.min.Y and leg.max.Y < cap.max.Y


ILLUSTRATOR = '''<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">
<svg version="1.1" xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 100 100">
<style type="text/css">.st0{fill:#E30613;}.st1{fill:#FFFFFF;}</style>
<defs><clipPath id="c"><rect width="10" height="10"/></clipPath></defs>
<g transform="translate(50,50)"><circle class="st0" cx="0" cy="0" r="45"/></g>
<g transform="translate(20,40)"><rect class="st1" width="60" height="20"/></g>
<image width="10" height="10" xlink:href="data:image/png;base64,AAAA"/>
</svg>'''


def test_design_program_svg_is_cleaned_not_refused(client):
    r = client.post("/api/shape/svg", json={"svg": ILLUSTRATOR})
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["colors"]) == 2 and "תמונה" in d["note"]                  # picture inside: told, not printed
    assert "DOCTYPE" not in d["svg"] and "<image" not in d["svg"] and "<script" not in d["svg"]


def test_svg_transforms_are_applied(tmp_path):
    from printyz_clicker.geometry.symbols import svg_sketch

    f = tmp_path / "t.svg"
    f.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 20">'
                 '<g transform="translate(0,0)"><rect width="10" height="10"/></g>'
                 '<g transform="translate(80,0)"><rect width="10" height="10"/></g></svg>')
    sk, _ = svg_sketch(str(f), normalise=False)
    bb = sk.bounding_box()
    assert len(sk.faces()) == 2 and abs(bb.size.X - 90) < 0.5               # not piled up at the origin


def test_design_never_leaves_the_shape(client):
    r = client.post("/api/shape/preview", json=SHAPE | {"content": "text", "text": "Printyz", "font": "gf:rubik-700",
                                                        "scale_pct": 150, "shape": "circle", "size": 40}).json()
    assert r["errors"] == [] and r["scale_pct"] < 150                        # shrunk to what fits
    assert not any("נחתך" in w or "יוצא" in w for w in r["warnings"])


def test_bottom_text_is_a_developer_option(client):
    design = SHAPE | {"bottom_text": "Printyz", "colors": {}}
    off = client.post("/api/shape/preview", json=design).json()
    assert not any(p["role"] == "base_text" for p in off["parts"])            # switched off: ignored
    client.app.state.db.put("shape_features", {"bottom_text": True})
    try:
        on = client.post("/api/shape/preview", json=design).json()
        assert on["errors"] == [] and any(p["role"] == "base_text" for p in on["parts"])
        assert client.get("/api/shape/config").json()["features"]["bottom_text"] is True
    finally:
        client.app.state.db.put("shape_features", {})


def test_max_colours_is_a_developer_option_and_the_customer_picks_the_count(client):
    csrf, _ = login(client)
    page = client.get("/admin/settings").text
    assert 'name="feat_max_colours"' in page
    form = {"csrf": csrf, "price_per_key": "5.5", "max_keys": "10", "keychain": "on", "symbols_allowed": "on",
            "feat_max_colours": "3"}
    names = re.findall(r'name="color_name" value="([^"]*)"', page)
    hexes = re.findall(r'name="color_hex" value="([^"]*)"', page)
    data = form | {"color_name": names, "color_hex": hexes, "color_stock": [str(i) for i in range(len(names))]}
    assert client.post("/admin/settings", data=data, follow_redirects=False).status_code == 303
    try:
        assert client.get("/api/shape/config").json()["max_colours"] == 3
        two = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="#FFD400"/>'
               '<circle cx="50" cy="50" r="25" fill="#2B2B2B"/></svg>')
        r = client.post("/api/shape/svg", json={"svg": two}).json()
        assert r["detected"] == 2 and len(r["colors"]) == 2                   # its real colours, no more
        one = client.post("/api/shape/svg", json={"svg": two, "color_count": 1}).json()
        assert one["colors"] == []                                             # the customer chose one colour
        p = client.post("/api/shape/preview", json=SHAPE | {"content": "svg", "svg": two, "color_count": 1}).json()
        assert p["errors"] == [] and len([x for x in p["parts"] if x["role"] == "legend"]) == 1
    finally:
        client.app.state.db.put("shape_features", {})


def test_picture_colours_are_its_real_colours():
    """A picture is split into the colours it really has: anti-aliased edges never add a colour."""
    import io

    from PIL import Image, ImageDraw

    from printyz_web.shape import image_to_svg

    stock = [("w", "#F2F2F2"), ("k", "#2B2B2B"), ("y", "#FFD400"), ("r", "#D32F2F"), ("b", "#1565C0")]

    def picture(n):
        im = Image.new("RGB", (1600, 1600), "white")
        d = ImageDraw.Draw(im)
        d.ellipse((200, 200, 1400, 1400), fill=(250, 205, 40), outline=(20, 20, 20), width=36)
        d.ellipse((500, 560, 690, 800), fill=(20, 20, 20))
        if n >= 3:
            d.chord((480, 800, 1120, 1230), 0, 180, fill=(200, 30, 40))
        if n >= 4:
            d.ellipse((700, 320, 900, 500), fill=(30, 90, 200))
        buf = io.BytesIO()
        im.resize((600, 600), Image.LANCZOS).save(buf, "JPEG", quality=80)
        return buf.getvalue()

    for n in (2, 3, 4):
        r = image_to_svg(picture(n), False, stock, 4)
        assert r["detected"] == n and len(r["colors"]) == n, (n, r["colors"])
    assert len(image_to_svg(picture(4), False, stock, 3)["colors"]) == 3       # the shop's limit
    assert len(image_to_svg(picture(4), False, stock, 4, want=2)["colors"]) == 2   # the customer's choice
    assert len(image_to_svg(picture(2), False, stock, 4, want=4)["colors"]) <= 4


def test_picture_parts_get_the_closest_looking_filament():
    """Skin, jeans, a white shirt: each part gets the stock colour that looks closest."""
    import io

    from PIL import Image, ImageDraw, ImageFilter

    from printyz_web.shape import image_to_svg

    stock = [("w", "#F2F2F2"), ("k", "#2B2B2B"), ("y", "#FFD400"), ("g", "#A0A0A0"), ("r", "#E01010"),
             ("b", "#1E5FD9"), ("br", "#8D6E63"), ("skin", "#EBC9A0")]
    im = Image.new("RGB", (600, 900), (120, 170, 120))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((170, 300, 430, 620), 40, fill=(235, 235, 230))
    d.rectangle((210, 600, 390, 860), fill=(70, 100, 160))
    d.ellipse((230, 110, 370, 280), fill=(225, 185, 150))
    buf = io.BytesIO()
    im.filter(ImageFilter.GaussianBlur(1.2)).save(buf, "JPEG", quality=85)
    r = image_to_svg(buf.getvalue(), False, stock, 4)
    assert set(r["colors"]) == {"#F2F2F2", "#1E5FD9", "#EBC9A0"} and r["detected"] == 3


def test_specks_in_a_file_are_left_out_not_refused():
    from printyz_web.shape import MAX_PIECES, check_drawing

    dots = "".join(f'<circle cx="{5 + (i % 12) * 8}" cy="{80 + (i // 12) * 2}" r="0.08"/>' for i in range(MAX_PIECES + 20))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect x="10" y="10" width="80" height="60"/>'
           f'{dots}</svg>')
    out = check_drawing(svg)
    assert out["pieces"] == 1 and out["left_out"] >= MAX_PIECES


def test_owner_can_stop_mails_to_a_broken_address(client):
    csrf, _ = login(client)
    r = client.post("/api/orders", json={"design": DESIGN, "customer": new_customer() | {"email": "broken@example.com"}})
    o = client.app.state.db.order_by_token(r.json()["track_url"].rsplit("/", 1)[1])
    client.post(f"/admin/orders/{o['id']}", data={"action": "block_email", "csrf": csrf})
    assert "לא שולחים מיילים" in client.get(f"/admin/orders/{o['id']}").text
    notify.OUTBOX.clear()
    client.post(f"/admin/orders/{o['id']}", data={"action": "approve", "csrf": csrf, "final_price": "20"})
    assert not any(m["to"] == "broken@example.com" for m in notify.OUTBOX)      # no mail, so no bounce
    client.post("/api/orders", json={"design": DESIGN, "customer": new_customer() | {"email": "broken@example.com"}})
    assert not any(m["to"] == "broken@example.com" for m in notify.OUTBOX)      # also for her next order
    client.post(f"/admin/orders/{o['id']}", data={"action": "unblock_email", "csrf": csrf})
    assert "לא שולחים מיילים" not in client.get(f"/admin/orders/{o['id']}").text


@pytest.mark.parametrize("design,expect", [
    ({"content": "icon", "icon": "star"}, "אייקון"),
    ({"content": "icon", "icon": "star", "with_text": True, "text": "נועה", "font": "gf:rubik-700"}, "אייקון + טקסט"),
    ({"content": "text", "text": "נועה", "font": "gf:rubik-700"}, "טקסט"),
    ({"content": "svg", "svg": TRIANGLE, "svg_source": "image"}, "תמונה שהלקוח העלה"),
    ({"content": "svg", "svg": TRIANGLE, "svg_source": "svg"}, "קובץ SVG / לוגו"),
])
def test_order_says_which_design_style(client, design, expect):
    notify.OUTBOX.clear()
    r = client.post("/api/orders", json={"product": "shape", "design": SHAPE | design, "customer": new_customer()})
    assert r.status_code == 200, r.text
    o = client.app.state.db.order_by_token(r.json()["track_url"].rsplit("/", 1)[1])
    assert o["summary"]["style"].startswith(expect)
    owner = [m for m in notify.OUTBOX if m["to"] == "owner@example.com"][0]
    assert "סגנון:" in owner["html"] and expect in owner["html"]
    if "טקסט" in expect:
        assert o["summary"]["font_name"] == "Rubik"
    login(client)
    assert "סגנון:" in client.get(f"/admin/orders/{o['id']}").text


def test_shape_print_file_has_three_walls_and_is_rebuilt_per_geometry_version(client):
    import zipfile

    from printyz_web import engine

    r = client.post("/api/orders", json={"product": "shape", "design": SHAPE, "customer": new_customer()})
    o = client.app.state.db.order_by_token(r.json()["track_url"].rsplit("/", 1)[1])
    login(client)
    data = client.get(f"/admin/orders/{o['id']}/bambu.3mf").content
    import io

    cfg = zipfile.ZipFile(io.BytesIO(data)).read("Metadata/model_settings.config").decode()
    assert cfg.count('key="wall_loops" value="3"') == cfg.count("<object ") >= 2       # base and button
    orders = client.settings.data_dir / "orders"
    assert (orders / f"order-{o['id']}_bambu_g{engine.GEOMETRY_VERSION}.3mf").exists()
    (orders / f"order-{o['id']}_bambu_old.3mf").write_bytes(b"stale")
    client.get(f"/admin/orders/{o['id']}/bambu.3mf")
    assert not (orders / f"order-{o['id']}_bambu_old.3mf").exists()                   # old geometry removed


MASKED_LOGO_TEMPLATE = '''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 100 60">
<defs><mask id="m"><g><image x="0" y="0" width="100" height="30" xlink:href="data:image/png;base64,{mask}"/></g></mask></defs>
<g mask="url(#m)"><image x="0" y="0" width="100" height="30" xlink:href="data:image/png;base64,{ink}"/></g>
<g fill="#000"><rect x="10" y="35" width="80" height="20"/></g></svg>'''


def test_logo_frame_drawn_as_picture_inside_the_svg_is_printed(client):
    """Design programs often put a logo's frame / icon as a picture shown through a mask: it must be
    printed with the letters, not dropped."""
    import base64
    import io

    from PIL import Image, ImageDraw

    def png(img):
        b = io.BytesIO(); img.save(b, "PNG"); return base64.b64encode(b.getvalue()).decode()

    mask = Image.new("L", (400, 120), 0)
    ImageDraw.Draw(mask).rectangle((20, 20, 380, 100), outline=255, width=6)     # a thin frame, white = visible
    ink = Image.new("RGB", (400, 120), (0, 0, 0))
    svg = MASKED_LOGO_TEMPLATE.format(mask=png(mask), ink=png(ink))
    r = client.post("/api/shape/svg", json={"svg": svg})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["note"] == "" and d["svg"].count("<path") >= 1 and "<image" not in d["svg"]
    from printyz_clicker.geometry.symbols import svg_sketch
    import tempfile, pathlib

    with tempfile.TemporaryDirectory() as td:
        f = pathlib.Path(td) / "x.svg"; f.write_text(d["svg"])
        sk, _ = svg_sketch(str(f), normalise=False)
    bb = sk.bounding_box()
    assert bb.size.Y > 45                       # the frame (top) and the block (bottom) are both there
    p = client.post("/api/shape/preview", json=SHAPE | {"content": "svg", "svg": d["svg"]}).json()
    assert p["errors"] == []


def test_different_colours_never_share_a_filament():
    """A dark red and a red both look closest to the red filament: they still get two filaments."""
    from printyz_web.shape import clean_svg, svg_color_layers

    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="50" fill="#E01010"/>'
           '<rect y="50" width="100" height="50" fill="#901818"/></svg>')
    stock = [("w", "#F2F2F2"), ("k", "#2B2B2B"), ("r", "#E01010"), ("br", "#8D6E63")]
    cols = [h for h, _ in svg_color_layers(clean_svg(svg), stock)]
    assert len(cols) == 2 and len(set(cols)) == 2


def test_customer_colours_an_area_by_hand(client):
    """Tap an area: only the visible piece there changes colour, it becomes real geometry, the colour
    limit holds, and a colour painted over completely stops counting."""
    from printyz_web import shape as sh

    stock = [("w", "#F2F2F2"), ("k", "#2B2B2B"), ("y", "#FFD400"), ("r", "#E01010"), ("b", "#1E5FD9")]
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="#FFD400"/>'
           '<circle cx="30" cy="40" r="10" fill="#2B2B2B"/><circle cx="70" cy="40" r="10" fill="#2B2B2B"/></svg>')
    r = sh.paint_region(svg, 70, 40, "#E01010", stock, 4, ["#FFD400", "#2B2B2B"])
    assert r["colors"] == ["#FFD400", "#2B2B2B", "#E01010"] and "pz-l2" in r["display"]
    red = sh._layer_xs(dict(sh.svg_color_layers(r["svg"], stock))["#E01010"])
    assert abs(red.area() - 3.14159 * 100) < 8                       # just the right eye
    bg = sh.paint_region(r["svg"], 5, 5, "#1E5FD9", stock, 4, r["colors"])
    assert "#FFD400" not in bg["colors"] and len(bg["colors"]) == 3    # yellow is gone, eyes untouched
    left = sh.paint_region(bg["svg"], 30, 40, "#F2F2F2", stock, 3, bg["colors"])
    assert "#2B2B2B" not in left["colors"] and len(left["colors"]) == 3   # black painted over: still 3
    three = svg.replace("</svg>", '<circle cx="50" cy="80" r="8" fill="#2B2B2B"/></svg>')
    one = sh.paint_region(three, 70, 40, "#E01010", stock, 3, ["#FFD400", "#2B2B2B"])
    with pytest.raises(ValueError):
        sh.paint_region(one["svg"], 50, 80, "#1E5FD9", stock, 3, one["colors"])   # a 4th colour, limit 3
    with pytest.raises(ValueError):
        sh.paint_region(bg["svg"], 500, 500, "#F2F2F2", stock, 4, bg["colors"])  # nothing there
    # through the site, and the painted drawing builds
    have = [c["hex"] for c in client.get("/api/shape/config").json()["colors"]]   # the shop's stock now
    c0, c1, c2 = have[:3]
    two = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="{c0}"/>'
           f'<circle cx="50" cy="50" r="20" fill="{c1}"/></svg>')
    disp = client.post("/api/shape/paint", json={"svg": two}).json()
    assert disp["display"].startswith("<svg") and "pz-l1" in disp["display"]
    p = client.post("/api/shape/paint", json={"svg": two, "x": 50, "y": 50, "color": c2,
                                             "colors": [c0, c1]}).json()
    assert c2 in p["colors"] and c1 not in p["colors"]
    out = client.post("/api/shape/preview", json=SHAPE | {"content": "svg", "svg": p["svg"],
                                                         "layer_colors": p["colors"]}).json()
    assert out["errors"] == [] and {x["color"] for x in out["parts"] if x["role"] == "legend"} == set(p["colors"])


def test_shape_clicker_starts_at_the_largest_size():
    from printyz_clicker.geometry.shape_clicker import MAX_SIZE
    from printyz_web.shape import sanitize
    from printyz_clicker.config.customer_policy import CustomerPolicy

    spec, _, _ = sanitize({"shape": "heart", "content": "none"}, CustomerPolicy(), [])
    assert spec.size == MAX_SIZE
    js = (Path(__file__).parents[1] / "src/printyz_web/static/js/shape.js").read_text()
    assert "state.size = cfg.max_size" in js


def test_painted_picture_builds(client):
    """A traced picture, an area coloured by hand, then the clicker is built (no empty contours left
    by repaired faces), with the button colour chosen automatically by contrast."""
    import io
    import re as _re

    from PIL import Image, ImageDraw

    from printyz_web import shape as sh

    have = [c["hex"] for c in client.get("/api/shape/config").json()["colors"]]
    im = Image.new("RGBA", (900, 900), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((100, 100, 800, 800), fill=(20, 20, 20, 255), outline=(250, 250, 250, 255), width=40)
    d.ellipse((300, 300, 450, 420), fill=(250, 250, 250, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    r = client.post("/api/shape/image", files={"file": ("p.png", buf.getvalue(), "image/png")}).json()
    vb = [float(v) for v in _re.search(r'viewBox="([^"]+)"', r["svg"]).group(1).split()]
    sel = client.post("/api/shape/paint", json={"svg": r["svg"], "x": vb[2] * 0.6, "y": vb[3] * 0.6, "color": have[-1],
                                               "colors": r["colors"] or [have[0]], "select": True}).json()
    assert sel["region"].startswith("M")
    pr = client.post("/api/shape/paint", json={"svg": r["svg"], "x": vb[2] * 0.6, "y": vb[3] * 0.6, "color": have[-1],
                                              "colors": r["colors"] or [have[0]]}).json()
    out = client.post("/api/shape/preview", json=SHAPE | {"content": "svg", "svg": pr["svg"], "layer_colors": pr["colors"],
                                                         "colors": {"plate": "auto"}}).json()
    assert out["errors"] == [] and out["plate_color"] in have
    legends = {x["color"] for x in out["parts"] if x["role"] == "legend"}
    assert legends and (legends == set(pr["colors"]) or not pr["colors"])    # one colour: the page sets it
    assert sh.MAX_DESIGN_SVG_BYTES > len(pr["svg"])


def test_dark_figure_on_black_background_keeps_its_colours():
    """A sticker on a black background (like a phone's JPG): the black body inside the white border is
    not background; its grey shading is the same black; the small purple collar and the tan paws are
    their own colours - whatever the file's format."""
    import io

    from PIL import Image, ImageDraw, ImageFilter

    from printyz_web.shape import image_to_svg

    im = Image.new("RGB", (1200, 900), (0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((330, 120, 870, 800), fill=(250, 250, 250))                 # the sticker's white border
    d.ellipse((380, 170, 820, 750), fill=(30, 30, 30))                    # black body
    d.ellipse((520, 300, 700, 520), fill=(62, 62, 62))                    # grey shading on the body
    d.rectangle((440, 300, 760, 330), fill=(95, 45, 120))                 # purple collar
    d.ellipse((420, 620, 540, 720), fill=(195, 140, 70))                  # tan paws
    d.ellipse((640, 640, 760, 730), fill=(195, 140, 70))
    stock = [("w", "#F2F2F2"), ("k", "#2B2B2B"), ("g", "#A0A0A0"), ("o", "#E67E22"), ("p", "#6A1B9A"),
             ("s", "#EBC9A0"), ("b", "#8D6E63")]
    results = []
    for fmt, q in (("JPEG", 90), ("JPEG", 55), ("PNG", None)):
        buf = io.BytesIO()
        img = im.filter(ImageFilter.GaussianBlur(1.2))
        img.save(buf, fmt, **({"quality": q} if q else {}))
        results.append(sorted(image_to_svg(buf.getvalue(), False, stock, 4)["colors"]))
    assert results[0] == results[1] == results[2] == sorted(["#2B2B2B", "#F2F2F2", "#E67E22", "#6A1B9A"])


def test_no_thin_dark_rim_around_a_sticker():
    """The soft edge between a sticker's white border and a black background is not a colour of its own:
    no thin dark ring is left around the drawing (it could not be printed)."""
    import io

    from PIL import Image, ImageDraw, ImageFilter

    from printyz_web import shape as sh

    im = Image.new("RGB", (1000, 1000), (0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((200, 150, 800, 850), fill=(250, 250, 250))
    d.ellipse((260, 210, 740, 790), fill=(30, 30, 30))
    d.ellipse((420, 380, 580, 540), fill=(230, 130, 40))
    buf = io.BytesIO()
    im.filter(ImageFilter.GaussianBlur(1.5)).save(buf, "JPEG", quality=80)
    stock = [("w", "#F2F2F2"), ("k", "#2B2B2B"), ("o", "#E67E22")]
    r = sh.image_to_svg(buf.getvalue(), False, stock, 4)
    black = dict(sh.svg_color_layers(r["svg"], stock))["#2B2B2B"]
    pieces = [pc for pc in sh._layer_xs(black).decompose() if pc.area() > 50]
    assert len(pieces) == 1                       # the body only - no ring around the white border


def test_new_fonts_are_offered_and_marked_hebrew_only(client):
    fonts = {f["family"]: f for f in client.get("/api/shape/config").json()["fonts"]}
    for fam in ("סת״ם אשכנזי", "סת״ם ספרדי", "Keter YG", "Frank Ruhl Libre", "Noto Rashi Hebrew", "Baloo 2"):
        assert fam in fonts, fam
    assert fonts["סת״ם אשכנזי"]["hebrew"] and fonts["סת״ם אשכנזי"]["latin"] is False
    assert fonts["Rubik"]["latin"] is True
    stam = fonts["סת״ם אשכנזי"]["id"]
    r = client.post("/api/shape/preview", json=SHAPE | {"content": "icon_text", "with_text": True, "text": "חנוכה\nשמח",
                                                       "font": stam, "text_layout": "around"}).json()
    assert r["errors"] == []


def test_design_fills_the_shape_up_to_1_2_mm_from_its_edge(client):
    """New designs: 100 % = as big as fits EDGE_MARGIN (1.2 mm) inside the button's edge (the default)."""
    from printyz_web import shape as sh
    from printyz_clicker.config.customer_policy import CustomerPolicy
    from printyz_clicker.geometry.shape_clicker import EDGE_MARGIN

    spec, svg, _ = sh.sanitize(SHAPE | {"content": "icon", "icon": "magen_david"}, CustomerPolicy(), [])
    assert spec.scale_ref == "max" and spec.scale_pct == 100
    res = sh._build(spec, svg)
    cap = next(p for p in res.parts if p.role == "cap").solid
    top = cap.bounding_box().max.Z
    edge = max((f for f in cap.faces() if abs(f.center().Z - top) < 1e-3 and f.normal_at().Z > 0.9), key=lambda f: f.area)
    E = np.array([(v.X, v.Y) for v in edge.outer_wire().positions([i / 600 for i in range(600)])])
    C = np.array([(v.X, v.Y) for p in res.parts if p.role == "legend" for f in p.solid.faces() if f.normal_at().Z > 0.9
                  for v in f.outer_wire().positions([i / 300 for i in range(300)])])
    gap = min(np.min(np.hypot(E[:, 0] - x, E[:, 1] - y)) for x, y in C)
    assert EDGE_MARGIN - 0.1 < gap < EDGE_MARGIN + 0.3
    assert sh.project_dict(spec, svg)["spec"]["scale_ref"] == "max"     # kept with the order


def _cartoon_with_label(gap: int = 0) -> bytes:
    """A cartoon like a name sticker: pale skin, a white shirt and a white name label with blue letters,
    all outlined in thin black lines, on a white background. `gap` px: a break in the label's border."""
    import io

    from PIL import Image, ImageDraw

    im = Image.new("RGB", (900, 1100), "white")
    d = ImageDraw.Draw(im)
    d.ellipse((250, 80, 650, 520), fill=(229, 206, 173), outline=(30, 30, 30), width=5)    # head (skin)
    d.rounded_rectangle((150, 480, 750, 900), 80, fill=(242, 242, 242), outline=(30, 30, 30), width=5)
    d.ellipse((360, 250, 400, 290), fill=(30, 30, 30))                                    # eyes
    d.ellipse((500, 250, 540, 290), fill=(30, 30, 30))
    d.rounded_rectangle((200, 880, 700, 1040), 70, fill=(242, 242, 242), outline=(30, 30, 30), width=5)
    for x in range(260, 640, 90):                                                         # "letters"
        d.rectangle((x, 920, x + 55, 1000), fill=(50, 90, 210))
    if gap:
        d.rectangle((440, 1034, 440 + gap, 1041), fill="white")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_white_and_pale_skin_are_two_colours_and_the_label_stays():
    """White (shirt, name label) and a pale skin tone are close in lightness but different colours: the
    picture keeps both; the white label inside the figure is part of it, not background."""
    import numpy as np
    from PIL import Image

    from printyz_web import shape as sh
    from printyz_web.palette import STANDARD_PALETTE

    r = sh.image_to_svg(_cartoon_with_label(), False, list(STANDARD_PALETTE), 4)
    assert set(r["colors"]) == {"#F5DEB3", "#F2F2F2", "#2B2B2B", "#1E5BD8"} and r["detected"] == 4
    rgb = np.asarray(Image.open(__import__("io").BytesIO(_cartoon_with_label())).convert("RGB")).astype(np.int16)
    assert not sh._background(rgb)[960, 230]                  # inside the label (between its edge and a letter)


def test_background_does_not_leak_through_a_small_gap_in_a_line():
    import io

    import numpy as np
    from PIL import Image

    from printyz_web import shape as sh

    rgb = np.asarray(Image.open(io.BytesIO(_cartoon_with_label(gap=4))).convert("RGB")).astype(np.int16)
    bg = sh._background(rgb)
    assert bg[5, 5] and not bg[960, 230] and not bg[1010, 450]   # outside yes; label inside no


def test_a_stray_speck_far_from_the_drawing_is_left_out():
    import numpy as np

    from printyz_web.shape import _drop_strays

    m = np.zeros((400, 400), bool)
    m[100:300, 100:300] = True                    # the drawing
    m[10:16, 380:386] = True                      # a speck in the corner (dust, a frame's corner)
    m[305:309, 198:202] = True                    # a dot just under the drawing (like the dot of an i)
    out = _drop_strays(m)
    assert out[150, 150] and not out[12, 382] and out[306, 200]


def _five_colour_kid() -> bytes:
    """A cartoon with more colours than can be printed: black lines, white shirt, blue stripes, orange
    hair and a skin-coloured face with dark eyes."""
    import io

    from PIL import Image, ImageDraw

    im = Image.new("RGBA", (900, 1000), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((180, 40, 720, 620), fill=(215, 130, 55, 255), outline=(10, 10, 10, 255), width=6)      # hair
    d.ellipse((290, 180, 610, 560), fill=(244, 196, 165, 255), outline=(10, 10, 10, 255), width=5)    # face
    d.ellipse((360, 320, 400, 360), fill=(70, 40, 25, 255))                                           # eyes
    d.ellipse((500, 320, 540, 360), fill=(70, 40, 25, 255))
    d.rounded_rectangle((120, 560, 780, 960), 80, fill=(250, 250, 250, 255), outline=(10, 10, 10, 255), width=6)
    d.rectangle((140, 700, 760, 740), fill=(20, 70, 210, 255))                                        # stripe
    for x in range(200, 720, 60):                                                                     # folds
        d.line((x, 760, x + 10, 940), fill=(10, 10, 10, 255), width=4)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_more_colours_than_printable_keep_a_skin_face():
    """Four colours for a five-colour picture: hair and skin merge, and the face is printed in a
    skin-friendly filament (beige), never orange; the eyes stay dark; white, black and blue stay."""
    from printyz_web import shape as sh
    from printyz_web.palette import STANDARD_PALETTE

    r = sh.image_to_svg(_five_colour_kid(), False, list(STANDARD_PALETTE), 4)
    cols = set(r["colors"])
    assert "#FF6F00" not in cols and "#F5DEB3" in cols
    assert {"#1E5BD8"} <= cols and len(cols & {"#FFFFFF", "#F2F2F2"}) == 1 and len(cols & {"#000000", "#2B2B2B"}) == 1


def test_small_dark_letters_are_not_cleaned_away():
    """Cleaning glints never takes a small dark mark (a yod, a dot, a hyphen) off a light area."""
    import numpy as np

    from printyz_web.shape import _clean_blotches

    labels = np.zeros((200, 200), np.int16)          # 0 = white area
    labels[90:100, 90:96] = 1                         # a small blue letter
    labels[20:24, 20:24] = 2                          # a small skin-coloured glint on white
    labels[150:160, 10:190] = 3                       # a black line
    mask = np.ones((200, 200), bool)
    centres = [(250, 250, 250), (30, 90, 210), (255, 255, 255), (10, 10, 10)]
    out = _clean_blotches(labels, mask, centres)
    assert (out[90:100, 90:96] == 1).all() and (out[150:160, 10:190] == 3).all()


@pytest.mark.slow
def test_thin_lines_of_a_cartoon_are_printed_at_a_small_size():
    """A cartoon's thin black lines (shirt folds) are kept and widened to one printed line - not dropped
    with the outline around the figure."""
    import json

    import trimesh

    from printyz_web import shape as sh
    from printyz_web.palette import STANDARD_PALETTE
    from printyz_clicker.config.customer_policy import CustomerPolicy

    pol = CustomerPolicy().to_dict()
    pol["colors"] = [{"name": n, "hex": h, "in_stock": True} for n, h in STANDARD_PALETTE]
    r = sh.image_to_svg(_five_colour_kid(), False, list(STANDARD_PALETTE), 4)
    spec, svg, err = sh.sanitize({"shape": "outline", "size": 40, "content": "svg", "svg": r["svg"],
                                  "svg_source": "image", "scale_ref": "max"}, CustomerPolicy.from_dict(pol), [])
    res = sh._build(spec, svg, fast=True)
    black = [p for p in res.parts if p.role == "legend" and p.color in ("#000000", "#2B2B2B")]
    assert black
    m = trimesh.Trimesh(black[0].mesh.vertices, black[0].mesh.faces, process=False)
    assert m.volume / 0.6 > 15.0                      # mm² of black: eyes AND the folds, widened
    assert len(m.split(only_watertight=False)) >= 8   # the separate folds are still there
