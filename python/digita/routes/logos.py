"""Logos du site dans l'admin (/admin/logos) ; manifest et favicon qui suivent les logos choisis."""
from starlette.responses import JSONResponse, RedirectResponse

from .. import brand, csrf
from .admin import _current_user, _flash, _view, admin_only
from .common import redirect


def _cards():
    return [{"key": key, **meta,
             "themes": [{"theme": t, "label": brand.THEME_LABELS[t], "url": brand.url(key, t),
                         "custom": brand.is_custom(key, t)} for t in brand.THEMES]}
            for key, meta in brand.LOGOS.items()]


@admin_only
def logos_view(request):
    return _view(request, "admin/logos", {"pageTitle": "Logos", "logos": _cards(),
                                          "currentUser": _current_user(request),
                                          "success": request.session.pop("success_message", None),
                                          "error": request.session.pop("error_message", None)})


def _checked(request, logo, theme):
    """Logo connu et formulaire envoyé depuis l'admin (jeton CSRF de la session)."""
    if logo not in brand.LOGOS or theme not in brand.THEMES:
        return False
    if not csrf.validate(request.session, request.state.post.get(csrf.TOKEN_NAME)):
        _flash(request, "error", "Formulaire expiré : rechargez la page et recommencez.")
        return False
    return True


@admin_only
def logo_upload(request, logo, theme):
    if not _checked(request, logo, theme):
        return redirect("/admin/logos")
    sent = [f for f in request.state.files.get("file") or [] if f[2]]
    if not sent:
        _flash(request, "error", "Choisissez un fichier image.")
        return redirect(f"/admin/logos#{logo}")
    try:
        brand.save(logo, theme, sent[0][2])
    except brand.BrandError as e:
        _flash(request, "error", str(e))
        return redirect(f"/admin/logos#{logo}")
    _flash(request, "success", f"{brand.LOGOS[logo]['label']} ({brand.THEME_SHORT[theme]}) mis à jour : "
                               "le site l'affiche déjà, rechargez simplement la page.")
    return redirect(f"/admin/logos#{logo}")


@admin_only
def logo_reset(request, logo, theme):
    if _checked(request, logo, theme):
        brand.reset(logo, theme)
        _flash(request, "success", f"{brand.LOGOS[logo]['label']} ({brand.THEME_SHORT[theme]}) : "
                                   "logo d'origine rétabli.")
    return redirect(f"/admin/logos#{logo}")


def manifest(request):
    return JSONResponse(brand.manifest(), media_type="application/manifest+json",
                        headers={"Cache-Control": "public, max-age=300"})


def favicon(request):
    # 302 (et non 301) : l'adresse change à chaque nouveau logo, le navigateur ne doit pas la retenir.
    return RedirectResponse(brand.url("logo", "dark", "ico"), status_code=302,
                            headers={"Cache-Control": "public, max-age=300"})
