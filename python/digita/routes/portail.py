"""Pages publiques sans inscription des clients DIGITA (22/12/2026, reprises de POLYServices : routes/portail.py) :

- /document/<jeton> : un devis ou une facture envoyé au client (lien de l'e-mail d'INES et du message
  WhatsApp). Lecture, PDF, signature « bon pour accord » ou refus d'un devis (API publique d'INES : la
  signature, le nom et l'IP du signataire restent dans INES, la référence).
- /espace/<jeton> : l'espace d'une fiche client : devis et factures envoyés, documents, messages, dépôt de
  photos et de PDF (contrats signés, logos, visuels…).

Les jetons font 32 octets aléatoires ; une fiche peut recevoir un nouveau lien (l'ancien ne marche plus).
Pas de paiement en ligne ici pour l'instant."""
import logging

from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse

from .. import config, php, security
from ..models import billing_doc as BillingDoc
from ..models import client as ProClient
from ..render import render_view
from ..services import billing, email
from .common import not_found, redirect
from . import facturation

log = logging.getLogger("digita.portail")
CSS = ["/assets/css/espace-client.css"]
NOINDEX = "noindex, nofollow"


def _owner(fiche):
    """(nom affiché, e-mail de l'admin, URL de la fiche dans l'admin)."""
    return "DIGITA", config.ADMIN_EMAIL, f"{config.APP_URL.rstrip('/')}/admin/clients/{fiche['id']}"


def _space_of(doc):
    """Lien « mon espace » d'un document : l'espace de la fiche."""
    fiche = facturation.db_fiche(doc)
    return f"/espace/{ProClient.portal_token(fiche)}" if fiche else None


# ---------------------------------------------------------------- un document
def document(request, token):
    doc = BillingDoc.by_share(token)
    if not doc:
        return not_found(request, metaRobots=NOINDEX)
    public, error = None, None
    if doc["kind"] == "devis" and billing.public_token(doc.get("public_url")):
        try:
            public = billing.public_devis(billing.public_token(doc["public_url"]))
        except billing.BillingError as e:
            error = str(e)
    status = (public or {}).get("statut") or doc["status"]
    return render_view(request, "portail/document", {
        "title": f"{doc['kind_label']} {doc['number']} | DIGITA", "metaRobots": NOINDEX, "extraCss": CSS,
        "doc": doc, "public": public, "status": status, "statusLabel": BillingDoc.LABELS.get(status, status),
        "issuer": (public or {}).get("emetteur") or "DIGITA", "token": token, "space": _space_of(doc),
        "canSign": doc["kind"] == "devis" and status == "envoye" and public is not None,
        "flash": request.session.pop("doc_flash", None), "error": error,
    })


def document_pdf(request, token):
    doc = BillingDoc.by_share(token)
    if not doc:
        return not_found(request, metaRobots=NOINDEX)
    resp = facturation.pdf_response(doc)
    if resp:
        resp.headers["X-Robots-Tag"] = "noindex"
    return resp or not_found(request, metaRobots=NOINDEX)


async def document_decide(request, token):
    """Signature (bon pour accord) ou refus d'un devis, par le client."""
    form = await request.form()
    security.check_csrf(request, form)
    security.check_rate(request, "contact")
    doc = await run_in_threadpool(BillingDoc.by_share, token)
    ines_token = billing.public_token((doc or {}).get("public_url"))
    if not doc or doc["kind"] != "devis" or not ines_token:
        return not_found(request, metaRobots=NOINDEX)
    accept = form.get("decision") == "accepter"
    name = php.trim(form.get("name", ""))[:200]
    if accept and (len(name) < 2 or not form.get("agree")):
        request.session["doc_flash"] = {"ok": False, "message": "Indiquez vos nom et prénom et cochez « Bon pour accord »."}
        return redirect(f"/document/{token}#decision")
    try:
        if accept:
            await run_in_threadpool(billing.accept, ines_token, name, security.remote_addr(request))
        else:
            await run_in_threadpool(billing.refuse, ines_token, php.trim(form.get("reason", ""))[:1000],
                                    security.remote_addr(request))
    except billing.BillingError as e:
        request.session["doc_flash"] = {"ok": False, "message": str(e)}
        return redirect(f"/document/{token}#decision")
    await run_in_threadpool(_after_decision, doc, accept, name, php.trim(form.get("reason", ""))[:1000])
    request.session["doc_flash"] = {"ok": True, "message": "Merci : votre accord est enregistré. Nous revenons vers vous très vite."
                                    if accept else "C'est noté : le devis est refusé. Merci de votre réponse."}
    return redirect(f"/document/{token}")


def _after_decision(doc, accepted, name, reason):
    """Copie locale et fil à jour tout de suite (le webhook d'INES, arrivé avant ou après, n'en remet pas)."""
    fresh = BillingDoc.by_ines(doc["ines_id"]) or doc
    target = "accepte" if accepted else "refuse"
    if fresh["status"] == target:
        return
    BillingDoc.refresh(doc["id"], {"numero": doc["number"], "titre": doc["title"], "montant": doc["amount_ht"],
                                   "montantTtc": doc["amount_ttc"], "statut": target})
    text = (f"Devis {doc['number']} accepté et signé en ligne par {name}." if accepted
            else f"Devis {doc['number']} refusé en ligne." + (f" Motif : {reason}" if reason else ""))
    fiche = facturation.db_fiche(doc)
    if not fiche:
        return
    facturation._note(fiche, "client", text, "all")
    try:
        _name, to, url = _owner(fiche)
        email.send_owner_notice(to, f"{fiche['name']} : devis {doc['number']} {'signé' if accepted else 'refusé'}", text, url)
    except Exception as e:  # noqa: BLE001
        log.warning("Avis de décision du devis %s non envoyé : %s", doc["number"], e)


# ---------------------------------------------------------------- l'espace d'une fiche
def _fiche(token):
    return ProClient.by_token(token)


def space(request, token):
    fiche = _fiche(token)
    if not fiche:
        return not_found(request, metaRobots=NOINDEX)
    ProClient.mark_read(fiche["id"], "client")
    owner_name, _to, _url = _owner(fiche)
    docs = BillingDoc.for_client(fiche["id"], "client")
    for d in docs:
        d["share_url"] = f"/document/{BillingDoc.share_token(d)}"
    return render_view(request, "portail/espace", {
        "title": f"Mon espace {owner_name}", "metaRobots": NOINDEX, "extraCss": CSS, "fiche": fiche,
        "ownerName": owner_name, "member": None, "billingDocs": docs, "documents": ProClient.documents(fiche["id"], "client"),
        "events": ProClient.events(fiche["id"], "client"), "token": token,
        "flash": request.session.pop("space_flash", None),
    })


async def space_message(request, token):
    form = await request.form()
    security.check_csrf(request, form)
    security.check_rate(request, "contact")
    fiche = await run_in_threadpool(_fiche, token)
    if not fiche:
        return not_found(request, metaRobots=NOINDEX)
    body = php.trim(form.get("message", ""))[:3000]
    if len(body) < 2:
        request.session["space_flash"] = {"ok": False, "message": "Votre message est vide."}
        return redirect(f"/espace/{token}#echanges")
    await run_in_threadpool(ProClient.add_event, fiche["id"], "client", body)
    _name, to, url = await run_in_threadpool(_owner, fiche)
    try:
        await run_in_threadpool(email.send_owner_notice, to, f"Message de {fiche['name']}",
                                f"{fiche['name']} vous a écrit depuis son espace :", url, body)
    except Exception as e:  # noqa: BLE001
        log.warning("Avis de message (fiche %s) non envoyé : %s", fiche["id"], e)
    request.session["space_flash"] = {"ok": True, "message": "Message envoyé. Nous vous répondons rapidement."}
    return redirect(f"/espace/{token}#echanges")


async def space_upload(request, token):
    form = await request.form()
    security.check_csrf(request, form)
    security.check_rate(request, "contact")
    fiche = await run_in_threadpool(_fiche, token)
    if not fiche:
        return not_found(request, metaRobots=NOINDEX)
    files = [(f.filename, await f.read()) for f in form.getlist("files") if not isinstance(f, str) and f.filename]
    title = php.trim(form.get("title", ""))[:200]
    kind = php.trim(form.get("kind", "autre"))
    saved, refused = await run_in_threadpool(ProClient.add_documents, fiche, files, kind, title, "all", "client")
    if saved:
        await run_in_threadpool(ProClient.add_event, fiche["id"], "client", f"Document ajouté : {', '.join(saved)}.")
        _name, to, url = await run_in_threadpool(_owner, fiche)
        try:
            await run_in_threadpool(email.send_owner_notice, to, f"{fiche['name']} a déposé un document",
                                    f"Nouveau(x) document(s) : {', '.join(saved)}.", url)
        except Exception as e:  # noqa: BLE001
            log.warning("Avis de dépôt (fiche %s) non envoyé : %s", fiche["id"], e)
    msg = (f"{len(saved)} document(s) ajouté(s). " if saved else "") + " ".join(refused)
    request.session["space_flash"] = {"ok": bool(saved) and not refused, "message": msg.strip() or "Choisissez au moins un fichier."}
    return redirect(f"/espace/{token}#documents")


def space_document(request, token, doc_id):
    fiche = _fiche(token)
    doc = ProClient.document(fiche["id"], doc_id, "client") if fiche else None
    path = ProClient.document_path(fiche["id"], doc) if doc else None
    if not path:
        return not_found(request, metaRobots=NOINDEX)
    return file_response(request, doc, path)


def file_response(request, doc, path):
    ext = ".pdf" if doc["file_name"].endswith(".pdf") else "." + doc["file_name"].rsplit(".", 1)[-1]
    safe = "".join(c if c.isalnum() or c in " -_" else "-" for c in doc["title"])[:80].strip() or "document"
    disposition = "attachment" if request.query_params.get("telecharger") else "inline"
    return FileResponse(path, headers={"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex",
                                       "Content-Disposition": f'{disposition}; filename="{safe}{ext}"'})
