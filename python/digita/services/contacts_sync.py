"""Synchro des fiches clients DIGITA (crm_clients) avec les contacts INES, dans les deux sens (22/12/2026,
repris de POLYServices) : la dernière modification gagne.

- DIGITA → INES : à chaque ajout, modification ou suppression dans l'admin, en arrière-plan ; INES injoignable →
  file d'attente (services/outbox.py, rejouée par la tâche « outbox »).
- INES → DIGITA : webhook signé `crm.contact.*` (routes/automation.ines_webhook → apply_ines_event), appliqué
  sans renvoi vers INES (pas de boucle). Le compte INES est partagé avec POLYServices : DIGITA ne suit que les
  contacts déjà liés à une fiche, ou portant l'étiquette « DIGITA ».
- Confier un client d'INES à DIGITA : poser l'étiquette « DIGITA » sur son contact dans INES. La fiche est créée
  ici et ses devis et factures déjà faits dans INES sont repris (import_history).
- Rattrapage complet : sync_all (bouton « Synchroniser avec INES » de /admin/clients)."""
import logging
import re
import unicodedata
import threading

from .. import db
from ..models import billing_doc as BillingDoc
from ..models import client as Client
from . import billing, outbox

log = logging.getLogger("digita.contacts")
TAG = "DIGITA"        # sur tout contact suivi par DIGITA : on le retrouve d'un clic dans INES
KIND_TAGS = {"client": "DIGITA client", "prospect": "DIGITA prospect"}
LEGACY = {"digita"}
# Étiquettes des autres marques du compte INES (31/12/2026) : jamais copiées dans une fiche ni renvoyées par DIGITA,
# sinon une étiquette retirée dans INES (webhook perdu, contact recréé) reviendrait et confierait le contact à tort.
OTHER_BRANDS = {"polys", "neomea", "major", "multiproshop"}


def _words(tag):
    return re.split(r"[^a-z0-9]+", unicodedata.normalize("NFD", str(tag)).encode("ascii", "ignore").decode().lower())


def other_brand(tag):
    return bool(OTHER_BRANDS & set(_words(tag)))


def auto_tags(c):
    return [TAG, KIND_TAGS.get(c.get("kind"), "DIGITA client")]


def assigned(tags):
    """Contact confié à DIGITA : « digita » en mot entier d'une étiquette (DIGITA, DIGITA.buzz, Client digita…),
    demande d'Anthony 31/12 ; « Marketing Digital » ne compte pas (même règle que le bouton d'INES)."""
    return any("digita" in _words(t) for t in tags or [])


def _automatic(tag):
    return tag == TAG or tag in KIND_TAGS.values() or tag.lower() in LEGACY


def _body(c):
    address = ", ".join(x for x in (c.get("address"), c.get("commune")) if x)
    tags = list(dict.fromkeys([*auto_tags(c), *(t for t in Client.tag_list(c) if not other_brand(t))]))
    body = {"name": c["name"], "email": c.get("email") or None, "phone": c.get("phone") or None,
            "address": address or None, "notes": c.get("notes") or None, "category": "Client DIGITA", "tags": tags}
    if c.get("company"):
        body["company"] = c["company"]
    return body


def push(client):
    """Crée ou met à jour le contact INES. True si fait (ou rien à faire), False si à rejouer."""
    try:
        if client.get("ines_contact_id"):
            try:
                path = f"/api/v1/contacts/{client['ines_contact_id']}"
                body = _body(client)  # les étiquettes des autres marques restent celles qu'INES a maintenant
                body["tags"] += [t for t in billing._call("GET", path, billing.OWN).json().get("tags") or [] if other_brand(t)]
                billing._call("PUT", path, billing.OWN, json=body)
                return True
            except billing.BillingError as e:
                if "introuvable" not in str(e).lower():
                    raise
        data = billing._call("POST", "/api/v1/contacts/", billing.OWN, json=_body(client)).json()
        db.execute("UPDATE crm_clients SET ines_contact_id = ? WHERE id = ?", [data["id"], client["id"]])
        return True
    except billing.BillingError as e:
        log.warning("Fiche %s non synchronisée avec INES : %s", client["id"], e)
        return False


def remove(ines_contact_id):
    """Fiche supprimée ici : le contact INES perd seulement les étiquettes DIGITA (il peut servir ailleurs,
    POLYServices ou le CRM d'INES) ; jamais supprimé d'ici."""
    if not ines_contact_id:
        return True
    try:
        contact = billing._call("GET", f"/api/v1/contacts/{ines_contact_id}", billing.OWN).json()
        tags = [t for t in contact.get("tags") or [] if not _automatic(t)]
        billing._call("PUT", f"/api/v1/contacts/{ines_contact_id}", billing.OWN, json={"tags": tags})
    except billing.BillingError as e:
        return "introuvable" in str(e).lower()
    return True


def _push_job(client_id):
    client = Client.get(client_id)
    if client and not push(client):
        outbox.enqueue("contact", {"client_id": client_id})


def _remove_job(ines_contact_id):
    if not remove(ines_contact_id):
        outbox.enqueue("contact_untag", {"ines_contact_id": ines_contact_id})


def on_saved(client_id):
    threading.Thread(target=_push_job, args=(client_id,), daemon=True).start()


def on_deleted(ines_contact_id):
    if ines_contact_id:
        threading.Thread(target=_remove_job, args=(ines_contact_id,), daemon=True).start()


def replay(kind, payload):
    if kind == "contact_untag":
        return remove(payload["ines_contact_id"])
    client = Client.get(payload["client_id"])
    return client is None or push(client)


def _fields(contact, current=None):
    """Contact INES → champs de la fiche. Les étiquettes ajoutées dans INES deviennent celles de la fiche
    (sans les étiquettes automatiques de DIGITA et de POLYServices)."""
    current = current or {}
    tags = contact.get("tags") or []
    kind = ("prospect" if "DIGITA prospect" in tags else "client" if "DIGITA client" in tags
            else current.get("kind")
            # Venu d'un formulaire du site : prospect tant que personne n'en a fait un client (comme POLYServices).
            or ("prospect" if any(str(t).startswith("form:") for t in tags)
                or "prospect" in str(contact.get("category") or "").lower() else "client"))
    own = [t for t in tags if not _automatic(t) and not other_brand(t)]
    out = {"kind": kind, "tags": Client.clean_tags(own),
           "name": (contact.get("name") or current.get("name") or "Sans nom")[:120],
           "email": (contact.get("email") or "")[:255].lower(), "phone": (contact.get("phone") or "")[:30],
           "notes": contact["notes"] if contact.get("notes") is not None else current.get("notes") or ""}
    if contact.get("company") or not current:
        out["company"] = (contact.get("company") or "")[:120]
    if contact.get("address") or not current:
        out["address"] = (contact.get("address") or "")[:255]
    return out


def apply_ines_event(payload):
    """crm.contact.created|updated|deleted du compte INES → crm_clients. Seulement les contacts liés à une fiche
    ou portant l'étiquette « DIGITA » (jamais tout le CRM : POLYServices partage le compte)."""
    contact = payload.get("contact") or {}
    if not contact.get("id"):
        return True
    row = db.fetch("SELECT * FROM crm_clients WHERE ines_contact_id = ?", [contact["id"]])
    if payload.get("event") == "crm.contact.deleted":
        if row:  # la fiche reste (devis, documents) ; elle n'est plus liée au contact INES
            db.execute("UPDATE crm_clients SET ines_contact_id = NULL WHERE id = ?", [row["id"]])
        return True
    tags = {t.lower() for t in contact.get("tags") or []}
    if row:
        Client.update(row["id"], _fields(contact, row))
        return True
    if not assigned(tags) or tags & {"spam", "spam?"}:
        return True  # comme POLYServices (23/12) : un contact marqué spam ne devient pas une fiche
    if payload.get("event") == "crm.contact.created" and contact.get("category") == "Client DIGITA":
        return True  # contact que DIGITA vient de créer (push) : c'est push qui le relie à sa fiche
    row = Client.by_email(contact.get("email")) if contact.get("email") else None
    if row and not row.get("ines_contact_id"):
        Client.update(row["id"], _fields(contact, row))
    else:
        row = Client.create(_fields(contact))
        Client.add_event(row["id"], "system", "Client confié à DIGITA depuis INES (étiquette « DIGITA »).", "owner", "note")
    db.execute("UPDATE crm_clients SET ines_contact_id = ? WHERE id = ?", [contact["id"], row["id"]])
    try:
        import_history(row["id"], contact["id"])
    except billing.BillingError as e:  # la fiche est créée ; l'historique viendra au prochain rattrapage
        log.warning("Historique INES du contact %s non repris : %s", contact["id"], e)
    return True


def import_history(client_id, contact_id):
    """Devis et factures déjà faits dans INES pour ce contact → copies rattachées à la fiche (sans doublon ;
    les avoirs restent dans INES)."""
    count = 0
    for kind, path, params in (("devis", "/api/v1/devis/", {}), ("facture", "/api/v1/invoices/", {"type": "facture"})):
        data = billing._call("GET", path, billing.OWN, params={"client_id": contact_id, "limit": 100, **params}).json()
        for doc in data.get("items") or []:
            if doc.get("id") and not BillingDoc.by_ines(doc["id"]):
                BillingDoc.save(kind, doc, client_id, created_by="ines")
                count += 1
    if count:
        Client.add_event(client_id, "system", f"{count} devis ou facture(s) repris d'INES.", "owner", "note")
    return count


def sync_all():
    """Rattrapage : envoie les fiches sans contact INES, puis importe les contacts INES dont une étiquette contient « digita »."""
    pushed = sum(push(c) for c in db.fetch_all("SELECT * FROM crm_clients WHERE ines_contact_id IS NULL"))
    known = {r["ines_contact_id"] for r in db.fetch_all(
        "SELECT ines_contact_id FROM crm_clients WHERE ines_contact_id IS NOT NULL")}
    pulled, page = 0, 1
    while page <= 50:  # ponytail: 10 000 contacts du compte parcourus au plus
        data = billing._call("GET", "/api/v1/contacts/", billing.OWN, params={"page": page, "limit": 200}).json()
        # ponytail: INES ne filtre que l'étiquette exacte ; « contient digita » se trie ici, page par page.
        for c in data.get("contacts", []):
            if c["id"] not in known and assigned(c.get("tags")):
                apply_ines_event({"event": "crm.contact.created", "contact": c})
                pulled += 1
        if page * 200 >= data.get("total", 0):
            break
        page += 1
    return {"pushed": pushed, "pulled": pulled}
