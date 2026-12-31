"""Logos du site, modifiables dans l'admin (/admin/logos), sur le modèle de POLYServices.

Deux logos, chacun en deux versions : « clair » (logo fond blanc, thème clair) et « sombre » (logo fond
noir, thème sombre). Quand l'admin envoie un fichier, on le réenregistre (Pillow) dans toutes les tailles
utiles, sous un nom neuf dans /uploads/brand : les navigateurs chargent donc le nouveau logo dès la page
suivante, sans vider leur cache ni redéployer. Les adresses des fichiers envoyés sont gardées dans
/uploads/brand/.logos.json (volume conservé entre deux déploiements, jamais servi car il commence par un
point) ; sans réglage, le site garde les fichiers d'origine de /assets/images/brand.

Fichiers dérivés : favicons (onglet), icônes du manifest, icône Apple et icône « maskable » viennent de
l'icône ronde (version sombre pour celles qui n'existent qu'en un exemplaire, comme le thème par défaut) ;
le logo des e-mails et du certificat vient du lettrage clair (fond blanc).
"""
import io
import json
import logging
import os
import secrets
import threading

from PIL import Image, ImageOps, UnidentifiedImageError

from . import config

log = logging.getLogger("digita.brand")

MAX_BYTES = 15 * 1024 * 1024
THEMES = ("light", "dark")
THEME_LABELS = {"light": "Thème clair (logo fond blanc)", "dark": "Thème sombre (logo fond noir)"}
THEME_SHORT = {"light": "clair", "dark": "sombre"}
BG_DARK = (2, 6, 23)  # #020617, couleur du thème sombre et du manifest
STATIC = "/assets/images/brand/"

LOGOS = {
    "lettrage": {
        "label": "Lettrage DIGITA",
        "help": "Le nom DIGITA en long : barre du haut, menus, pied de page. La version claire sert aussi "
                "d'en-tête aux e-mails et au certificat de formation.",
        "defaults": {
            "light": {"x1": f"{STATIC}lettrage-light.webp", "x2": f"{STATIC}lettrage-light@2x.webp",
                      "png": f"{STATIC}lettrage-light.png", "w": 188, "h": 44,
                      "email": "/assets/images/email/logo-email.png"},
            "dark": {"x1": f"{STATIC}lettrage-dark.webp", "x2": f"{STATIC}lettrage-dark@2x.webp",
                     "png": f"{STATIC}lettrage-dark.png", "w": 193, "h": 44},
        },
    },
    "logo": {
        "label": "Icône ronde",
        "help": "Logo rond : centre de l'accueil, menu agence, icône de l'onglet. La version sombre sert aussi "
                "d'icône d'application (téléphones, raccourci sur l'écran d'accueil). La version claire sert "
                "de logo pour Google (données structurées).",
        "defaults": {
            t: {"s192": f"{STATIC}logo-{t}-192.webp", "png512": f"{STATIC}logo-{t}-512.png",
                "fav32": f"{STATIC}favicon-{t}-32.png", "fav192": f"{STATIC}favicon-{t}-192.png"}
            for t in THEMES
        },
    },
}
LOGOS["logo"]["defaults"]["dark"].update({
    "ico": f"{STATIC}favicon.ico", "icon192": f"{STATIC}icon-192.png", "icon512": f"{STATIC}icon-512.png",
    "apple": f"{STATIC}apple-touch-icon-180.png", "maskable": f"{STATIC}icon-maskable-512.png",
})

_lock = threading.Lock()
_cache = {"key": None, "data": {}}


class BrandError(ValueError):
    pass


# ---------------------------------------------------------------- lecture des réglages
def _folder():
    return config.PUBLIC_DIR / "uploads" / "brand"


def _settings_file():
    return _folder() / ".logos.json"


def settings():
    """Réglages enregistrés, relus dès que le fichier change (les deux processus du serveur restent à jour)."""
    path = _settings_file()
    try:
        st = path.stat()
    except OSError:
        return {}
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _cache["key"] != key:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("Réglages des logos illisibles (%s) : logos d'origine", path)
            data = {}
        _cache.update(key=key, data=data if isinstance(data, dict) else {})
    return _cache["data"]


def _write_settings(data):
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".logos.{secrets.token_hex(4)}.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, _settings_file())


def _key(logo, theme):
    return f"{logo}_{theme}"


def files(logo, theme):
    """Adresse de chaque fichier de ce logo : celles envoyées dans l'admin, sinon celles d'origine."""
    base = dict(LOGOS[logo]["defaults"][theme])
    custom = settings().get(_key(logo, theme))
    if isinstance(custom, dict):
        base.update(custom)
    return base


def url(logo, theme="light", variant=None):
    variant = variant or ("x2" if logo == "lettrage" else "s192")
    return files(logo, theme).get(variant) or LOGOS[logo]["defaults"][theme].get(variant, "")


def is_custom(logo, theme):
    return isinstance(settings().get(_key(logo, theme)), dict)


def lettrage_width(theme, height):
    """Largeur d'affichage du lettrage pour une hauteur donnée (garde les proportions du fichier envoyé)."""
    f = files("lettrage", theme)
    return max(1, round(height * int(f.get("w") or 188) / int(f.get("h") or 44)))


def theme_icons():
    """Favicons par thème, pour le script qui change l'icône de l'onglet avec le thème."""
    return {t: {"fav32": url("logo", t, "fav32"), "fav192": url("logo", t, "fav192")} for t in THEMES}


# ---------------------------------------------------------------- envoi d'un nouveau logo
def _open(content):
    if not content or len(content) > MAX_BYTES:
        raise BrandError("Fichier vide ou trop lourd (15 Mo au plus).")
    try:
        img = Image.open(io.BytesIO(content))
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise BrandError("Ce fichier n'est pas une image lisible (PNG, WebP ou JPEG).") from e
    img = ImageOps.exif_transpose(img).convert("RGBA")
    box = img.getbbox()  # on retire les marges transparentes autour du dessin
    if not box:
        raise BrandError("L'image est entièrement transparente.")
    return img.crop(box)


def _square(img):
    side = max(img.size)
    out = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    out.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
    return out


def _height(img, height):
    return img.resize((max(1, round(img.width * height / img.height)), height), Image.LANCZOS)


def _width(img, width):
    if img.width <= width:
        return img
    return img.resize((width, max(1, round(img.height * width / img.width))), Image.LANCZOS)


def _on_bg(img, size, inner, bg):
    out = Image.new("RGB", (size, size), bg)
    pic = img.resize((inner, inner), Image.LANCZOS)
    off = (size - inner) // 2
    out.paste(pic, (off, off), pic)
    return out


def save(logo, theme, content):
    """Réenregistre le logo envoyé dans toutes ses tailles ; renvoie le dictionnaire des adresses."""
    if logo not in LOGOS or theme not in THEMES:
        raise BrandError("Logo inconnu.")
    img = _open(content)
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    stamp = secrets.token_hex(5)  # nom neuf à chaque envoi : aucun cache ne peut garder l'ancien logo
    out = {}

    def put(variant, image, ext, **opts):
        name = f"{logo}-{theme}-{variant}-{stamp}.{ext}"
        image.save(folder / name, **opts)
        out[variant] = "/uploads/brand/" + name

    webp = {"format": "WEBP", "quality": 90}
    png = {"format": "PNG", "optimize": True}
    if logo == "lettrage":
        put("x1", _height(img, 44), "webp", **webp)
        put("x2", _height(img, 88), "webp", **webp)
        big = _height(img, 160) if img.height >= 160 else img
        put("png", big, "png", **png)
        out["w"], out["h"] = big.width, big.height
        if theme == "light":
            put("email", _width(img, 400), "png", **png)
    else:
        sq = _square(img)
        put("s192", sq.resize((192, 192), Image.LANCZOS), "webp", **webp)
        put("png512", sq.resize((512, 512), Image.LANCZOS), "png", **png)
        put("fav32", sq.resize((32, 32), Image.LANCZOS), "png", **png)
        put("fav192", sq.resize((192, 192), Image.LANCZOS), "png", **png)
        if theme == "dark":
            put("ico", sq.resize((48, 48), Image.LANCZOS), "ico", format="ICO", sizes=[(16, 16), (32, 32), (48, 48)])
            put("icon192", sq.resize((192, 192), Image.LANCZOS), "png", **png)
            put("icon512", sq.resize((512, 512), Image.LANCZOS), "png", **png)
            put("apple", _on_bg(sq, 180, 156, BG_DARK), "png", **png)
            put("maskable", _on_bg(sq, 512, 400, BG_DARK), "png", **png)
    with _lock:
        data = dict(settings())
        data[_key(logo, theme)] = out
        _write_settings(data)
    return out


def reset(logo, theme):
    """Revient au logo d'origine (les fichiers envoyés restent dans /uploads/brand)."""
    if logo not in LOGOS or theme not in THEMES:
        raise BrandError("Logo inconnu.")
    with _lock:
        data = dict(settings())
        if data.pop(_key(logo, theme), None) is not None:
            _write_settings(data)


def manifest():
    return {
        "name": "DIGITA",
        "short_name": "DIGITA",
        "description": "DIGITA, agence IA et automatisation à La Réunion : sites, marketing, automatisation et formations.",
        "start_url": "/", "scope": "/", "display": "standalone",
        "background_color": "#020617", "theme_color": "#020617",
        "icons": [
            {"src": url("logo", "dark", "icon192"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": url("logo", "dark", "icon512"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": url("logo", "dark", "maskable"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "categories": ["business", "education", "productivity"],
        "lang": "fr-FR", "dir": "ltr", "prefer_related_applications": False,
    }
