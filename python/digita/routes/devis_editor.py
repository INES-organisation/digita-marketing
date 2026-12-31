"""Éditeur de devis, comme dans INES (22/12/2026, repris de POLYServices) : client, objet, lignes (désignation,
quantité, prix HT, TVA de la ligne), TVA par défaut, validité, remise, identité de facturation, mentions, et aperçu
PDF en direct, sur une fiche client (routes/fiches.Ctx). INES reste la référence : chaque enregistrement est un PUT /devis/{id}.
Un devis accepté ne se modifie pas (INES 409) : « Créer une révision » en fait une copie modifiable.
"""
from starlette.responses import Response

from ..models import billing_doc as BillingDoc
from ..services import billing
from .common import redirect
from . import facturation

EDITABLE = ("brouillon", "envoye", "expire", "refuse")
MAX_LINES = 40


def _num(value, default=None):
    try:
        return float(str(value if value is not None else "").replace("\u202f", "").replace(" ", "").replace(",", ".")
                     .replace("€", "").replace("%", ""))
    except ValueError:
        return default


def body_from_form(post):
    """Formulaire de l'éditeur → corps INES (DevisUpdate / DevisPreviewRequest). (corps, erreur)."""
    raw = post.get("lines") or {}
    labels, qtys, prices, tvas = (raw.get(k) or [] for k in ("label", "qty", "price", "tva"))
    items = []
    for i, label in enumerate(labels):
        label = (label or "").strip()[:500]
        price = prices[i] if i < len(prices) else ""
        if not label and not str(price or "").strip():
            continue
        q, p = _num(qtys[i] if i < len(qtys) else "1", None), _num(price, None)
        if not label or q is None or p is None or q <= 0 or q > 100000 or abs(p) > 1000000:
            return None, f"Ligne {i + 1} illisible : désignation, quantité et prix HT (ex. 1250,00)."
        item = {"designation": label, "quantite": q, "prixUnitaire": round(p, 2), "total": round(q * p, 2)}
        tva = _num(tvas[i] if i < len(tvas) else "", None)
        if tva is not None and 0 <= tva <= 100:
            item["tax_rate"] = tva
        items.append(item)
    if not items:
        return None, "Ajoutez au moins une ligne au devis."
    if len(items) > MAX_LINES:
        return None, f"{MAX_LINES} lignes au plus."
    raw_tax = str(post.get("tax_rate") or "").strip()
    tax = _num(raw_tax, None) if raw_tax else 0.0  # franchise 293 B par défaut
    if tax is None or not 0 <= tax <= 100:
        return None, "TVA par défaut illisible."
    validity = int(_num(post.get("validite"), 30) or 30)
    body = {"client": (post.get("client") or "").strip()[:200] or "Client",
            "client_email": (post.get("client_email") or "").strip()[:255] or None,
            "client_phone": (post.get("client_phone") or "").strip()[:40] or None,
            "client_address": (post.get("client_address") or "").strip()[:300] or None,
            "titre": (post.get("titre") or "").strip()[:200] or "Devis",
            "montant": round(sum(i["total"] for i in items), 2), "tax_rate": tax,
            "validite": max(1, min(validity, 365)), "items": items,
            "notes": (post.get("notes") or "").strip()[:3000],
            "discount_percent": None, "discount_amount": None}
    mode, value = post.get("discount_mode") or "", _num(post.get("discount_value"), None)
    if mode == "percent" and value:
        if not 0 < value < 100:
            return None, "Remise en % entre 0 et 100."
        body["discount_percent"] = value
    elif mode == "amount" and value:
        if not 0 < value < body["montant"]:
            return None, "La remise doit être inférieure au total HT."
        body["discount_amount"] = round(value, 2)
    identity = (post.get("identity_id") or "").strip()[:36]
    body["billing_identity_id"] = identity or None
    return body, None


def _get(request, ctx, client_id, doc_id):
    from . import fiches
    fiche, doc = fiches._doc(ctx, client_id, doc_id)
    if not doc or doc["kind"] != "devis":
        return fiche, None
    return fiche, doc


def edit(request, ctx, client_id, doc_id, error=None, form=None):
    fiche, doc = _get(request, ctx, client_id, doc_id)
    if not doc:
        return ctx.not_found(request)
    account = billing.OWN
    back = f"{ctx.base}/{fiche['id']}#facturation"
    try:
        data = billing.fetch("devis", account, doc["ines_id"])
        identities = billing.identities(account)
    except billing.BillingError as e:
        ctx.flash(request, False, str(e))
        return redirect(back)
    status = data.get("statut") or doc["status"]
    items = data.get("items") or []
    devis = form or {
        "client": data.get("client") or fiche["name"], "client_email": data.get("client_email") or fiche.get("email") or "",
        "client_phone": data.get("client_phone") or fiche.get("phone") or "", "client_address": data.get("client_address") or "",
        "titre": data.get("titre") or "", "tax_rate": data.get("taxRate", 0), "validite": data.get("validite") or 30,
        "notes": data.get("notes") or "", "identity_id": data.get("billing_identity_id") or "",
        "discount_mode": "percent" if data.get("discount_percent") else ("amount" if data.get("discount_amount") else ""),
        "discount_value": data.get("discount_percent") or data.get("discount_amount") or "",
        "lines": [{"label": it.get("designation", ""), "qty": it.get("quantite", 1), "price": it.get("prixUnitaire", 0),
                   "tva": it.get("tax_rate", "")} for it in items],
    }
    if not devis["lines"]:
        devis["lines"] = [{"label": data.get("titre") or "", "qty": 1, "price": data.get("montant") or 0, "tva": ""}]
    return ctx.render(request, "devis-edit", f"Devis {doc['number']}", {
        "fiche": fiche, "doc": doc, "devis": devis, "status": status, "locked": status not in EDITABLE,
        "statusLabel": BillingDoc.LABELS.get(status, status), "identities": identities, "error": error,
        "taxRates": billing.TAX_RATES, "base": f"{ctx.base}/{fiche['id']}", "csrf": ctx.csrf,
        "editUrl": f"{ctx.base}/{fiche['id']}/devis/{doc['id']}", "back": back,
    })


def save(request, ctx, client_id, doc_id):
    fiche, doc = _get(request, ctx, client_id, doc_id)
    if not doc:
        return ctx.not_found(request)
    post = request.state.post
    body, error = body_from_form(post)
    if error:
        return edit(request, ctx, client_id, doc_id, error, _form_back(post))
    account = billing.OWN
    try:
        data = billing.update_devis(account, doc["ines_id"], body)
    except billing.BillingError as e:
        return edit(request, ctx, client_id, doc_id, str(e), _form_back(post))
    BillingDoc.refresh(doc["id"], data)
    facturation._note(fiche, ctx.author, f"Devis {doc['number']} modifié ({facturation._euros(data.get('montantTtc'))} TTC).",
                      "team")
    sent = doc["status"] in ("envoye", "expire")
    ctx.flash(request, True, f"Devis {doc['number']} enregistré."
              + (" Il a déjà été envoyé : renvoyez-le pour que le client voie la nouvelle version." if sent else ""))
    if post.get("then") == "stay":
        return redirect(f"{ctx.base}/{fiche['id']}/devis/{doc['id']}")
    return redirect(f"{ctx.base}/{fiche['id']}#facturation")


def preview_pdf(request, ctx, client_id, doc_id):
    """Aperçu PDF de la saisie en cours (appelé par l'éditeur, sans rien enregistrer)."""
    fiche, doc = _get(request, ctx, client_id, doc_id)
    if not doc:
        return ctx.not_found(request)
    body, error = body_from_form(request.state.post)
    if error:
        return Response(error, status_code=422, media_type="text/plain; charset=utf-8")
    body["numero"] = doc["number"]
    try:
        pdf = billing.preview_devis_pdf(billing.OWN, body)
    except billing.BillingError as e:
        return Response(str(e), status_code=502, media_type="text/plain; charset=utf-8")
    return Response(pdf, media_type="application/pdf", headers={"Cache-Control": "no-store",
                                                                 "Content-Disposition": "inline; filename=apercu.pdf"})


def _form_back(post):
    """Saisie renvoyée telle quelle dans l'éditeur après une erreur."""
    raw = post.get("lines") or {}
    labels = raw.get("label") or []
    lines = [{"label": labels[i], "qty": (raw.get("qty") or [""] * len(labels))[i] if i < len(raw.get("qty") or []) else 1,
              "price": (raw.get("price") or [])[i] if i < len(raw.get("price") or []) else "",
              "tva": (raw.get("tva") or [])[i] if i < len(raw.get("tva") or []) else ""} for i in range(len(labels))]
    keys = ("client", "client_email", "client_phone", "client_address", "titre", "tax_rate", "validite", "notes",
            "identity_id", "discount_mode", "discount_value")
    return {**{k: post.get(k, "") for k in keys}, "lines": lines or [{"label": "", "qty": 1, "price": "", "tva": ""}]}
