"""Devis et factures DIGITA (22/12/2026, repris de POLYServices) : copie locale des documents rangés dans le
compte INES d'Anthony (services/billing.py), rattachés à une fiche client (client_id). INES reste la
référence, numérotation comprise ; le webhook (routes/automation.ines_webhook) tient l'état à jour. Le client
ne voit jamais un brouillon. share_token : page publique /document/<jeton> envoyée au client (lire, télécharger,
signer).
"""
import secrets

from .. import db

KINDS = {"devis": "Devis", "facture": "Facture"}
# Facture issue d'un devis (INES `payment_stage`) : totale, d'acompte ou de solde (20/12/2026).
STAGES = {"acompte": "Facture d'acompte", "solde": "Facture de solde"}
LABELS = {"brouillon": "Brouillon", "envoye": "Envoyé", "accepte": "Accepté", "refuse": "Refusé", "expire": "Expiré",
          "envoyee": "Envoyée", "payee": "Payée", "en_retard": "En retard", "annulee": "Annulée",
          "partiellement_payee": "Payée en partie"}

# Action suivante proposée (routes/facturation.billing_action).
NEXT = {("devis", "brouillon"): "envoyer", ("devis", "expire"): "envoyer", ("devis", "accepte"): "facturer",
        ("facture", "brouillon"): "envoyer", ("facture", "envoyee"): "payee", ("facture", "en_retard"): "payee",
        ("facture", "partiellement_payee"): "payee"}
# Une facture peut être réglée dès le brouillon, comme dans INES (le règlement vaut émission : numéro définitif).
PAYABLE = ("brouillon", "envoyee", "en_retard", "partiellement_payee")


def fields_from_ines(data):
    """Champs utiles d'une réponse INES (devis : clés françaises ; facture : anglaises)."""
    return {"number": data.get("numero") or data.get("number") or "",
            "title": (data.get("titre") or data.get("title") or "")[:200],
            "amount_ht": data.get("montant", data.get("amount")) or 0,
            "amount_ttc": data.get("montantTtc", data.get("amountTtc")) or 0,
            "status": (data.get("statut") or data.get("status") or "brouillon")[:20]}


def save(kind, data, client_id, created_by="admin", source_id=None):
    """Copie d'un document INES. Un document déjà connu (même ines_id, reprise depuis INES) est mis à jour."""
    f = fields_from_ines(data)
    stage = (data.get("paymentStage") or data.get("payment_stage") or "")[:10] or None
    return _label(db.fetch(
        "INSERT INTO billing_docs (ines_id, kind, client_id, source_id, number, title, amount_ht, amount_ttc, status, "
        "created_by, stage) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (ines_id) DO UPDATE SET "
        "client_id = EXCLUDED.client_id, number = EXCLUDED.number, title = EXCLUDED.title, amount_ht = EXCLUDED.amount_ht, "
        "amount_ttc = EXCLUDED.amount_ttc, status = EXCLUDED.status, updated_at = LOCALTIMESTAMP RETURNING *",
        [data["id"], kind, client_id, source_id, f["number"], f["title"], f["amount_ht"], f["amount_ttc"], f["status"],
         created_by, stage]))


def delete(doc_id):
    db.execute("DELETE FROM billing_docs WHERE id = ? AND status = 'brouillon'", [doc_id])


def refresh(doc_id, data, public_url=None):
    f = fields_from_ines(data)
    extra, params = ("", []) if public_url is None else (", public_url = ?", [public_url[:300]])
    if data.get("amountPaid") is not None:  # factures seulement ; absent d'un webhook partiel : on garde l'ancien
        extra, params = extra + ", amount_paid = ?", [*params, data["amountPaid"]]
    db.execute(f"UPDATE billing_docs SET number = ?, title = ?, amount_ht = ?, amount_ttc = ?, status = ?{extra}, "
               "updated_at = LOCALTIMESTAMP WHERE id = ?",
               [f["number"], f["title"], f["amount_ht"], f["amount_ttc"], f["status"], *params, doc_id])


def _label(row):
    if row:
        row["kind_label"] = STAGES.get(row.get("stage"), KINDS[row["kind"]]) if row["kind"] == "facture" else KINDS[row["kind"]]
        row["status_label"] = LABELS.get(row["status"], row["status"])
        row["next_action"] = NEXT.get((row["kind"], row["status"]))
        if row["kind"] == "facture":
            paid = float(row.get("amount_paid") or 0)
            row["payable"] = row["status"] in PAYABLE
            row["remaining_due"] = round(max(float(row.get("amount_ttc") or 0) - paid, 0), 2) if row["payable"] else 0
            row["paid_part"] = round(paid, 2) if row["payable"] else 0
    return row


def with_invoicing(docs):
    """Sur chaque devis accepté : factures déjà tirées, acomptes et reste à facturer. Plus d'action « facturer »
    une fois facturé en totalité ou soldé (INES refuse de toute façon). `docs` : tous les documents d'une fiche."""
    for d in docs:
        if d["kind"] != "devis" or d["status"] != "accepte":
            continue
        linked = [x for x in docs if x["kind"] == "facture" and x.get("source_id") == d["id"] and x["status"] != "annulee"]
        acomptes = [x for x in linked if x.get("stage") == "acompte"]
        d["acomptes"] = acomptes
        d["remaining_ttc"] = round(float(d["amount_ttc"] or 0) - sum(float(x["amount_ttc"] or 0) for x in acomptes), 2)
        if any(x.get("stage") in (None, "", "full", "solde") for x in linked):
            d["next_action"] = None
    return docs


def for_client(client_id, viewer="owner"):
    sql = "SELECT * FROM billing_docs WHERE client_id = ?"
    if viewer == "client":
        sql += " AND status <> 'brouillon'"
    return with_invoicing([_label(r) for r in db.fetch_all(sql + " ORDER BY id DESC", [client_id])])


def get_for_client(doc_id, client_id):
    try:
        return _label(db.fetch("SELECT * FROM billing_docs WHERE id = ? AND client_id = ?", [int(doc_id), client_id]))
    except (TypeError, ValueError):
        return None


def by_share(token):
    """Document envoyé au client, par le jeton de sa page publique (jamais un brouillon)."""
    if not token or len(token) < 30:
        return None
    row = _label(db.fetch("SELECT * FROM billing_docs WHERE share_token = ?", [token]))
    return row if row and row["status"] != "brouillon" else None


def share_token(doc):
    """Jeton de la page publique du document, créé au premier envoi."""
    if doc.get("share_token"):
        return doc["share_token"]
    token = secrets.token_urlsafe(32)
    db.execute("UPDATE billing_docs SET share_token = ? WHERE id = ? AND share_token IS NULL", [token, doc["id"]])
    fresh = db.fetch("SELECT share_token FROM billing_docs WHERE id = ?", [doc["id"]])
    doc["share_token"] = (fresh or {}).get("share_token") or token
    return doc["share_token"]


def by_ines(ines_id):
    return _label(db.fetch("SELECT * FROM billing_docs WHERE ines_id = ?", [ines_id]))


def own_overview(limit=6):
    """Tableau de bord de l'admin : devis et factures des fiches clients."""
    docs = with_invoicing([_label(r) for r in db.fetch_all(
        "SELECT b.*, c.name AS client_name FROM billing_docs b LEFT JOIN crm_clients c ON c.id = b.client_id "
        "WHERE b.client_id IS NOT NULL ORDER BY b.id DESC")])

    def total(rows):
        return round(sum(float(r["amount_ttc"] or 0) for r in rows), 2)
    year = str(__import__("datetime").date.today().year)
    pending = [d for d in docs if d["kind"] == "devis" and d["status"] == "envoye"]
    to_invoice = [d for d in docs if d["kind"] == "devis" and d["next_action"] == "facturer"]
    to_collect = [d for d in docs if d["kind"] == "facture" and d["status"] in ("envoyee", "en_retard", "partiellement_payee")]
    paid = [d for d in docs if d["kind"] == "facture" and d["status"] == "payee" and str(d.get("updated_at") or "")[:4] == year]
    return {"pending": len(pending), "pending_ttc": total(pending), "to_invoice": len(to_invoice),
            "to_invoice_ttc": round(sum(d.get("remaining_ttc", float(d["amount_ttc"] or 0)) for d in to_invoice), 2),
            "to_collect": len(to_collect), "to_collect_ttc": total(to_collect),
            "late": sum(1 for d in to_collect if d["status"] == "en_retard"),
            "drafts": sum(1 for d in docs if d["status"] == "brouillon"), "paid_year_ttc": total(paid),
            "recent": docs[:limit]}
