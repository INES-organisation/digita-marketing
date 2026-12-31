"""Fiches clients et prospects de l'admin DIGITA (22/12/2026, repris de POLYServices : routes/fiches.py) :
coordonnées, fil avec le client, documents, devis et factures (INES), lien de son espace sans inscription, envoi
par e-mail (identité et signature d'INES au choix, aperçu) ou par WhatsApp. Pages et accès : routes/clients.py.

Exemple : un prospect appelle → « Nouveau prospect + devis » → le devis est préparé dans INES, relu (PDF, aperçu
de l'e-mail), puis envoyé ; le client le signe sur digita.buzz."""
import logging
import os
from dataclasses import dataclass
from typing import Callable

from .. import php, security
from ..models import billing_doc as BillingDoc
from ..models import client as ProClient
from ..services import billing, contacts_sync, email
from .common import redirect
from . import facturation
from .portail import file_response

log = logging.getLogger("digita.fiches")
LIMITS = {"name": 120, "company": 120, "email": 255, "phone": 30, "commune": 80, "address": 255, "notes": 5000}


@dataclass
class Ctx:
    """Rendu et messages de l'admin (routes/clients.py)."""
    base: str                      # /admin/clients
    render: Callable               # (request, vue, titre, données) → réponse
    flash: Callable                # (request, ok, message)
    not_found: Callable            # (request) → réponse
    author: str = "admin"
    sender: str = "DIGITA"
    csrf: bool = False


def _post(request, name, default=""):
    value = request.state.post.get(name, default)
    return php.trim(value) if isinstance(value, str) else default


def form_values(request):
    v = {k: _post(request, k) for k in ProClient.FIELDS}
    v["kind"] = v["kind"] if v["kind"] in ProClient.KINDS else "client"
    v["email"] = v["email"].lower()
    v["tags"] = ProClient.clean_tags(v["tags"])
    v = {k: (val[:LIMITS[k]] if k in LIMITS else val) for k, val in v.items()}
    errors = []
    if len(v["name"]) < 2:
        errors.append("Indiquez le nom du client.")
    if v["email"] and not security.valid_email(v["email"]):
        errors.append("Adresse e-mail invalide.")
    if not v["email"] and not v["phone"]:
        errors.append("Indiquez au moins un téléphone ou une adresse e-mail.")
    return v, errors


def _has_lines(post):
    lines = post.get("lines") or {}
    return any((x or "").strip() for x in (lines.get("label") or []))


def _get(ctx, client_id):
    return ProClient.get(client_id)


def _lists(ctx):
    """Identités et signatures d'INES pour les formulaires (vides si INES ne répond pas)."""
    return billing.safe_lists(billing.OWN)


# ---------------------------------------------------------------- pages
def new_form(request, ctx, values=None, errors=None):
    q = request.query_params
    values = values or {"kind": q.get("type", "prospect"), "name": q.get("name", ""), "email": q.get("email", ""),
                         "phone": q.get("phone", ""), "company": q.get("company", ""), "notes": q.get("notes", "")}
    identities, _sigs = _lists(ctx)
    return ctx.render(request, "fiche-new", "Nouveau client ou prospect", {
        "c": values, "errors": errors or [], "kinds": ProClient.KINDS, "base": ctx.base,
        "taxRates": billing.TAX_RATES, "identities": identities, "billingReady": billing.ines.enabled(),
        "withDevis": q.get("devis") == "1" or bool(values.get("_devis")), "csrf": ctx.csrf, "isAdmin": True})


def create(request, ctx):
    v, errors = form_values(request)
    post = request.state.post
    if errors:
        return new_form(request, ctx, {**v, "_devis": _has_lines(post)}, errors)
    fiche = ProClient.create(v)
    contacts_sync.on_saved(fiche["id"])
    msg = f"{ProClient.KINDS[v['kind']]} ajouté : {v['name']}."
    ok = True
    if _has_lines(post):
        ok, devis_msg, _doc = facturation.create_devis_for_fiche(fiche, post, ctx.author)
        msg += " " + devis_msg
    ctx.flash(request, ok, msg)
    return redirect(f"{ctx.base}/{fiche['id']}" + ("#facturation" if _has_lines(post) else ""))


def show(request, ctx, client_id, errors=None, values=None):
    fiche = _get(ctx, client_id)
    if not fiche:
        return ctx.not_found(request)
    ProClient.mark_read(fiche["id"], "owner")
    identities, signatures = _lists(ctx)
    docs = BillingDoc.for_client(fiche["id"])
    for d in docs:
        if d["status"] != "brouillon":
            d["share_url"] = facturation.share_url(d)
            d["wa_url"] = facturation.wa_share(fiche["phone"], d, fiche["name"]) if fiche.get("phone") else None
    return ctx.render(request, "fiche", fiche["name"], {
        "fiche": fiche, "c": {**fiche, **(values or {})}, "errors": errors or [], "base": f"{ctx.base}/{fiche['id']}",
        "listBase": ctx.base, "kinds": ProClient.KINDS,
        "events": ProClient.events(fiche["id"], "owner"), "documents": ProClient.documents(fiche["id"], "owner"),
        "docKinds": ProClient.DOC_KINDS, "audiences": ProClient.AUDIENCES, "billingDocs": docs,
        "taxRates": billing.TAX_RATES, "identities": identities, "signatures": signatures,
        "billingReady": billing.ines.enabled(), "portalUrl": facturation.portal_url(fiche),
        "waPortal": _wa_portal(fiche, ctx), "csrf": ctx.csrf, "isAdmin": True, "actions": facturation.ACTIONS,
        "signaturesUrl": "/admin/signatures", "projects": ProClient.projects(fiche),
        "siteRequests": ProClient.site_requests(fiche), "inesUrl": _ines_url(fiche),
    })


def _ines_url(fiche):
    if not fiche.get("ines_contact_id"):
        return None
    return os.getenv("INES_PUBLIC_URL", "https://ines.weballone.com").rstrip("/") + f"/crm/contacts/{fiche['ines_contact_id']}"


def _wa_portal(fiche, ctx):
    if not fiche.get("phone"):
        return None
    from urllib.parse import quote
    text = f"Bonjour {fiche['name']}, voici le lien de votre espace {ctx.sender} " \
           f"(devis, factures, documents, messages) : {facturation.portal_url(fiche)}"
    return facturation.wa_link(fiche["phone"]) + "?text=" + quote(text)


def save(request, ctx, client_id):
    fiche = _get(ctx, client_id)
    if not fiche:
        return ctx.not_found(request)
    if request.state.post.get("delete"):
        ProClient.delete(fiche["id"])
        contacts_sync.on_deleted(fiche.get("ines_contact_id"))
        ctx.flash(request, True, f"Fiche supprimée : {fiche['name']}.")
        return redirect(ctx.base)
    v, errors = form_values(request)
    if errors:
        return show(request, ctx, client_id, errors, v)
    ProClient.update(fiche["id"], v)
    contacts_sync.on_saved(fiche["id"])
    ctx.flash(request, True, "Fiche enregistrée (et synchronisée avec INES).")
    return redirect(f"{ctx.base}/{fiche['id']}")


# ---------------------------------------------------------------- fil, documents, lien
def message(request, ctx, client_id):
    fiche = _get(ctx, client_id)
    if not fiche:
        return ctx.not_found(request)
    body = _post(request, "message")[:3000]
    to = _post(request, "to")
    back = f"{ctx.base}/{fiche['id']}#echanges"
    if len(body) < 2:
        ctx.flash(request, False, "Message vide.")
        return redirect(back)
    if to == "note":
        ProClient.add_event(fiche["id"], ctx.author, body, "owner", "note")
        ctx.flash(request, True, "Note ajoutée (jamais visible par le client).")
        return redirect(back)
    ProClient.add_event(fiche["id"], ctx.author, body, "all")
    if not fiche.get("email"):
        ctx.flash(request, True, "Message visible dans l'espace du client ; pas d'e-mail sur sa fiche, transmettez-lui le lien.")
        return redirect(back)
    try:
        email.send_fiche_message(fiche, ctx.sender, body, facturation.portal_url(fiche))
        ctx.flash(request, True, "Message envoyé (espace du client et e-mail).")
    except Exception as e:  # noqa: BLE001
        log.warning("Message de la fiche %s non envoyé par e-mail : %s", fiche["id"], e)
        ctx.flash(request, False, "Message visible dans l'espace du client, mais l'e-mail n'est pas parti.")
    return redirect(back)


def upload(request, ctx, client_id):
    fiche = _get(ctx, client_id)
    if not fiche:
        return ctx.not_found(request)
    files = [(f[0], f[-1]) for f in request.state.files.get("files", []) if f[0]]
    audience = "owner" if _post(request, "audience") == "owner" else "all"
    saved, refused = ProClient.add_documents(fiche, files, _post(request, "kind"), _post(request, "title")[:200],
                                             audience, ctx.author)
    if saved and audience == "all":
        ProClient.add_event(fiche["id"], ctx.author, f"Document ajouté : {', '.join(saved)}.")
    msg = (f"{len(saved)} document(s) ajouté(s). " if saved else "") + " ".join(refused)
    ctx.flash(request, bool(saved) and not refused, msg.strip() or "Choisissez au moins un fichier (photo ou PDF).")
    return redirect(f"{ctx.base}/{fiche['id']}#documents")


def document(request, ctx, client_id, doc_id):
    fiche = _get(ctx, client_id)
    doc = ProClient.document(fiche["id"], doc_id, "owner") if fiche else None
    path = ProClient.document_path(fiche["id"], doc) if doc else None
    return file_response(request, doc, path) if path else ctx.not_found(request)


def document_delete(request, ctx, client_id, doc_id):
    fiche = _get(ctx, client_id)
    doc = ProClient.document(fiche["id"], doc_id, "owner") if fiche else None
    if not doc:
        return ctx.not_found(request)
    ProClient.delete_document(fiche["id"], doc)
    ctx.flash(request, True, "Document supprimé.")
    return redirect(f"{ctx.base}/{fiche['id']}#documents")


def portal_link(request, ctx, client_id):
    """Envoie le lien de l'espace par e-mail, ou en crée un nouveau (l'ancien ne marche plus)."""
    fiche = _get(ctx, client_id)
    if not fiche:
        return ctx.not_found(request)
    if _post(request, "renew"):
        ProClient.renew_token(fiche)
        ctx.flash(request, True, "Nouveau lien créé : l'ancien ne fonctionne plus.")
    elif not fiche.get("email"):
        ctx.flash(request, False, "Pas d'adresse e-mail sur la fiche : envoyez le lien par WhatsApp.")
    else:
        try:
            email.send_portal_link(fiche, ctx.sender, facturation.portal_url(fiche))
            ProClient.add_event(fiche["id"], ctx.author, "Lien de l'espace envoyé par e-mail.", "owner", "note")
            ctx.flash(request, True, f"Lien de l'espace envoyé à {fiche['email']}.")
        except Exception as e:  # noqa: BLE001
            log.warning("Lien de l'espace (fiche %s) non envoyé : %s", fiche["id"], e)
            ctx.flash(request, False, "L'e-mail n'est pas parti, réessayez.")
    return redirect(f"{ctx.base}/{fiche['id']}#lien")


# ---------------------------------------------------------------- devis et factures
def devis(request, ctx, client_id):
    fiche = _get(ctx, client_id)
    if not fiche:
        return ctx.not_found(request)
    ok, msg, _doc = facturation.create_devis_for_fiche(fiche, request.state.post, ctx.author)
    ctx.flash(request, ok, msg)
    return redirect(f"{ctx.base}/{fiche['id']}#facturation")


def _doc(ctx, client_id, doc_id):
    fiche = _get(ctx, client_id)
    doc = BillingDoc.get_for_client(doc_id, fiche["id"]) if fiche else None
    return fiche, doc


def billing_update(request, ctx, client_id, doc_id):
    fiche, doc = _doc(ctx, client_id, doc_id)
    if not doc:
        return ctx.not_found(request)
    ok, msg = facturation.billing_action(doc, fiche, _post(request, "action"), ctx.author, request.state.post)
    ctx.flash(request, ok, msg)
    return redirect(f"{ctx.base}/{fiche['id']}#facturation")


def billing_preview(request, ctx, client_id, doc_id):
    fiche, doc = _doc(ctx, client_id, doc_id)
    return facturation.preview_page(doc, request.state.post) if doc else ctx.not_found(request)


def billing_pdf(request, ctx, client_id, doc_id):
    _fiche, doc = _doc(ctx, client_id, doc_id)
    resp = facturation.pdf_response(doc) if doc else None
    return resp or ctx.not_found(request)


# ---------------------------------------------------------------- signatures d'e-mail (réglages INES)
def signatures(request, ctx, edit_id=None):
    account = billing.OWN
    try:
        sigs, idents = billing.signatures(account), billing.identities(account, with_logo=True)
        error = None
    except billing.BillingError as e:
        sigs, idents, error = [], [], str(e)
    names = {s["id"]: s["name"] for s in sigs}
    for sig in sigs:  # identité qui l'utilise (logo en tête de l'aperçu), sinon la principale
        sig["identity"] = next((i for i in idents if i.get("email_signature_id") == sig["id"]),
                               next((i for i in idents if i.get("is_default")), idents[0] if idents else None))
    return ctx.render(request, "signatures", "Signatures d'e-mail", {
        "signatures": sigs, "identities": idents, "names": names, "error": error, "csrf": ctx.csrf,
        "base": "/admin/signatures", "fields": billing.SIGNATURE_FIELDS, "isAdmin": True})


def identity_logo(request, ctx, identity_id):
    """Logo d'une identité de facturation (en-tête des devis, factures et e-mails)."""
    base = "/admin/signatures"
    logo = [f for f in request.state.files.get("logo", []) if f[0]]
    try:
        if request.state.post.get("remove_logo"):
            billing.remove_identity_logo(billing.OWN, identity_id)
            ctx.flash(request, True, "Logo retiré de l'identité.")
        elif logo:
            billing.set_identity_logo(billing.OWN, identity_id, logo[0])
            ctx.flash(request, True, "Logo de l'identité mis à jour (devis, factures et e-mails).")
        else:
            ctx.flash(request, False, "Choisissez une image.")
    except billing.BillingError as e:
        ctx.flash(request, False, str(e))
    return redirect(base + "#identites")


def signature_save(request, ctx, signature_id=None):
    base = "/admin/signatures"
    account = billing.OWN
    post = request.state.post
    try:
        photo = [f for f in request.state.files.get("photo", []) if f[0]]
        if signature_id and post.get("delete"):
            billing.delete_signature(account, signature_id)
            ctx.flash(request, True, "Signature supprimée (aussi dans INES).")
        elif signature_id and post.get("remove_photo"):
            billing.remove_signature_photo(account, signature_id)
            ctx.flash(request, True, "Photo retirée de la signature.")
        else:
            data = {k: _post(request, k) for k in billing.SIGNATURE_FIELDS}
            if len(data["name"]) < 2:
                ctx.flash(request, False, "Donnez un nom à la signature (par exemple : Devis DIGITA).")
                return redirect(base)
            saved = billing.save_signature(account, data, signature_id)
            if photo:
                billing.set_signature_photo(account, signature_id or saved["id"], photo[0])
            ctx.flash(request, True, "Signature enregistrée (aussi dans INES)." + (" Photo mise à jour." if photo else ""))
    except billing.BillingError as e:
        ctx.flash(request, False, str(e))
    return redirect(base)
