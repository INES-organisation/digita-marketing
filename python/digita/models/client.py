"""Fiches clients et prospects de DIGITA (22/12/2026), reprises des fiches de POLYServices (models/pro_client.py).

Chaque fiche a un fil (crm_client_events), des documents (crm_client_documents), des devis et factures
(billing_docs.client_id) et un espace sans inscription : /espace/<portal_token> (routes/portail.py).
Le contact correspondant est tenu à jour dans INES, étiquette « DIGITA » (services/contacts_sync.py) ;
poser cette étiquette sur un contact dans INES crée la fiche ici.
"""
import secrets

from .. import db, uploads

KINDS = {"client": "Client", "prospect": "Prospect"}
FIELDS = ("kind", "name", "company", "email", "phone", "commune", "address", "notes", "tags")
AUDIENCES = {"all": "Le client (portail et e-mail)", "owner": "Note privée"}
DOC_KINDS = {"devis": "Devis", "contrat": "Contrat", "photo": "Photo", "maquette": "Maquette ou visuel",
             "cahier": "Cahier des charges", "facture": "Facture", "acces": "Accès et identifiants (pas de mot de passe)",
             "autre": "Autre document"}
MAX_PER_UPLOAD = 6


def listing(q=None, kind=None):
    sql, params = "SELECT * FROM crm_clients WHERE TRUE", []
    if kind in KINDS:
        sql, params = sql + " AND kind = ?", [kind]
    if q:
        sql += " AND (name ILIKE ? OR company ILIKE ? OR email ILIKE ? OR phone ILIKE ? OR commune ILIKE ? OR tags ILIKE ?)"
        params = params + [f"%{q}%"] * 6
    return db.fetch_all(sql + " ORDER BY updated_at DESC, id DESC LIMIT 500", params)


def get(client_id):
    try:
        return db.fetch("SELECT * FROM crm_clients WHERE id = ?", [int(client_id)])
    except (TypeError, ValueError):
        return None


def by_token(token):
    if not token or len(token) < 30:
        return None
    return db.fetch("SELECT * FROM crm_clients WHERE portal_token = ?", [token])


def by_email(email):
    return db.fetch("SELECT * FROM crm_clients WHERE LOWER(email) = LOWER(?) ORDER BY id LIMIT 1", [email]) if email else None


def create(data):
    return db.fetch("INSERT INTO crm_clients (kind, name, company, email, phone, commune, address, notes, tags, "
                    "portal_token) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING *",
                    [*(data.get(k, "") for k in FIELDS), secrets.token_urlsafe(32)])


def clean_tags(value):
    """« Peinture, Saint-Leu ; urgent » → « Peinture, Saint-Leu, urgent » (sans doublon, 20 au plus)."""
    items = value if isinstance(value, list) else str(value or "").replace(";", ",").split(",")
    out = []
    for t in (str(x).strip()[:40] for x in items):
        if t and t.lower() not in (o.lower() for o in out):
            out.append(t)
    return ", ".join(out[:20])


def tag_list(fiche):
    return [t.strip() for t in (fiche.get("tags") or "").split(",") if t.strip()]


def update(client_id, data):
    """Seulement les champs fournis (la synchro INES ne connaît pas `company`, par exemple)."""
    keys = [k for k in FIELDS if k in data]
    if not keys:
        return
    sets = ", ".join(f"{k} = ?" for k in keys)
    db.execute(f"UPDATE crm_clients SET {sets}, updated_at = NOW() WHERE id = ?", [*(data[k] for k in keys), client_id])


def touch(client_id):
    db.execute("UPDATE crm_clients SET updated_at = NOW() WHERE id = ?", [client_id])


def portal_token(fiche):
    """Jeton de l'espace, créé à la première demande."""
    if fiche.get("portal_token"):
        return fiche["portal_token"]
    token = secrets.token_urlsafe(32)
    db.execute("UPDATE crm_clients SET portal_token = ? WHERE id = ? AND portal_token IS NULL", [token, fiche["id"]])
    fresh = db.fetch("SELECT portal_token FROM crm_clients WHERE id = ?", [fiche["id"]])
    fiche["portal_token"] = (fresh or {}).get("portal_token") or token
    return fiche["portal_token"]


def renew_token(fiche):
    """Nouveau lien de portail : l'ancien ne marche plus (lien transmis par erreur, par exemple)."""
    token = secrets.token_urlsafe(32)
    db.execute("UPDATE crm_clients SET portal_token = ? WHERE id = ?", [token, fiche["id"]])
    fiche["portal_token"] = token
    return token


def delete(client_id):
    db.execute("DELETE FROM crm_clients WHERE id = ?", [client_id])
    remove_files(client_id)


def count():
    return db.fetch("SELECT COUNT(*) AS n FROM crm_clients")["n"]


# ---------------------------------------------------------------- fil
def add_event(client_id, author, body, audience="all", kind="message"):
    audience = audience if audience in AUDIENCES else "all"
    db.execute("INSERT INTO crm_client_events (client_id, kind, author, body, audience) VALUES (?, ?, ?, ?, ?)",
               [client_id, kind, author, body, audience])
    touch(client_id)


def events(client_id, viewer):
    """Fil vu par 'owner' (l'admin) ou 'client' (seulement ce qui lui est adressé)."""
    sql = "SELECT * FROM crm_client_events WHERE client_id = ?" + (" AND audience = 'all'" if viewer == "client" else "")
    return db.fetch_all(sql + " ORDER BY created_at, id", [client_id])


def mark_read(client_id, viewer):
    if viewer == "client":
        db.execute("UPDATE crm_client_events SET read_client_at = NOW() WHERE client_id = ? AND author <> 'client' "
                   "AND audience = 'all' AND read_client_at IS NULL", [client_id])
    else:
        db.execute("UPDATE crm_client_events SET read_owner_at = NOW() WHERE client_id = ? AND author = 'client' "
                   "AND read_owner_at IS NULL", [client_id])


def unread_by_owner():
    """{fiche: messages du client non lus}."""
    rows = db.fetch_all("SELECT client_id, COUNT(*) AS n FROM crm_client_events WHERE author = 'client' "
                        "AND read_owner_at IS NULL GROUP BY client_id")
    return {r["client_id"]: r["n"] for r in rows}


# ---------------------------------------------------------------- documents
def _folder(client_id):
    return ("fiches", str(int(client_id)))


def add_documents(fiche, files, kind, title, audience, uploaded_by):
    """Jusqu'à 6 fichiers (photos réencodées sans EXIF ni GPS, PDF contrôlés) → (titres, refus)."""
    kind = kind if kind in DOC_KINDS else "autre"
    audience = audience if audience in AUDIENCES else "all"
    saved, refused = [], []
    for filename, content in files[:MAX_PER_UPLOAD]:
        try:
            if (filename or "").lower().endswith(".pdf") or content[:5] == b"%PDF-":
                stored = uploads.save_pdf(content, uploads.PRIVATE_DIR, *_folder(fiche["id"]))
            else:
                stored = uploads.save_image(content, uploads.PRIVATE_DIR, *_folder(fiche["id"]))
        except uploads.UploadError as e:
            refused.append(f"{filename} : {e}")
            continue
        label = title or (filename or "").rsplit(".", 1)[0][:200] or DOC_KINDS[kind]
        if len(files) > 1 and title:
            label = f"{title} ({len(saved) + 1})"
        db.execute("INSERT INTO crm_client_documents (client_id, kind, title, file_name, size_bytes, audience, uploaded_by) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?)", [fiche["id"], kind, label[:200], stored, len(content), audience, uploaded_by])
        saved.append(label)
    if len(files) > MAX_PER_UPLOAD:
        refused.append(f"{MAX_PER_UPLOAD} fichiers au plus à la fois.")
    if saved:
        touch(fiche["id"])
    return saved, refused


def documents(client_id, viewer):
    sql = "SELECT * FROM crm_client_documents WHERE client_id = ?" + (" AND audience = 'all'" if viewer == "client" else "")
    rows = db.fetch_all(sql + " ORDER BY created_at DESC, id DESC", [client_id])
    return [{**r, "kind_label": DOC_KINDS.get(r["kind"], r["kind"]), "is_pdf": r["file_name"].endswith(".pdf"),
             "audience_label": AUDIENCES.get(r["audience"], r["audience"])} for r in rows]


def document(client_id, doc_id, viewer):
    try:
        doc = db.fetch("SELECT * FROM crm_client_documents WHERE id = ? AND client_id = ?", [int(doc_id), client_id])
    except (TypeError, ValueError):
        return None
    if not doc or (viewer == "client" and doc["audience"] != "all"):
        return None
    return doc


def document_path(client_id, doc):
    return uploads.private_path(*_folder(client_id), doc["file_name"])


def delete_document(client_id, doc):
    path = document_path(client_id, doc)
    db.execute("DELETE FROM crm_client_documents WHERE id = ? AND client_id = ?", [doc["id"], client_id])
    if path:
        path.unlink(missing_ok=True)


def remove_files(client_id):
    import shutil
    path = uploads.PRIVATE_DIR.joinpath(*_folder(client_id))
    if path.resolve().is_relative_to(uploads.PRIVATE_DIR.resolve()) and path.is_dir():
        shutil.rmtree(path, ignore_errors=True)


# ---------------------------------------------------------------- projets DIGITA du client (comptes du site)
def site_requests(fiche):
    """Demandes reçues sur le site (contact, diagnostic, brief) avec l'e-mail de la fiche."""
    if not fiche.get("email"):
        return []
    return db.fetch_all("SELECT id, subject, message, status, created_at FROM contact_messages WHERE LOWER(email) = LOWER(?) "
                        "ORDER BY id DESC LIMIT 20", [fiche["email"]])


def by_ines_contact(contact_id):
    return db.fetch("SELECT * FROM crm_clients WHERE ines_contact_id = ?", [str(contact_id)[:64]])


def projects(fiche):
    """Projets clients du site (client_projects) dont le compte a l'e-mail de la fiche."""
    if not fiche.get("email"):
        return []
    from .project import STATUSES, TYPES
    rows = db.fetch_all("SELECT cp.id, cp.title, cp.project_type, cp.status, cp.price, cp.brief FROM client_projects cp "
                        "JOIN users u ON u.id = cp.client_id WHERE LOWER(u.email) = LOWER(?) ORDER BY cp.id DESC LIMIT 20",
                        [fiche["email"]])
    return [{**r, "status_label": STATUSES.get(r["status"], r["status"]), "type_label": TYPES.get(r["project_type"], "")}
            for r in rows]
