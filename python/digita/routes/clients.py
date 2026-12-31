"""Admin › Clients (22/12/2026) : fiches clients et prospects, devis et factures par INES, documents, messages,
signatures d'e-mail. Les écrans viennent de POLYServices (routes/fiches.py, devis_editor.py, facturation.py) ;
ici, seulement l'accès admin et le rendu dans le gabarit de l'admin DIGITA."""
from ..models import billing_doc as BillingDoc
from ..models import client as Client
from ..services import ines
from . import devis_editor, fiches
from .admin import _current_user, _flash, _view, admin_only
from .common import not_found, redirect


def _flashes(request):
    return {"success": request.session.pop("success_message", None),
            "error": request.session.pop("error_message", None)}


def _ctx():
    def render(request, view, title, data):
        return _view(request, f"admin/clients/{view}", {"pageTitle": title, "section": "clients", **data,
                                                        **_flashes(request), "currentUser": _current_user(request)})

    def flash(request, ok, message):
        _flash(request, "success" if ok else "error", message)
    return fiches.Ctx("/admin/clients", render, flash, not_found)


@admin_only
def clients_list(request):
    q = (request.query_params.get("q") or "").strip()[:100]
    kind = request.query_params.get("type") or None
    overview = BillingDoc.own_overview() if ines.enabled() else None
    return _view(request, "admin/clients/clients", {
        "pageTitle": "Clients", "section": "clients", "fiches": Client.listing(q, kind), "unread": Client.unread_by_owner(),
        "kinds": Client.KINDS, "q": q, "kind": kind or "", "billing": overview, "inesReady": ines.enabled(),
        **_flashes(request), "currentUser": _current_user(request)})


@admin_only
def from_ines(request, contact_id):
    """Lien « Gérer dans DIGITA » d'un contact INES : ouvre sa fiche, ou explique comment la créer."""
    fiche = Client.by_ines_contact(contact_id)
    if fiche:
        return redirect(f"/admin/clients/{fiche['id']}")
    _flash(request, "error", "Ce contact INES n'a pas encore de fiche DIGITA : ajoutez-lui dans INES une étiquette "
                             "contenant « DIGITA », puis cliquez sur « Synchroniser avec INES ».")
    return redirect("/admin/clients")


@admin_only
def fiche_new(request):
    return fiches.new_form(request, _ctx())


@admin_only
def fiche_create(request):
    return fiches.create(request, _ctx())


@admin_only
def fiche_show(request, client_id):
    return fiches.show(request, _ctx(), client_id)


@admin_only
def fiche_save(request, client_id):
    return fiches.save(request, _ctx(), client_id)


@admin_only
def fiche_message(request, client_id):
    return fiches.message(request, _ctx(), client_id)


@admin_only
def fiche_upload(request, client_id):
    return fiches.upload(request, _ctx(), client_id)


@admin_only
def fiche_document(request, client_id, doc_id):
    return fiches.document(request, _ctx(), client_id, doc_id)


@admin_only
def fiche_document_delete(request, client_id, doc_id):
    return fiches.document_delete(request, _ctx(), client_id, doc_id)


@admin_only
def fiche_link(request, client_id):
    return fiches.portal_link(request, _ctx(), client_id)


@admin_only
def fiche_devis(request, client_id):
    return fiches.devis(request, _ctx(), client_id)


@admin_only
def fiche_devis_edit(request, client_id, doc_id):
    return devis_editor.edit(request, _ctx(), client_id, doc_id)


@admin_only
def fiche_devis_save(request, client_id, doc_id):
    return devis_editor.save(request, _ctx(), client_id, doc_id)


@admin_only
def fiche_devis_preview(request, client_id, doc_id):
    return devis_editor.preview_pdf(request, _ctx(), client_id, doc_id)


@admin_only
def fiche_billing_update(request, client_id, doc_id):
    return fiches.billing_update(request, _ctx(), client_id, doc_id)


@admin_only
def fiche_billing_preview(request, client_id, doc_id):
    return fiches.billing_preview(request, _ctx(), client_id, doc_id)


@admin_only
def fiche_billing_pdf(request, client_id, doc_id):
    return fiches.billing_pdf(request, _ctx(), client_id, doc_id)


@admin_only
def signatures_view(request):
    return fiches.signatures(request, _ctx())


@admin_only
def identity_logo(request, identity_id):
    return fiches.identity_logo(request, _ctx(), identity_id[:36])


@admin_only
def signature_create(request):
    return fiches.signature_save(request, _ctx())


@admin_only
def signature_update(request, signature_id):
    return fiches.signature_save(request, _ctx(), signature_id[:36])


@admin_only
def sync_ines(request):
    """Bouton « Synchroniser avec INES » : envoie les fiches non liées et reprend les contacts « DIGITA »."""
    from ..services import billing, contacts_sync
    try:
        r = contacts_sync.sync_all()
        _flash(request, "success", f"Synchronisation faite : {r['pushed']} fiche(s) envoyée(s) à INES, "
                                   f"{r['pulled']} client(s) repris d'INES (étiquette « DIGITA »).")
    except billing.BillingError as e:
        _flash(request, "error", str(e))
    from .common import redirect
    return redirect("/admin/clients")
