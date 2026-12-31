"""Fiches clients DIGITA synchronisées avec INES (22/12/2026) : sans base ni réseau."""
import hashlib
import hmac
import json
import time

from digita.routes import devis_editor
from digita.services import contacts_sync


def test_ines_contact_fields_drop_automatic_tags():
    """Étiquettes DIGITA et POLYS posées par les sites : jamais recopiées dans la fiche."""
    f = contacts_sync._fields({"name": "Jean", "email": "Jean@X.re", "tags": ["DIGITA", "DIGITA prospect", "POLYS", "vip"]})
    assert f["kind"] == "prospect" and f["tags"] == "vip" and f["email"] == "jean@x.re"
    body = contacts_sync._body({"name": "Jean", "kind": "client", "tags": "vip, seo"})
    assert body["tags"] == ["DIGITA", "DIGITA client", "vip", "seo"] and body["category"] == "Client DIGITA"


def test_only_digita_contacts_become_fiches(monkeypatch):
    created = []
    monkeypatch.setattr(contacts_sync.db, "fetch", lambda sql, p=None: None)
    monkeypatch.setattr(contacts_sync.Client, "create", lambda data: created.append(data) or {"id": 1})
    assert contacts_sync.apply_ines_event({"event": "crm.contact.created", "contact": {"id": "a", "tags": ["POLYS"]}})
    # contact que DIGITA vient lui-même de créer : relié par push, pas de doublon
    assert contacts_sync.apply_ines_event({"event": "crm.contact.created",
                                           "contact": {"id": "b", "tags": ["DIGITA"], "category": "Client DIGITA"}})
    assert contacts_sync.apply_ines_event({"event": "crm.contact.updated", "contact": {"id": "c", "tags": ["DIGITA", "spam"]}})
    assert created == []
    monkeypatch.setattr(contacts_sync.db, "execute", lambda sql, p=None: None)
    monkeypatch.setattr(contacts_sync.Client, "add_event", lambda *a: None)
    monkeypatch.setattr(contacts_sync, "import_history", lambda *a: None)
    contacts_sync.apply_ines_event({"event": "crm.contact.updated", "contact": {"id": "d", "tags": ["DIGITA.buzz"]}})
    assert len(created) == 1
    assert not contacts_sync.assigned(["Marketing Digital"]) and contacts_sync.assigned(["Client digita"])
    assert contacts_sync._fields({"name": "A", "tags": ["DIGITA.buzz"], "category": "Prospect"})["kind"] == "prospect"
    assert contacts_sync._fields({"name": "A", "tags": ["form:contact"]})["kind"] == "prospect"


def test_devis_editor_defaults_to_vat_exemption():
    body, err = devis_editor.body_from_form({"lines": {"label": ["Site vitrine"], "qty": ["1"], "price": ["990,00"]}})
    assert err is None and body["tax_rate"] == 0.0 and body["montant"] == 990.0
    assert devis_editor.body_from_form({"lines": {"label": [""], "price": [""]}})[1]


def test_ines_webhook_requires_signature(monkeypatch):
    from starlette.testclient import TestClient
    from digita.main import app
    from digita.routes import facturation
    monkeypatch.setenv("INES_WEBHOOK_SECRET", "sec")
    seen = []
    monkeypatch.setattr(facturation, "on_ines_event", lambda p: seen.append(p) or True)
    c = TestClient(app, base_url="https://digita.buzz")
    body = json.dumps({"event": "send", "document_id": "x"}).encode()
    ts = str(int(time.time()))
    sig = "sha256=" + hmac.new(b"sec", ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    assert c.post("/internal/ines/webhook", content=body, headers={"x-ines-timestamp": ts, "x-ines-signature": "sha256=x"}).status_code == 403
    assert c.post("/internal/ines/webhook", content=body, headers={"x-ines-timestamp": ts, "x-ines-signature": sig}).status_code == 200
    assert seen == [{"event": "send", "document_id": "x"}]


def test_fiche_links_back_to_ines(monkeypatch):
    from digita.routes import fiches
    monkeypatch.delenv("INES_PUBLIC_URL", raising=False)
    assert fiches._ines_url({"ines_contact_id": "abc"}) == "https://ines.weballone.com/crm/contacts/abc"
    assert fiches._ines_url({"ines_contact_id": None}) is None


def test_admin_link_comes_back_after_login():
    from types import SimpleNamespace
    from digita.routes import analytics, auth
    url = SimpleNamespace(path="/admin/clients", query="q=jean%40x.re")
    asked = SimpleNamespace(session={}, method="GET", url=url)
    assert analytics._require_admin(asked).headers["location"].endswith("/connexion")
    assert asked.session["redirect_after_login"] == "/admin/clients?q=jean%40x.re"
    req = SimpleNamespace(session={"redirect_after_login": "/admin/clients?q=jean%40x.re", "user_role": "admin"})
    assert auth._home_after_login(req).headers["location"] == "/admin/clients?q=jean%40x.re"
    req = SimpleNamespace(session={"redirect_after_login": "/\\\\evil.com", "user_role": "admin"})
    assert auth._home_after_login(req).headers["location"] == "/admin/dashboard"


def test_other_brands_tags_never_pushed_back(monkeypatch):
    """Étiquettes MAJOR/POLYS/Néoméa : ni copiées dans la fiche, ni renvoyées ; celles qu'INES a sont gardées."""
    assert contacts_sync._fields({"name": "A", "tags": ["DIGITA", "MAJOR", "Client NéoMéa", "vip"]})["tags"] == "vip"
    assert contacts_sync._body({"name": "A", "kind": "client", "tags": "vip, POLYS"})["tags"] == ["DIGITA", "DIGITA client", "vip"]
    calls = []

    class R:
        def __init__(self, data): self.data = data
        def json(self): return self.data

    def call(method, path, owner, json=None, **k):
        calls.append((method, json))
        return R({"tags": ["MAJOR", "ancienne"]})
    monkeypatch.setattr(contacts_sync.billing, "_call", call)
    assert contacts_sync.push({"id": 1, "ines_contact_id": "c", "name": "A", "kind": "client", "tags": "vip, major"})
    assert calls[-1] == ("PUT", {**contacts_sync._body({"name": "A", "kind": "client", "tags": "vip"}),
                                 "tags": ["DIGITA", "DIGITA client", "vip", "MAJOR"]})
