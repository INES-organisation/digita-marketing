"""Devis et factures DIGITA (22/12/2026, repris de POLYServices : routes/facturation.py), partagés par la
fiche client de l'admin, l'espace du client (routes/portail.py) et le webhook d'INES.

Un document est rangé dans le compte INES d'Anthony et se rattache à une fiche client. L'e-mail d'envoi part
d'INES (identité « DIGITA » et signature choisies à l'envoi) avec le lien de la page du document sur DIGITA :
/document/<jeton>."""
import datetime
import re

from starlette.responses import Response

from .. import config, php
from ..models import billing_doc as BillingDoc
from ..models import client as Client
from ..services import billing

ACTIONS = {"envoyer": "Envoyer au client", "facturer": "Créer la facture", "payee": "Marquer payée",
           "supprimer": "Supprimer le brouillon", "reviser": "Créer une révision",
           "accepter": "Marquer accepté", "refuser": "Marquer refusé"}
# Actions possibles en plus de l'action suivante proposée (billing_doc.NEXT).
EXTRA = {"supprimer": lambda d: d["status"] == "brouillon",
         "payee": lambda d: d["kind"] == "facture" and d["status"] in BillingDoc.PAYABLE,
         "reviser": lambda d: d["kind"] == "devis" and d["status"] in ("accepte", "refuse", "expire"),
         "accepter": lambda d: d["kind"] == "devis" and d["status"] in ("envoye", "expire"),
         "refuser": lambda d: d["kind"] == "devis" and d["status"] in ("envoye", "expire")}
STAGES = ("full", "acompte", "solde")
PAY_METHODS = {"virement": "Virement", "cheque": "Chèque", "especes": "Espèces", "carte": "Carte bancaire", "autre": "Autre"}


def _amount(value):
    """« 30 », « 81,50 », « 1 000 » → float positif, sinon None."""
    try:
        v = float(str(value or "").replace("\u202f", "").replace(" ", "").replace(",", ".").replace("€", "").replace("%", ""))
    except ValueError:
        return None
    return v if v > 0 else None


def _invoice_stage(post):
    """(stage, percent, montant TTC, erreur) d'après le formulaire « Créer la facture »."""
    stage = (post.get("stage") or "full").strip()
    if stage not in STAGES:
        return None, None, None, "Type de facture inconnu."
    if stage != "acompte":
        return stage, None, None, None
    if (post.get("deposit_mode") or "percent") == "amount":
        amount = _amount(post.get("deposit_amount"))
        return (stage, None, amount, None) if amount else (None, None, None, "Indiquez le montant TTC de l'acompte.")
    percent = _amount(post.get("deposit_percent"))
    if not percent or percent >= 100:
        return None, None, None, "Indiquez un pourcentage d'acompte entre 1 et 99."
    return stage, percent, None, None


def share_url(doc):
    return f"{config.APP_URL.rstrip('/')}/document/{BillingDoc.share_token(doc)}"


def portal_url(fiche):
    return f"{config.APP_URL.rstrip('/')}/espace/{Client.portal_token(fiche)}"


def wa_link(phone):
    """Lien WhatsApp d'un numéro réunionnais (0692… → 262692…)."""
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = "262" + digits[1:]
    return "https://wa.me/" + digits


def _note(fiche, author, body, audience):
    """Ligne du fil de la fiche. audience : 'all' (le client la voit) ou 'team' (note privée)."""
    if fiche:
        Client.add_event(fiche["id"], author, body, "all" if audience == "all" else "owner",
                         "message" if audience == "all" else "note")


def _parse(post):
    title = (post.get("title") or "").strip()[:200]
    tax = (post.get("tax_rate") or "").strip()
    try:
        lines = billing.parse_lines(post.get("lines") or {})
        validity = max(1, min(int(post.get("validity") or 30), 365))
    except ValueError:
        return None, "Lignes illisibles : chaque ligne a un libellé, une quantité et un prix HT (ex. 1250,00)."
    if tax not in billing.TAX_RATES:
        return None, "Choisissez le taux de TVA."
    return {"title": title, "tax": float(tax), "lines": lines, "validity": validity}, None


def create_devis_for_fiche(fiche, post, author="admin"):
    """Devis brouillon d'une fiche client, dans le compte INES (identité choisie, « DIGITA » par défaut)."""
    v, error = _parse(post)
    if error:
        return False, error, None
    client = {"name": " · ".join(x for x in (fiche.get("company"), fiche["name"]) if x), "email": fiche.get("email"),
              "phone": fiche.get("phone"), "address": ", ".join(x for x in (fiche.get("address"), fiche.get("commune")) if x)}
    identity = (post.get("identity_id") or "").strip()[:36]
    try:
        data = billing.create_devis(billing.OWN, client, v["title"] or f"Devis pour {fiche['name']}",
                                    v["lines"], v["tax"], v["validity"], (post.get("notes") or "").strip()[:2000],
                                    identity or None, fiche.get("ines_contact_id"))
    except billing.BillingError as e:
        return False, str(e), None
    doc = BillingDoc.save("devis", data, fiche["id"], author)
    Client.add_event(fiche["id"], author, f"Devis {doc['number']} préparé ({php.number_format(doc['amount_ht'], 2, ',', ' ')} "
                        "€ HT), en brouillon.", "owner", "note")
    return True, "Devis préparé en brouillon : relisez le PDF et l'aperçu de l'e-mail, puis envoyez-le.", doc


def send_options_from(post, doc):
    """Options d'envoi : lien DIGITA du document, identité et signature choisies (vides = celles du devis)."""
    return billing.send_options(share_url(doc), (post.get("identity_id") or "").strip()[:36] or None,
                                (post.get("signature_id") or "").strip()[:36] or None)


def billing_action(doc, fiche, action, author="admin", post=None):
    """envoyer / facturer / payee / reviser / accepter / refuser / supprimer → (ok, message)."""
    account = billing.OWN
    allowed = action == doc["next_action"] or (action in EXTRA and EXTRA[action](doc))
    if not allowed:
        return False, "Action impossible dans cet état."
    try:
        if action == "envoyer":
            if fiche and not fiche.get("email"):
                return False, "Ajoutez l'adresse e-mail du client sur sa fiche avant d'envoyer."
            options = send_options_from(post or {}, doc)
            data = billing.send(doc["kind"], account, doc["ines_id"], options)
            url = billing.public_link(account, doc["ines_id"]) if doc["kind"] == "devis" else None
            BillingDoc.refresh(doc["id"], data, url)
            number = data.get("numero") or data.get("number") or doc["number"]
            sent = "envoyé" if doc["kind"] == "devis" else "envoyée"
            _note(fiche, author, f"{doc['kind_label']} {number} {sent} par e-mail"
                  + (", à signer en ligne." if doc["kind"] == "devis" else "."), "all")
            return True, f"{doc['kind_label']} {sent} au client. Lien à transmettre aussi par WhatsApp : {options['portal_url']}"
        if action == "facturer":
            stage, percent, amount, error = _invoice_stage(post or {})
            if error:
                return False, error
            data = billing.invoice_from_devis(account, doc["ines_id"], stage, percent, amount)
            inv = BillingDoc.save("facture", data, doc.get("client_id"), author, doc["id"])
            what = inv["kind_label"]
            _note(fiche, author, f"{what} préparée depuis le devis {doc['number']} ({_euros(inv['amount_ttc'])} TTC).",
                  "team")
            return True, f"{what} préparée ({_euros(inv['amount_ttc'])} TTC) : relisez-la puis envoyez-la."
        if action == "reviser":
            data = billing.duplicate_devis(account, doc["ines_id"])
            new = BillingDoc.save("devis", data, doc.get("client_id"), author, doc["id"])
            _note(fiche, author, f"Révision {new['number']} créée depuis le devis {doc['number']}.", "team")
            return True, f"Révision {new['number']} créée en brouillon : modifiez-la puis envoyez-la."
        if action in ("accepter", "refuser"):
            accepted = action == "accepter"
            BillingDoc.refresh(doc["id"], billing.set_devis_decision(account, doc["ines_id"], accepted))
            _note(fiche, author, f"Devis {doc['number']} {'accepté' if accepted else 'refusé'} par le client "
                  "(réponse reçue hors ligne).", "all")
            return True, f"Devis {doc['number']} marqué {'accepté' if accepted else 'refusé'}."
        if action == "supprimer":
            billing.delete_draft(doc["kind"], account, doc["ines_id"])
            BillingDoc.delete(doc["id"])
            _note(fiche, author, f"Brouillon de {doc['kind_label'].lower()} supprimé.", "team")
            return True, "Brouillon supprimé."
        if action == "payee":
            method, amount, date, error = _payment(post or {}, doc)
            if error:
                return False, error
            data = billing.mark_paid(account, doc["ines_id"], method, amount, date)
            BillingDoc.refresh(doc["id"], data)
            number = data.get("number") or doc["number"]
            label = doc["kind_label"]
            if (data.get("status") or "") == "payee":
                _note(fiche, author, f"{label} {number} réglée ({PAY_METHODS[method].lower()}). Merci !", "all")
                return True, f"{label} {number} marquée payée."
            left = _euros(data.get("remainingDue"))
            _note(fiche, author, f"Règlement de {_euros(amount)} reçu pour la {label.lower()} {number} "
                  f"({PAY_METHODS[method].lower()}) ; reste dû : {left}.", "all")
            return True, f"Règlement partiel enregistré : reste dû {left}."
    except billing.BillingError as e:
        return False, str(e)
    return False, "Action impossible dans cet état."


def _payment(post, doc):
    """Formulaire « Enregistrer un règlement » → (mode, montant TTC ou None = tout le reste, date ISO, erreur)."""
    method = post.get("pay_method") or "virement"  # pas « method » : masquerait form.method (jeton CSRF)
    if method not in PAY_METHODS:
        return None, None, None, "Mode de règlement inconnu."
    raw = str(post.get("amount") or "").strip()
    amount = None
    if raw:
        amount = _amount(raw)
        if amount is None:
            return None, None, None, "Montant du règlement illisible (ex. 150 ou 81,50)."
        due = doc.get("remaining_due") or float(doc.get("amount_ttc") or 0)
        if amount >= due - 0.005:
            amount = None  # tout le reste dû : facture soldée
    date = str(post.get("paid_on") or "").strip()
    if date:
        try:
            day = datetime.date.fromisoformat(date)
        except ValueError:
            return None, None, None, "Date du règlement illisible."
        if day > datetime.date.today():
            return None, None, None, "La date du règlement ne peut pas être dans le futur."
    return method, amount, date or None, None


def _euros(value):
    return f"{float(value or 0):,.2f} €".replace(",", " ").replace(".", ",")


def preview_page(doc, post):
    """Aperçu de l'e-mail tel qu'INES l'enverra (identité, signature, bouton), dans une page à part."""
    try:
        data = billing.preview(doc["kind"], billing.OWN, doc["ines_id"], send_options_from(post or {}, doc))
    except billing.BillingError as e:
        return Response(f"<p style='font-family:sans-serif'>{php.h(str(e))}</p>", media_type="text/html", status_code=502)
    to = ", ".join(data.get("to") or []) or "(aucune adresse e-mail)"
    html = (f"<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>Aperçu de l'e-mail</title>"
            "<meta name='robots' content='noindex'></head><body style='margin:0;font-family:sans-serif;background:#f2f6f8'>"
            f"<div style='padding:14px 20px;background:#0b1720;color:#fff'><strong>Aperçu</strong> · À : {php.h(to)}<br>"
            f"Objet : {php.h(data.get('subject') or '')}</div>"
            f"<iframe sandbox='' title='E-mail' style='border:0;width:100%;height:calc(100vh - 70px)' "
            f"srcdoc=\"{php.h(data.get('html') or '')}\"></iframe></body></html>")
    return Response(html, media_type="text/html", headers={"Cache-Control": "no-store",
                                                          "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src https: data:; frame-src 'self'"})


def wa_share(phone, doc, client_name=""):
    """Lien WhatsApp (wa.me) avec un message prêt, envoyé depuis le téléphone de l'admin."""
    from urllib.parse import quote
    kind = "votre devis" if doc["kind"] == "devis" else "votre facture"
    text = (f"Bonjour {client_name}, voici {kind} {doc['number']} : {share_url(doc)}"
            + (" Vous pouvez le lire et le signer en ligne." if doc["kind"] == "devis" else ""))
    return wa_link(phone) + "?text=" + quote(text.replace("Bonjour ,", "Bonjour,"))


def pdf_response(doc):
    """PDF lu dans INES (jamais stocké ici)."""
    try:
        content = billing.pdf(doc["kind"], billing.OWN, doc["ines_id"])
    except billing.BillingError:
        return None
    name = f"{doc['kind']}-{doc['number'] or doc['id']}.pdf"
    return Response(content, media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="{name}"', "Cache-Control": "private, no-store"})


def on_ines_event(payload):
    """Webhook d'INES (signature vérifiée par routes/automation.ines_webhook) : relit le document dans
    INES (la référence), met à jour la copie et prévient le fil de la fiche.
    Renvoie False si INES ne répond pas (le webhook répond 503 et INES réessaie)."""
    if str(payload.get("event") or "").startswith("crm.contact."):
        from ..services import contacts_sync
        return contacts_sync.apply_ines_event(payload)
    doc = BillingDoc.by_ines(str(payload.get("document_id") or ""))
    if not doc:
        return True  # document hors DIGITA (POLYServices, INES) : rien à faire
    try:
        data = billing.fetch(doc["kind"], billing.OWN, doc["ines_id"])
    except billing.BillingError:
        return False
    BillingDoc.refresh(doc["id"], data)
    status = BillingDoc.fields_from_ines(data)["status"]
    if status == doc["status"]:
        return True
    fiche = db_fiche(doc)
    if not fiche:
        return True
    number = data.get("numero") or data.get("number") or doc["number"]
    message = {"accepte": ("client", f"Devis {number} accepté et signé en ligne."),
               "refuse": ("client", f"Devis {number} refusé."),
               "payee": ("system", f"Facture {number} réglée. Merci !")}.get(status)
    if message:
        _note(fiche, message[0], message[1], "all")
    return True


def db_fiche(doc):
    if not doc.get("client_id"):
        return None
    from .. import db
    return db.fetch("SELECT * FROM crm_clients WHERE id = ?", [doc["client_id"]])
