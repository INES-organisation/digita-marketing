"""Devis et factures DIGITA rangés dans INES (22/12/2026, repris de POLYServices) : numérotation, PDF, e-mail
et relances restent dans INES, sur le compte d'Anthony (celui qui porte INES_API_KEY). DIGITA et POLYServices
sont la même entreprise (TONY ALPHA 8.0) : une seule série de numéros, l'identité de facturation « DIGITA »
(en-tête, logo, mentions) se choisit à chaque devis, comme dans INES (listes lues en direct, jamais copiées).

L'e-mail d'INES porte le lien de la page du document sur DIGITA (`portal_url`) : le client lit, télécharge et
signe sur digita.buzz, sans compte.

TVA : envoyée explicitement (TONY ALPHA 8.0 est en franchise, art. 293 B du CGI : 0 % par défaut)."""
import httpx

from . import ines

OWN = "own"  # le compte INES qui porte INES_API_KEY (celui d'Anthony)
TAX_RATES = {"0": "0 % (franchise, art. 293 B du CGI)", "8.5": "8,5 % (taux normal Réunion)",
             "2.1": "2,1 % (taux réduit Réunion)", "20": "20 % (taux normal métropole)"}
MAX_LINES = 30
SIGNATURE_FIELDS = ("name", "full_name", "job_title", "company", "phone", "email", "website", "linkedin", "accent_color")


class BillingError(Exception):
    """Message lisible pour l'utilisateur."""


def account_of(_member=None):
    """Compte INES où ranger les documents : toujours celui de la clé API (pas de compte géré chez DIGITA)."""
    return OWN


def _call(method, path, account, **kw):
    if not ines.enabled():
        raise BillingError("La facturation INES n'est pas configurée sur ce site.")
    if not account:
        raise BillingError("Compte de facturation INES absent.")
    headers = dict(ines._headers())
    if account != OWN:
        headers["X-On-Behalf-Of"] = account
    try:
        r = httpx.request(method, ines._url(path), headers=headers, timeout=30, **kw)
    except httpx.HTTPError as e:
        raise BillingError("INES ne répond pas, réessayez dans un instant.") from e
    return _checked(r)


def _checked(r):
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = None
        raise BillingError(detail if isinstance(detail, str) else f"INES a refusé l'opération ({r.status_code}).")
    return r


def parse_lines(raw):
    """Lignes du formulaire (label[], qty[], price[]) → [{label, qty, price}] ; ValueError si illisible."""
    labels, qtys, prices = (raw.get(k) or [] for k in ("label", "qty", "price"))
    lines = []
    for label, qty, price in zip(labels, qtys, prices):
        label = (label or "").strip()[:300]
        if not label and not (price or "").strip():
            continue
        q = float((qty or "1").replace(",", ".").replace(" ", ""))
        p = float((price or "").replace(",", ".").replace(" ", ""))
        if not label or q <= 0 or p < 0 or q > 100000 or p > 1000000:
            raise ValueError(label)
        lines.append({"label": label, "qty": q, "price": round(p, 2)})
    if not lines or len(lines) > MAX_LINES:
        raise ValueError("lignes")
    return lines


def create_devis(account, client, title, lines, tax_rate, validity=30, notes="", identity_id=None, contact_id=None):
    """`client` : {name, email, phone, address}. `contact_id` : contact INES de la fiche (lien CRM)."""
    items = [{"designation": x["label"], "quantite": x["qty"], "prixUnitaire": x["price"],
              "total": round(x["qty"] * x["price"], 2)} for x in lines]
    body = {"client": client["name"], "client_email": client.get("email") or None,
            "client_phone": client.get("phone") or None, "client_address": client.get("address") or None,
            "titre": title, "montant": round(sum(i["total"] for i in items), 2),
            "tax_rate": tax_rate, "validite": validity, "items": items, "notes": notes or None}
    if identity_id:
        body["billing_identity_id"] = identity_id
    if contact_id:
        body["client_id"] = contact_id
    return _call("POST", "/api/v1/devis/", account, json=body).json()


def _base(kind):
    return "/api/v1/devis" if kind == "devis" else "/api/v1/invoices"


def fetch(kind, account, ines_id):
    return _call("GET", f"{_base(kind)}/{ines_id}", account).json()


def send_options(portal_url, identity_id=None, signature_id=None):
    opts = {"portal_url": portal_url, "include_portal_link": True}
    if identity_id:
        opts["billing_identity_id"] = identity_id
    if signature_id:
        opts["email_signature_id"] = signature_id
    return opts


def send(kind, account, ines_id, options=None):
    """E-mail au client par INES (PDF joint, bouton vers la page du document sur DIGITA)."""
    return _call("POST", f"{_base(kind)}/{ines_id}/send", account, json=options or {}).json()


def preview(kind, account, ines_id, options=None):
    """{subject, html, to} de l'e-mail, sans rien envoyer (même rendu que l'envoi)."""
    return _call("POST", f"{_base(kind)}/{ines_id}/preview-email", account, json=options or {}).json()


# ---------------------------------------------------------------- éditeur de devis (comme dans INES)
def update_devis(account, ines_id, body):
    """Enregistre le devis (lignes, TVA, remise, client, identité…). INES refuse un devis accepté (409)."""
    return _call("PUT", f"/api/v1/devis/{ines_id}", account, json=body).json()


def preview_devis_pdf(account, body):
    """PDF du devis tel que saisi, sans rien enregistrer (aperçu en direct de l'éditeur)."""
    return _call("POST", "/api/v1/devis/preview-pdf", account, json=body).content


def duplicate_devis(account, ines_id):
    """Révision : copie modifiable d'un devis accepté, refusé ou expiré (nouveau numéro)."""
    return _call("POST", f"/api/v1/devis/{ines_id}/duplicate", account).json()


def set_devis_decision(account, ines_id, accepted):
    """Accord ou refus donné hors ligne (papier, téléphone) : noté par l'émetteur."""
    return _call("POST", f"/api/v1/devis/{ines_id}/{'accept' if accepted else 'refuse'}", account).json()


def public_link(account, ines_id):
    return _call("POST", f"/api/v1/devis/{ines_id}/public-link", account).json().get("url") or ""


def invoice_from_devis(account, ines_id, stage="full", percent=None, amount_ttc=None):
    """Facture tirée d'un devis accepté : totale, d'acompte (pourcentage ou montant TTC) ou de solde (le reste,
    acomptes déduits). INES numérote, vérifie qu'on ne dépasse jamais le devis et met les mentions."""
    body = {"stage": stage}
    if stage == "acompte":
        body.update({k: v for k, v in (("percent", percent), ("amount_ttc", amount_ttc)) if v is not None})
    return _call("POST", f"/api/v1/devis/{ines_id}/convert", account, json=body).json()


def delete_draft(kind, account, ines_id):
    """Brouillon supprimé dans INES (un document numéroté ne se supprime jamais)."""
    _call("DELETE", f"{_base(kind)}/{ines_id}", account)


def mark_paid(account, ines_id, method="virement", amount=None, date=None):
    """Règlement reçu (virement, chèque, espèces, carte…) : total par défaut, partiel avec `amount` (TTC).
    INES l'accepte aussi sur un brouillon : la facture reçoit alors son numéro définitif."""
    body = {"method": method}
    if amount is not None:
        body["amount"] = amount
    if date:
        body["date"] = f"{date}T12:00:00"
    return _call("POST", f"/api/v1/invoices/{ines_id}/pay", account, json=body).json()


def pdf(kind, account, ines_id):
    return _call("GET", f"{_base(kind)}/{ines_id}/pdf", account).content


# ---------------------------------------------------------------- identités et signatures (réglages INES)
def identities(account, with_logo=False):
    """Identités de facturation du compte (nom, raison sociale…), la principale d'abord. `with_logo` : avec le
    logo (data: URL d'INES, jusqu'à 600×300), seulement pour la page des signatures."""
    keys = ("id", "name", "legal_name", "is_default", "email_signature_id", "contact_email") + (
        ("logo_url", "accent_color") if with_logo else ())
    return [{k: i.get(k) for k in keys} for i in _call("GET", "/api/v1/billing-identities", account).json()]


IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
MAX_IMAGE = 2 * 1024 * 1024  # comme INES


def _image(upload):
    """(nom, type, contenu) d'un fichier envoyé → tuple httpx, ou BillingError lisible."""
    name, ctype, content = upload
    if ctype not in IMAGE_TYPES:
        raise BillingError("Image en JPEG, PNG, WebP ou GIF seulement.")
    if not content or len(content) > MAX_IMAGE:
        raise BillingError("Image vide ou trop lourde (2 Mo au plus).")
    return {"file": (name or "image", content, ctype)}


def set_signature_photo(account, signature_id, upload):
    """Photo (ou logo) ronde de la signature, recadrée par INES (300×300)."""
    return _call("POST", f"/api/v1/email-signatures/{signature_id}/logo", account, files=_image(upload)).json()


def remove_signature_photo(account, signature_id):
    return _call("DELETE", f"/api/v1/email-signatures/{signature_id}/logo", account).json()


def set_identity_logo(account, identity_id, upload):
    """Logo de l'identité : en-tête des devis, factures et e-mails. """
    if account != OWN:
        raise BillingError("Le logo d'une identité se change dans INES.")
    return _call("POST", f"/api/v1/billing-identities/{identity_id}/logo", account, files=_image(upload)).json()


def remove_identity_logo(account, identity_id):
    if account != OWN:
        raise BillingError("Le logo d'une identité se change dans INES.")
    return _call("DELETE", f"/api/v1/billing-identities/{identity_id}/logo", account)


def signatures(account):
    return _call("GET", "/api/v1/email-signatures", account).json()


def save_signature(account, data, signature_id=None):
    body = {k: (data.get(k) or "")[:300] for k in SIGNATURE_FIELDS if k in data}
    if signature_id:
        return _call("PUT", f"/api/v1/email-signatures/{signature_id}", account, json=body).json()
    return _call("POST", "/api/v1/email-signatures", account, json=body).json()


def delete_signature(account, signature_id):
    _call("DELETE", f"/api/v1/email-signatures/{signature_id}", account)


def safe_lists(account):
    """(identités, signatures) pour un formulaire ; listes vides si INES ne répond pas."""
    try:
        return identities(account), signatures(account)
    except BillingError:
        return [], []


# ---------------------------------------------------------------- signature en ligne (API publique d'INES)
def public_token(public_url):
    """Jeton du lien public INES d'un devis (…/devis-en-ligne/<jeton>)."""
    return (public_url or "").rstrip("/").rsplit("/", 1)[-1] if "/devis-en-ligne/" in (public_url or "") else ""


def _public(method, path, client_ip=None, **kw):
    headers = {"X-Forwarded-For": client_ip, "X-Real-IP": client_ip} if client_ip else {}
    try:
        r = httpx.request(method, ines._url(f"/api/v1/public/devis/{path}"), headers=headers, timeout=20, **kw)
    except httpx.HTTPError as e:
        raise BillingError("Service momentanément indisponible, réessayez dans un instant.") from e
    return _checked(r)


def public_devis(token):
    return _public("GET", token).json()


def public_pdf(token):
    return _public("GET", f"{token}/pdf").content


def accept(token, name, client_ip=None):
    """Signature « bon pour accord » (nom du signataire, IP gardée par INES)."""
    return _public("POST", f"{token}/accept", client_ip, json={"name": name}).json()


def refuse(token, reason="", client_ip=None):
    return _public("POST", f"{token}/refuse", client_ip, json={"reason": reason}).json()
