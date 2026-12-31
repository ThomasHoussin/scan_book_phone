"""Turn a folder of iPhone photos of a book into a clean PDF."""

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
from typing import TYPE_CHECKING

import cv2
import yaml
from PIL import Image

from scan_book.orientation import rotation_consensus, text_line_angles, turn_upright
from scan_book.page_crop import crop_to_page, has_dark_area, page_corners

if TYPE_CHECKING:
    from aglaia.workers.pdf_dpi import DpiEstimate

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

# What the long side of a photo of a book can cover, in mm. Outside, the DPI reading is wrong:
# a dark cover or an illustration has no letters to measure.
PLAUSIBLE_LONG_SIDE = (100, 700)

SPREAD_PROFILE = "book_curved_x2"
# Not book_curved_x1: on a real book, its dewarping cut the first letters of the lines near the
# binding on about 20 pages out of 161. Slightly curved lines are better than lost text.
SINGLE_PAGE_PROFILE = "book_flat_x1"
# A page cropped to its edges is upright already. Aglaïa's default of 30 degrees lets it follow the
# diagonals of an illustration.
MAX_TILT = 5
# Steps a cropped page does without when it stays in colour. SkewFinder misreads colour images: it
# tilted an upright page by 3 degrees.
BLACK_AND_WHITE_STEPS = ("Binarizer", "SkewFinder")
JPEG_QUALITY = 95


def dpi_value(raw: str) -> float:
    value = float(raw)
    if not (math.isfinite(value) and value >= 1):
        raise argparse.ArgumentTypeError(f"nombre d'au moins 1 attendu, reçu {raw!r}")
    return value


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scan-book",
        description="Transforme un dossier de photos de livre en PDF propre.",
    )
    parser.add_argument("photos", type=Path, help="dossier des photos (HEIC, JPG ou PNG)")
    parser.add_argument("--name", help="nom du livre (défaut : nom du dossier)")
    parser.add_argument(
        "--profile",
        choices=available_profiles(),
        help="profil Aglaïa ; x2 = deux pages par photo, x1 = une seule "
        f"(défaut : {SPREAD_PROFILE} si les photos sont en largeur, "
        f"{SINGLE_PAGE_PROFILE} si elles sont en hauteur)",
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
        subfolders = {
            path.parent
            for path in folder.glob("[!.]*/[!.]*")
            if path.suffix.lower() in PHOTO_SUFFIXES
        }
        hint = "".join(f"\nIl y en a dans : {path}" for path in sorted(subfolders))
        raise SystemExit(f"Aucune photo HEIC, JPG ou PNG dans {folder}{hint}")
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
    corrects small tilts.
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


def photo_size(path: Path) -> tuple[int, int]:
    """Width and height as displayed, without decoding the photo."""
    with Image.open(path) as image:
        width, height = image.size
        sideways = image.getexif().get(0x0112, 1) >= 5  # EXIF orientation: a quarter turn
    return (height, width) if sideways else (width, height)


def choose_profile(images: list[Path], requested: str | None) -> str:
    if requested:
        return requested
    portrait = sum(width < height for width, height in map(photo_size, images))
    if portrait * 2 > len(images):
        profile, reason = SINGLE_PAGE_PROFILE, "photos en hauteur : une page par photo"
    else:
        profile, reason = SPREAD_PROFILE, "photos en largeur : deux pages par photo"
    print(f"Profil : {profile} ({reason})")
    return profile


def crop_photos(images: list[Path], out_dir: Path) -> list[Path]:
    """Replace every photo of a single page by a copy cropped to the paper, written in out_dir."""
    print("Recadrage sur les bords des pages…")
    cropped, whole = [], []
    for path in images:
        image = cv2.imread(str(path))
        corners = page_corners(image)
        if corners is None:
            whole.append(path.stem)
        else:
            path = out_dir / f"{path.stem}.jpg"
            page = crop_to_page(image, corners)
            cv2.imwrite(str(path), page, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        cropped.append(path)
    if whole:
        print(
            f"  bords introuvables, photos gardées entières : {', '.join(whole)}\n"
            f"  à vérifier dans le livre si elles étaient penchées de plus de {MAX_TILT}°"
        )
    return cropped


def find_dark_pages(images: list[Path]) -> list[str]:
    """Pages to keep as photos: the black and white conversion loses white text on black."""
    dark = [path.stem for path in images if has_dark_area(cv2.imread(str(path)))]
    if dark:
        print(f"Pages avec une zone sombre, gardées en photo couleur : {', '.join(dark)}")
    return dark


def dpi_from_format(image: Path, page_format: str, profile: str) -> float:
    page_width_mm, page_height_mm = PAGE_FORMATS[page_format]
    width, height = photo_size(image)
    # The side where the book is tightest in the frame is the one it fills.
    pixels_per_mm = min(
        width / (pages_per_photo(profile) * page_width_mm),
        height / page_height_mm,
    )
    return pixels_per_mm * 25.4 * FRAME_FILL


def estimate_dpi(images: list[Path]) -> DpiEstimate | None:
    """Aglaïa's estimate from the letter size, without the readings that make no sense.

    `aglaia run --input-dpi auto` would trust the 72 dpi tag that iPhone photos carry.
    """
    from aglaia.workers.pdf_dpi import WANT_PAGES, combine, estimate_page, middle_out

    shortest, longest = PLAUSIBLE_LONG_SIDE
    readings = []
    for i in middle_out(len(images)):
        photo = cv2.imread(str(images[i]), cv2.IMREAD_GRAYSCALE)
        reading = estimate_page(photo)
        if reading and shortest <= max(photo.shape) * 25.4 / reading.dpi <= longest:
            readings.append(reading)
        if len(readings) == WANT_PAGES:
            break
    return combine(readings)


def choose_dpi(
    images: list[Path], profile: str, dpi: float | None = None, page_format: str | None = None
) -> float:
    if dpi:
        source = "option --dpi"
    elif page_format:
        dpi, source = dpi_from_format(images[0], page_format, profile), f"format {page_format}"
    else:
        estimate = estimate_dpi(images)
        if estimate and estimate.confidence >= MIN_DPI_CONFIDENCE:
            dpi = estimate.dpi
            source = f"estimé d'après le texte, confiance {estimate.confidence:.2f}"
        else:
            dpi = dpi_from_format(images[0], FALLBACK_FORMAT, profile)
            source = (
                f"estimation peu fiable, format {FALLBACK_FORMAT} supposé ; "
                "précise --format ou --dpi si le résultat est mauvais"
            )
    print(f"DPI : {dpi:.0f} ({source})")
    return dpi


def write_profile(name: str, color: bool, out_dir: Path) -> Path:
    """Write the bundled profile, adapted to phone photos and to the wanted rendering.

    Aglaïa finds a page by its text and cuts what is around: borders, page numbers, illustrations.
    Photos of a single page are cropped to the paper beforehand, so that step is removed.
    """
    definition = yaml.safe_load(bundled_profile(name).read_text(encoding="utf-8"))
    if pages_per_photo(name) == 1:
        removed = ("PageDetector", *BLACK_AND_WHITE_STEPS) if color else ("PageDetector",)
        definition["pipeline"] = [
            step for step in definition["pipeline"] if step["processor"] not in removed
        ]
        for step in definition["pipeline"]:
            if step["processor"] == "SkewFinder":
                step["options"]["max_angle"] = MAX_TILT
    for step in definition["pipeline"]:
        if step["processor"] == "Binarizer" and color:
            step["options"] = {"method": "none"}
    path = out_dir / f"{name}.yaml"
    path.write_text(yaml.safe_dump(definition, sort_keys=False), encoding="utf-8")
    return path


def run_aglaia(images: list[Path], profile: Path, dpi: float, book: Path) -> int:
    command = [sys.executable, "-m", "aglaia", "run", *map(str, images)]
    command += ["--pipeline", str(profile), "--input-dpi", f"force:{dpi:.0f}"]
    command += ["--export", "pdf"]
    command += ["--project-name", book.name, "--parent-dir", str(book.parent)]
    return subprocess.run(command, check=False).returncode


def redo_in_color(project: Path, profile: Path, pages: list[str]) -> int:
    """Process these pages again without the black and white steps, then export the whole book.

    Aglaïa can only skip a step on a page that is already in a project. When it opens a project, it
    processes the pages that have no result.
    """
    from aglaia.storage import StepOverrideRepo, open_db

    steps = yaml.safe_load(profile.read_text(encoding="utf-8"))["pipeline"]
    # Aglaïa counts the steps from 1.
    skipped = [i for i, step in enumerate(steps, 1) if step["processor"] in BLACK_AND_WHITE_STEPS]
    connection = open_db(project)
    try:
        for scan in connection.execute("SELECT id, source_ref FROM scans").fetchall():
            if Path(scan["source_ref"]).stem in pages:
                for step in skipped:
                    StepOverrideRepo(connection).set(scan["id"], "", step, True)
                connection.execute("DELETE FROM branches WHERE scan_id = ?", (scan["id"],))
        connection.commit()
    finally:
        connection.close()
    command = [sys.executable, "-m", "aglaia", "run", str(project)]
    command += ["--pipeline", str(profile), "--export", "pdf"]
    return subprocess.run(command, check=False).returncode


def photos_missing_pages(project: Path, profile: str) -> list[str]:
    """Photos that gave fewer pages than expected, in book order.

    On a two-page photo, Aglaïa finds pages by their text: it drops a blank page or a full-page
    illustration without reporting an error.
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
    project, pdf = (book_dir / f"{name}{ext}" for ext in (".agl", ".pdf"))
    if not args.force and any(path.exists() for path in (project, pdf)):
        raise SystemExit(f"Ce livre existe déjà : {book_dir}\nAjoute --force pour le refaire.")

    configure_aglaia()
    with tempfile.TemporaryDirectory(prefix="scan-book-") as tmp:
        work_dir = Path(tmp)
        images = straighten_photos(convert_heic(photos, work_dir), work_dir)
        profile = choose_profile(images, args.profile)
        dpi = choose_dpi(images, profile, args.dpi, args.format)
        dark_pages = []
        if pages_per_photo(profile) == 1:
            images = crop_photos(images, work_dir)
            if not args.color:
                dark_pages = find_dark_pages(images)
        profile_file = write_profile(profile, args.color, work_dir)
        # Built apart, then moved: a failed run leaves an existing book untouched, and Aglaïa
        # never appends to an old project, which would duplicate every page.
        build_dir = work_dir / "livre"
        code = run_aglaia(images, profile_file, dpi, build_dir / name)
        built = [build_dir / path.name for path in (project, pdf)]
        if dark_pages and built[0].exists():
            code = redo_in_color(built[0], profile_file, dark_pages)
        if not all(path.exists() for path in built):
            raise SystemExit(
                f"\nAglaïa n'a pas produit le livre (code {code}), voir les messages ci-dessus."
            )
        incomplete = photos_missing_pages(built[0], profile)
        book_dir.mkdir(parents=True, exist_ok=True)
        # Left by a crash of the old project: SQLite would replay them into the new one.
        for suffix in ("-wal", "-shm"):
            (book_dir / f"{project.name}{suffix}").unlink(missing_ok=True)
        for path in built:
            shutil.move(path, book_dir / path.name)

    print(f"\nLivre prêt :\n  {pdf}")
    if incomplete:
        print(f"\nAttention, pages absentes du livre pour : {', '.join(incomplete)}")
        if pages_per_photo(profile) == 2:
            print(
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
