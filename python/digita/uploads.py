"""Documents des fiches clients (22/12/2026, repris de POLYServices) : photos et PDF envoyés par l'admin ou le client.

Chaque image est ouverte avec Pillow puis réenregistrée : on écarte ainsi les faux fichiers image, on
réduit la taille (2000 px au plus) et on supprime les métadonnées EXIF, dont la position GPS du domicile
du client que contiennent souvent les photos de téléphone.

Dossier privé (PRIVATE_DIR, volume Docker digita-storage), jamais servi en direct : seulement au client de la
fiche (son espace) et à l'administrateur.
"""
import io
import os
import secrets
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from . import config

MAX_BYTES = 12 * 1024 * 1024        # par fichier envoyé
MAX_SIDE = 2000
PDF_MAX_BYTES = 8 * 1024 * 1024
PRIVATE_DIR = Path(os.getenv("DIGITA_PRIVATE_DIR", config.ROOT / "storage"))
Image.MAX_IMAGE_PIXELS = 60_000_000  # protège contre les « bombes de décompression »


class UploadError(ValueError):
    pass


def _safe_dir(base, *parts):
    target = base.joinpath(*parts).resolve()
    if base.resolve() not in target.parents and target != base.resolve():
        raise UploadError("chemin refusé")
    target.mkdir(parents=True, exist_ok=True)
    return target


def save_image(content, base, *folder):
    """Réenregistre l'image (JPEG, ou WebP si transparente) ; renvoie le nom du fichier créé."""
    if not content or len(content) > MAX_BYTES:
        raise UploadError("Image vide ou trop lourde (12 Mo au plus).")
    try:
        img = Image.open(io.BytesIO(content))
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise UploadError("Ce fichier n'est pas une image lisible.") from e
    img = ImageOps.exif_transpose(img)  # garde le bon sens d'affichage, puis l'EXIF disparaît
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    transparent = img.mode in ("RGBA", "LA", "P") and "transparency" in img.info or img.mode in ("RGBA", "LA")
    target = _safe_dir(base, *folder)
    name = secrets.token_hex(10)
    if transparent:
        name += ".webp"
        img.save(target / name, "WEBP", quality=85)
    else:
        name += ".jpg"
        img.convert("RGB").save(target / name, "JPEG", quality=84, optimize=True, progressive=True)
    return name


def save_pdf(content, base, *folder):
    if not content or len(content) > PDF_MAX_BYTES or not content.startswith(b"%PDF-"):
        raise UploadError("PDF invalide ou trop lourd (8 Mo au plus).")
    target = _safe_dir(base, *folder)
    name = secrets.token_hex(10) + ".pdf"
    (target / name).write_bytes(content)
    return name


def private_path(*parts):
    """Fichier privé existant, ou None (aucune sortie du dossier privé possible)."""
    try:
        path = PRIVATE_DIR.joinpath(*parts).resolve()
    except (OSError, ValueError):
        return None
    if PRIVATE_DIR.resolve() not in path.parents or not path.is_file():
        return None
    return path

