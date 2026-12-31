"""Turn a folder of iPhone photos of a book into a searchable PDF and Markdown."""

from __future__ import annotations

import argparse
import math
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import cv2
import yaml

from scan_book.orientation import rotation_consensus, text_line_angles, turn_upright

ROOT = Path(__file__).resolve().parents[2]
BOOKS_DIR = ROOT / "livres"
STATE_DIR = ROOT / ".aglaia"

HEIC_SUFFIXES = {".heic", ".heif"}
PHOTO_SUFFIXES = HEIC_SUFFIXES | {".jpg", ".jpeg", ".png"}
# Written by the iPhone next to a photo (edits, Live Photo video): never pages.
SIDECAR_SUFFIXES = {".aae", ".mov"}

# Page (width, height) in mm.
PAGE_FORMATS = {"a4": (210, 297), "a5": (148, 210), "poche": (110, 178)}
FALLBACK_FORMAT = "a4"
# A hand-held photo keeps a margin around the book: share of the long side it really covers.
FRAME_FILL = 0.85
# Below this, the readings disagree too much (dark table, few text pages) to be trusted.
MIN_DPI_CONFIDENCE = 0.3

DEFAULT_PROFILE = "book_curved_x2"
JPEG_QUALITY = 95


def dpi_value(raw: str) -> float:
    value = float(raw)
    if not (math.isfinite(value) and value >= 1):
        raise argparse.ArgumentTypeError(f"nombre d'au moins 1 attendu, reçu {raw!r}")
    return value


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scan-book",
        description="Transforme un dossier de photos de livre en PDF cherchable et en Markdown.",
    )
    parser.add_argument("photos", type=Path, help="dossier des photos (HEIC, JPG ou PNG)")
    parser.add_argument("--name", help="nom du livre (défaut : nom du dossier)")
    parser.add_argument(
        "--profile",
        default=DEFAULT_PROFILE,
        choices=available_profiles(),
        help="profil Aglaïa ; x2 = deux pages par photo, x1 = une seule (défaut : %(default)s)",
    )
    scale = parser.add_mutually_exclusive_group()
    scale.add_argument(
        "--format", choices=PAGE_FORMATS, help="format d'une page, pour calculer le DPI"
    )
    scale.add_argument("--dpi", type=dpi_value, help="DPI réel des photos, s'il est connu")
    parser.add_argument(
        "--color", action="store_true", help="garde la couleur au lieu du noir et blanc"
    )
    parser.add_argument(
        "--lang", default="fr-FR", help="langue(s) du texte, ex. fr-FR+en-US (défaut : %(default)s)"
    )
    parser.add_argument(
        "--force", action="store_true", help="refait le livre de zéro s'il existe déjà"
    )
    return parser.parse_args(argv)


def bundled_profile(name: str) -> Path:
    from aglaia.app_data import bundled_pipelines_dir

    return bundled_pipelines_dir() / f"{name}.yaml"


def available_profiles() -> list[str]:
    return sorted(path.stem for path in bundled_profile("*").parent.glob("*.yaml"))


def find_photos(folder: Path) -> list[Path]:
    if not folder.is_dir():
        raise SystemExit(f"Dossier introuvable : {folder}")
    files = [
        path
        for path in folder.resolve().iterdir()
        if path.is_file() and not path.name.startswith(".")
    ]
    photos = [path for path in files if path.suffix.lower() in PHOTO_SUFFIXES]
    ignored = sorted(
        path.name for path in files if path.suffix.lower() not in PHOTO_SUFFIXES | SIDECAR_SUFFIXES
    )
    if ignored:
        print(f"Fichiers ignorés (ni HEIC, ni JPG, ni PNG) : {', '.join(ignored)}")
    if not photos:
        raise SystemExit(f"Aucune photo HEIC, JPG ou PNG dans {folder}")
    # IMG_1.HEIC next to IMG_1.JPG is the same page twice, and both would become IMG_1.jpg.
    stems = Counter(path.stem.lower() for path in photos)
    twins = sorted(path.name for path in photos if stems[path.stem.lower()] > 1)
    if twins:
        raise SystemExit(f"Photos en double (même nom) : {', '.join(twins)}")
    # Same order as Aglaïa, which sorts its inputs by file name.
    return sorted(photos, key=lambda path: path.name.lower())


def configure_aglaia() -> None:
    """Keep Aglaïa's state inside the repo and do its first-run setup without prompts."""
    os.environ["AGLAIA_APP_DATA_DIR"] = str(STATE_DIR / "data")
    os.environ["AGLAIA_LOG_DIR"] = str(STATE_DIR / "logs")
    os.environ["AGLAIA_CACHE_DIR"] = str(STATE_DIR / "cache")

    from aglaia.app_data import db, seed_pipelines
    from aglaia.app_data.models import download_model, spec_for
    from aglaia.workers.setup_cli import has_user_config

    if has_user_config():
        return
    print("Premier lancement : téléchargement du modèle de détection des pages…")
    try:
        download_model(spec_for("dbnet"))
    except OSError as error:
        raise SystemExit(
            f"Téléchargement impossible ({error}). Vérifie la connexion internet et relance."
        ) from error
    seed_pipelines()
    with db.session() as conn:
        db.bootstrap(conn)
        # Written last: this is the flag that makes `aglaia run` accept to start.
        db.set(conn, db.KEY_WELCOME_SEEN, True)
        conn.commit()


def convert_heic(photos: list[Path], out_dir: Path) -> list[Path]:
    """Return the photos with every HEIC replaced by a JPEG copy written in out_dir."""
    heics = [photo for photo in photos if photo.suffix.lower() in HEIC_SUFFIXES]
    if not heics:
        return photos
    print(f"Conversion de {len(heics)} photo(s) HEIC…")
    result = subprocess.run(
        ["sips", "-s", "format", "jpeg", "-s", "formatOptions", str(JPEG_QUALITY)]
        + [str(photo) for photo in heics]
        + ["--out", str(out_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    # The files are checked rather than the exit code, so the message can name the bad photos.
    converted = {photo: out_dir / f"{photo.stem}.jpg" for photo in heics}
    missing = [photo.name for photo, jpeg in converted.items() if not jpeg.is_file()]
    if missing:
        raise SystemExit(f"Conversion impossible : {', '.join(missing)}\n{result.stderr.strip()}")
    return [converted.get(photo, photo) for photo in photos]


def straighten_photos(images: list[Path], out_dir: Path) -> list[Path]:
    """Replace every sideways or upside-down photo by an upright copy written in out_dir.

    An iPhone held flat above a book often records the wrong orientation, and Aglaïa only
    corrects tilts up to 30 degrees.
    """
    print("Vérification du sens des photos…")
    upright, turned, unsure = [], [], []
    for path in images:
        image = cv2.imread(str(path))
        if image is None:
            # Aglaïa would skip it silently and the book would miss pages.
            raise SystemExit(f"Photo illisible : {path.name}")
        rotation = rotation_consensus(text_line_angles(image))
        if rotation:
            path = out_dir / f"{path.stem}.jpg"
            cv2.imwrite(
                str(path), turn_upright(image, rotation), [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY]
            )
            turned.append(path.stem)
        elif rotation is None:
            unsure.append(path.stem)
        upright.append(path)
    if turned:
        print(f"  remises à l'endroit : {', '.join(turned)}")
    if unsure:
        print(f"  sens incertain (peu de texte), laissées telles quelles : {', '.join(unsure)}")
    return upright


def pages_per_photo(profile: str) -> int:
    return 1 if profile.endswith("_x1") else 2


def dpi_from_format(image: Path, page_format: str, profile: str) -> float:
    page_width_mm, page_height_mm = PAGE_FORMATS[page_format]
    height, width = cv2.imread(str(image)).shape[:2]
    # The side where the book is tightest in the frame is the one it fills.
    pixels_per_mm = min(
        width / (pages_per_photo(profile) * page_width_mm),
        height / page_height_mm,
    )
    return pixels_per_mm * 25.4 * FRAME_FILL


def choose_dpi(images: list[Path], args: argparse.Namespace) -> float:
    if args.dpi:
        dpi, source = args.dpi, "option --dpi"
    elif args.format:
        dpi = dpi_from_format(images[0], args.format, args.profile)
        source = f"format {args.format}"
    else:
        # `aglaia run --input-dpi auto` would trust the 72 dpi tag that iPhone photos carry.
        from aglaia.workers.pdf_dpi import estimate_pages

        estimate = estimate_pages(
            len(images), lambda i: cv2.imread(str(images[i]), cv2.IMREAD_GRAYSCALE)
        )
        if estimate and estimate.confidence >= MIN_DPI_CONFIDENCE:
            dpi = estimate.dpi
            source = f"estimé d'après le texte, confiance {estimate.confidence:.2f}"
        else:
            dpi = dpi_from_format(images[0], FALLBACK_FORMAT, args.profile)
            source = (
                f"estimation peu fiable, format {FALLBACK_FORMAT} supposé ; "
                "précise --format ou --dpi si le résultat est mauvais"
            )
    print(f"DPI : {dpi:.0f} ({source})")
    return dpi


def write_color_profile(profile: str, out_dir: Path) -> Path:
    """Write a variant of a bundled profile that skips the black and white conversion."""
    definition = yaml.safe_load(bundled_profile(profile).read_text(encoding="utf-8"))
    for step in definition["pipeline"]:
        if step["processor"] == "Binarizer":
            step["options"] = {"method": "none"}
    definition["name"] = f"{profile}_color"
    path = out_dir / f"{definition['name']}.yaml"
    path.write_text(yaml.safe_dump(definition, sort_keys=False), encoding="utf-8")
    return path


def run_aglaia(images: list[Path], profile: Path, dpi: float, book: Path, lang: str) -> int:
    command = [sys.executable, "-m", "aglaia", "run", *map(str, images)]
    command += ["--pipeline", str(profile), "--input-dpi", f"force:{dpi:.0f}"]
    command += ["--ocr", "auto", "--ocr-lang", lang, "--export", "pdf+md"]
    command += ["--project-name", book.name, "--parent-dir", str(book.parent)]
    return subprocess.run(command, check=False).returncode


def photos_missing_pages(project: Path, profile: str) -> list[str]:
    """Photos that gave fewer pages than expected, in book order.

    Aglaïa finds pages by their text: it drops a blank page or a full-page illustration
    without reporting an error.
    """
    connection = sqlite3.connect(project)
    try:
        rows = connection.execute(
            "SELECT s.source_ref, COUNT(b.id) FROM scans s"
            " LEFT JOIN branches b ON b.scan_id = s.id GROUP BY s.id ORDER BY s.idx"
        ).fetchall()
    finally:
        connection.close()
    return [Path(source).stem for source, pages in rows if pages < pages_per_photo(profile)]


def main(argv: list[str] | None = None) -> int:
    # Aglaïa writes to the same output: without this, our lines come out after its own in a pipe.
    sys.stdout.reconfigure(line_buffering=True)
    args = parse_args(argv)
    photos = find_photos(args.photos)

    from aglaia.storage import safe_project_name

    name = safe_project_name(args.name or args.photos.resolve().name)
    book_dir = BOOKS_DIR / name
    # Path.with_suffix would cut a name such as "vol. 2".
    project, pdf, markdown = (book_dir / f"{name}{ext}" for ext in (".agl", ".pdf", ".md"))
    if not args.force and any(path.exists() for path in (project, pdf, markdown)):
        raise SystemExit(f"Ce livre existe déjà : {book_dir}\nAjoute --force pour le refaire.")

    configure_aglaia()
    with tempfile.TemporaryDirectory(prefix="scan-book-") as tmp:
        work_dir = Path(tmp)
        images = straighten_photos(convert_heic(photos, work_dir), work_dir)
        dpi = choose_dpi(images, args)
        profile = (
            write_color_profile(args.profile, work_dir)
            if args.color
            else bundled_profile(args.profile)
        )
        # Built apart, then moved: a failed run leaves an existing book untouched, and Aglaïa
        # never appends to an old project, which would duplicate every page.
        build_dir = work_dir / "livre"
        code = run_aglaia(images, profile, dpi, build_dir / name, args.lang)
        built = [build_dir / path.name for path in (project, pdf, markdown)]
        if not all(path.exists() for path in built):
            raise SystemExit(
                f"\nAglaïa n'a pas produit le livre (code {code}), voir les messages ci-dessus."
            )
        incomplete = photos_missing_pages(built[0], args.profile)
        book_dir.mkdir(parents=True, exist_ok=True)
        # Left by a crash of the old project: SQLite would replay them into the new one.
        for suffix in ("-wal", "-shm"):
            (book_dir / f"{project.name}{suffix}").unlink(missing_ok=True)
        for path in built:
            shutil.move(path, book_dir / path.name)

    print(f"\nLivre prêt :\n  {pdf}\n  {markdown}")
    if incomplete:
        print(
            f"\nAttention, pages absentes du livre pour : {', '.join(incomplete)}\n"
            "Normal pour une couverture ou une page blanche, mais une illustration pleine page "
            "est perdue aussi."
        )
    if code:
        print(
            f"\nAglaïa a signalé une erreur (code {code}) : le livre peut être incomplet, voir les "
            "messages ci-dessus. Pour recommencer, ajoute --force.",
            file=sys.stderr,
        )
    return code


if __name__ == "__main__":
    sys.exit(main())
