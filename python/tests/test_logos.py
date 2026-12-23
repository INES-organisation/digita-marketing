"""Logos modifiables dans l'admin : tailles créées, réglage enregistré, site, e-mails et manifest à jour."""
import io
import json
import re

import pytest
from PIL import Image
from starlette.testclient import TestClient

from digita import brand, main, sessions
from digita.main import PUBLIC, app
from digita.models import admin as Admin
from digita.services import email


@pytest.fixture(autouse=True)
def uploads(tmp_path, monkeypatch):
    """Fichiers d'origine du dépôt, envois dans un dossier temporaire ; sessions en mémoire."""
    monkeypatch.setattr(brand, "_folder", lambda: tmp_path / "uploads" / "brand")
    store = {}
    monkeypatch.setattr(sessions, "_load", lambda sid: store.get(sid))
    monkeypatch.setattr(sessions, "_save", lambda sid, data, touch: store.__setitem__(sid, data))
    monkeypatch.setattr(Admin, "find_user", lambda uid: {"id": uid, "email": "admin@example.com"})
    return tmp_path


def _png(size=(1200, 300), color=(10, 180, 200, 255)):
    img = Image.new("RGBA", (size[0] + 40, size[1] + 40), (0, 0, 0, 0))
    img.paste(Image.new("RGBA", size, color), (20, 20))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _admin():
    c = TestClient(app, base_url="https://digita.buzz")
    sessions._save("a" * 64, {"user_id": 1, "user_role": "admin"}, False)
    c.cookies.set(sessions.COOKIE, "a" * 64)
    token = re.search(r'name="_csrf_token" value="([^"]+)"', c.get("/admin/logos").text).group(1)
    return c, token


def test_defaults_are_the_original_files():
    assert brand.url("lettrage", "light") == "/assets/images/brand/lettrage-light@2x.webp"
    assert brand.url("logo", "dark", "fav32") == "/assets/images/brand/favicon-dark-32.png"
    assert brand.lettrage_width("dark", 44) == 193
    for key, meta in brand.LOGOS.items():
        for files in meta["defaults"].values():
            for variant, path in files.items():
                if isinstance(path, str):
                    assert (PUBLIC / path.lstrip("/")).is_file(), (key, variant, path)


def test_lettrage_upload_crops_resizes_and_feeds_the_emails(uploads):
    out = brand.save("lettrage", "light", _png())
    assert set(out) == {"x1", "x2", "png", "w", "h", "email"} and (out["w"], out["h"]) == (640, 160)  # marges retirées
    assert json.loads((uploads / "uploads/brand/.logos.json").read_text())["lettrage_light"] == out
    assert Image.open(uploads / out["x2"].lstrip("/")).size == (352, 88)
    assert Image.open(uploads / out["email"].lstrip("/")).size == (400, 100)
    assert brand.lettrage_width("light", 44) == 176
    assert out["email"] in email.layout("Titre", "<p>x</p>")


def test_icon_upload_makes_every_icon_and_reset_goes_back(uploads):
    out = brand.save("logo", "dark", _png((500, 400)))
    sizes = {"s192": (192, 192), "png512": (512, 512), "fav32": (32, 32), "fav192": (192, 192),
             "icon192": (192, 192), "icon512": (512, 512), "apple": (180, 180), "maskable": (512, 512)}
    for variant, size in sizes.items():
        assert Image.open(uploads / out[variant].lstrip("/")).size == size, variant
    assert out["ico"].endswith(".ico")
    assert brand.url("logo", "dark", "fav32") == out["fav32"]
    assert "ico" not in brand.save("logo", "light", _png((400, 400)))  # icônes uniques : version sombre
    brand.reset("logo", "dark")
    assert brand.url("logo", "dark") == "/assets/images/brand/logo-dark-192.webp"
    assert brand.is_custom("logo", "light")


def test_bad_file_is_refused():
    for content in (b"", b"<?php echo 1;", _png(color=(0, 0, 0, 0))):
        with pytest.raises(brand.BrandError):
            brand.save("logo", "light", content)
    with pytest.raises(brand.BrandError):
        brand.save("cercle", "light", _png())


def test_admin_upload_changes_the_site_manifest_and_favicon(uploads, monkeypatch):
    monkeypatch.setattr(main, "PUBLIC", uploads.resolve())  # les fichiers envoyés doivent être servis
    c, token = _admin()
    page = c.get("/admin/logos").text
    assert 'action="/admin/logos/lettrage/light"' in page and 'action="/admin/logos/logo/dark"' in page
    resp = c.post("/admin/logos/lettrage/dark", data={"_csrf_token": token},
                  files={"file": ("l.png", _png(), "image/png")}, follow_redirects=False)
    assert resp.status_code == 302 and resp.headers["location"] == "/admin/logos#lettrage"
    new = brand.url("lettrage", "dark", "x1")
    assert new.startswith("/uploads/brand/lettrage-dark-x1-")
    html = c.get("/contact").text
    assert f'src="{new}"' in html and 'src="/assets/images/brand/lettrage-light.webp"' in html
    assert 'width="176" height="44"' in html  # proportions du nouveau fichier
    c.post("/admin/logos/logo/dark", data={"_csrf_token": token}, files={"file": ("p.png", _png((400, 400)), "image/png")})
    assert c.get("/manifest.json").json()["icons"][0]["src"] == brand.url("logo", "dark", "icon192")
    fav = c.get("/favicon.ico", follow_redirects=False)
    assert fav.status_code == 302 and fav.headers["location"] == brand.url("logo", "dark", "ico")
    assert c.get(fav.headers["location"]).status_code == 200
    assert f'data-icon-dark="{brand.url("logo", "dark", "fav32")}"' in c.get("/contact").text
    assert "Logo envoyé" in c.get("/admin/logos").text
    c.post("/admin/logos/logo/dark/origine", data={"_csrf_token": token})
    assert brand.url("logo", "dark") == "/assets/images/brand/logo-dark-192.webp"


def test_forms_need_the_csrf_token_and_pages_are_admin_only():
    c, _token = _admin()
    c.post("/admin/logos/logo/dark", data={"_csrf_token": "faux"}, files={"file": ("p.png", _png(), "image/png")})
    assert not brand.is_custom("logo", "dark")
    anon = TestClient(app, base_url="https://digita.buzz")
    assert anon.get("/admin/logos", follow_redirects=False).status_code in (302, 303)
    assert anon.post("/admin/logos/logo/dark", files={"file": ("p.png", _png(), "image/png")},
                     follow_redirects=False).status_code in (302, 303)
    assert not brand.is_custom("logo", "dark")
