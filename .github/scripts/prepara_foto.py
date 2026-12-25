"""Prepara le foto caricate dal CMS.

- /materiali: le foto HEIC (e le PNG/WebP usate nella Gallery) diventano JPEG;
  tutte le foto perdono i metadati (posizione GPS compresa) e non superano i 2400 px.
- gallery.json e didattica.json: i percorsi seguono i nuovi nomi dei file.
- /foto: versioni piccole color seppia delle foto con "pagine": true.

Uso: python prepara_foto.py [cartella del sito]
"""
import io
import json
import sys
from pathlib import Path

from PIL import Image, ImageCms, ImageOps
import pillow_heif

pillow_heif.register_heif_opener()

SITE = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
MEDIA = SITE / "materiali"
SEPIA_DIR = SITE / "foto"
DATA_FILES = [SITE / "gallery.json", SITE / "didattica.json"]
MAX_SIDE = 2400
SEPIA_SIDE = 960
JPEG = {".jpg", ".jpeg"}
HEIC = {".heic", ".heif"}
OTHER = {".png", ".webp"}
SRGB = ImageCms.createProfile("sRGB")


def curve(dark, middle, light):
    return [
        round(dark + (middle - dark) * i / 128) if i < 128
        else round(middle + (light - middle) * (i - 128) / 127)
        for i in range(256)
    ]


SEPIA = curve(34, 146, 250) + curve(24, 116, 241) + curve(16, 84, 222)


def gallery():
    return json.loads(DATA_FILES[0].read_text(encoding="utf-8")).get("foto") or []


def media_path(public_path):
    """File in /materiali indicato da un percorso pubblico, altrimenti None."""
    prefix = "/materiali/"
    if not public_path or not public_path.startswith(prefix):
        return None
    name = public_path[len(prefix):]
    return None if "/" in name else MEDIA / name


def replace_paths(renamed):
    for path in DATA_FILES:
        old = text = path.read_text(encoding="utf-8")
        for before, after in renamed.items():
            text = text.replace(
                json.dumps(f"/materiali/{before}", ensure_ascii=False),
                json.dumps(f"/materiali/{after}", ensure_ascii=False),
            )
        if text != old:
            json.loads(text)
            path.write_text(text, encoding="utf-8")


def is_clean(path):
    with Image.open(path) as im:
        has_metadata = len(im.getexif()) or im.info.get("xmp") or im.info.get("exif")
        return im.format == "JPEG" and not has_metadata and max(im.size) <= MAX_SIDE


def save_jpeg(source, target):
    with Image.open(source) as im:
        profile = im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im)
        elif im.mode not in ("RGB", "RGBA"):
            profile = None
        im = im.convert("RGB")
    im.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    im.info.clear()
    options = {"icc_profile": profile} if profile else {}
    temporary = target.with_name(target.name + ".tmp")
    im.save(temporary, "JPEG", quality=88, progressive=True, **options)
    temporary.replace(target)


def save_sepia(source, target):
    with Image.open(source) as im:
        profile = im.info.get("icc_profile")
        im = im.convert("RGB")
    im.thumbnail((SEPIA_SIDE, SEPIA_SIDE), Image.Resampling.LANCZOS)
    if profile:
        im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(profile)), SRGB)
    grey = im.convert("L")
    im = Image.merge("RGB", (grey, grey, grey)).point(SEPIA)
    im.info.clear()
    im.save(target, "JPEG", quality=85, progressive=True)


def main():
    errors, renamed, changed = [], {}, set()
    in_gallery = {p for p in (media_path(f.get("immagine")) for f in gallery()) if p}

    for path in sorted(MEDIA.iterdir()):
        kind = path.suffix.lower()
        convert = kind in HEIC or (kind in OTHER and path in in_gallery)
        if not path.is_file() or not (convert or kind in JPEG):
            continue
        try:
            if not convert:
                if not is_clean(path):
                    save_jpeg(path, path)
                    changed.add(path.name)
                    print(f"ripulita: {path.name}")
                continue
            target, number = path.with_suffix(".jpg"), 2
            while target.exists():
                target = path.with_name(f"{path.stem}-{number}.jpg")
                number += 1
            save_jpeg(path, target)
            path.unlink()
            renamed[path.name] = target.name
            changed.add(target.name)
            print(f"convertita: {path.name} -> {target.name}")
        except Exception as error:  # una foto illeggibile non deve bloccare le altre
            errors.append(f"{path.name}: {error}")

    # Se il CMS era rimasto aperto può risalvare il vecchio nome di una foto già convertita
    for path in in_gallery:
        converted = path.with_suffix(".jpg")
        if path.name not in renamed and not path.exists() and converted.exists():
            renamed[path.name] = converted.name
    if renamed:
        replace_paths(renamed)

    SEPIA_DIR.mkdir(exist_ok=True)
    wanted = set()
    for photo in gallery():
        source = media_path(photo.get("immagine"))
        if photo.get("pagine") is not True or not source or not source.exists():
            continue
        wanted.add(source.name)
        target = SEPIA_DIR / source.name
        if source.name in changed or not target.exists():
            try:
                save_sepia(source, target)
                print(f"seppia: {source.name}")
            except Exception as error:
                errors.append(f"seppia {source.name}: {error}")
    for path in SEPIA_DIR.iterdir():
        if path.name not in wanted:
            path.unlink()
            print(f"seppia non più usata: {path.name}")

    for error in errors:
        print(f"::error::{error}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
