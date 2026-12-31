"""The scan-book command, with sips, Aglaïa and Apple Vision replaced at the boundary."""

import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.error import URLError

import cv2
import numpy as np
import pytest
import yaml
from PIL import Image

from scan_book import cli


def make_photo(path: Path, grey: int = 128, width: int = 60, height: int = 40) -> Path:
    """A plain grey photo. A .HEIC one holds PNG data, which only the fake sips reads."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(cv2.imencode(".png", np.full((height, width), grey, np.uint8))[1].tobytes())
    return path


def make_exif_photo(path: Path, orientation: int, width: int, height: int) -> Path:
    """A JPEG stored as width x height, with the EXIF orientation an iPhone would record."""
    path.parent.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    exif[0x0112] = orientation
    Image.new("L", (width, height), 128).save(path, exif=exif)
    return path


def make_text_photo(path: Path, letter_height: int) -> Path:
    """A 900 x 1200 page full of black marks, as tall as the lowercase letters of a book."""
    page = np.full((1200, 900), 255, np.uint8)
    for y in range(30, 1140, 40):
        for x in range(30, 850, 20):
            page[y : y + letter_height, x : x + 8] = 0
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), page)
    return path


class FakeTools:
    """Stands in for the sips and aglaia processes and records what Aglaïa was given."""

    def __init__(self, books_dir: Path) -> None:
        self.books_dir = books_dir
        self.unconvertible: set[str] = set()
        self.exit_code = 0
        self.produces_book = True
        self.pages: dict[str, int] = {}  # photo stem -> pages found, 2 when absent
        self.command: list[str] | None = None

    def run(self, command: list[str], **_: object) -> subprocess.CompletedProcess:
        if command[0] == "sips":
            return self._sips(command)
        assert command[:4] == [sys.executable, "-m", "aglaia", "run"]
        self.command = command
        # Read now: the temporary copies are gone once the command returns.
        paths = [Path(arg) for arg in command[4 : command.index("--pipeline")]]
        self.names = [path.name for path in paths]
        self.images = [cv2.imread(str(path), cv2.IMREAD_GRAYSCALE) for path in paths]
        self.profile = yaml.safe_load(Path(self.option("--pipeline")).read_text(encoding="utf-8"))
        if self.produces_book:
            self._write_book(paths)
        return subprocess.CompletedProcess(command, self.exit_code)

    def _write_book(self, paths: list[Path]) -> None:
        folder, name = Path(self.option("--parent-dir")), self.option("--project-name")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.pdf").write_text("new pdf")
        # The columns of Aglaïa's schema that scan-book reads.
        connection = sqlite3.connect(folder / f"{name}.agl")
        connection.execute("CREATE TABLE scans (id INTEGER, idx INTEGER, source_ref TEXT)")
        connection.execute("CREATE TABLE branches (id INTEGER PRIMARY KEY, scan_id INTEGER)")
        for i, path in enumerate(paths, 1):
            connection.execute("INSERT INTO scans VALUES (?, ?, ?)", (i, i, str(path)))
            for _ in range(self.pages.get(path.stem, 2)):
                connection.execute("INSERT INTO branches (scan_id) VALUES (?)", (i,))
        connection.commit()
        connection.close()

    def _sips(self, command: list[str]) -> subprocess.CompletedProcess:
        assert command[1:4] == ["-s", "format", "jpeg"]
        out_dir = Path(command[command.index("--out") + 1])
        for photo in (Path(arg) for arg in command if arg.lower().endswith((".heic", ".heif"))):
            if photo.name not in self.unconvertible:
                cv2.imwrite(str(out_dir / f"{photo.stem}.jpg"), cv2.imread(str(photo)))
        # Like the real one, sips may report success although a photo was not converted.
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    def option(self, name: str) -> str:
        return self.command[self.command.index(name) + 1]


@pytest.fixture
def tools(tmp_path, monkeypatch) -> FakeTools:
    fake = FakeTools(tmp_path / "livres")
    monkeypatch.setattr(cli, "BOOKS_DIR", fake.books_dir)
    monkeypatch.setattr(cli, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(cli, "configure_aglaia", lambda: None)
    monkeypatch.setattr(cli, "text_line_angles", lambda image: [0.0] * 3)
    monkeypatch.setattr(cli, "page_corners", lambda image: None)
    monkeypatch.setattr(cli, "has_dark_area", lambda image: False)
    monkeypatch.setattr(cli.subprocess, "run", fake.run)
    return fake


@pytest.fixture
def photos_dir(tmp_path) -> Path:
    return tmp_path / "photos"


# Photo selection


def test_only_visible_photos_are_kept_sorted_by_name_ignoring_case(photos_dir):
    names = ["d.HEIC", "B.heif", "a.JPG", "C.jpeg", "e.Png"]
    for name in [*names, "._a.JPG", ".hidden.png", "clip.MOV", "notes.txt"]:
        make_photo(photos_dir / name)

    found = [path.name for path in cli.find_photos(photos_dir)]

    assert found == ["a.JPG", "B.heif", "C.jpeg", "d.HEIC", "e.Png"]


def test_ignored_files_are_named_except_iphone_sidecars(photos_dir, capsys):
    for name in ["IMG_1.HEIC", "IMG_1.MOV", "IMG_1.AAE", "IMG_2.DNG", "IMG_3.webp"]:
        make_photo(photos_dir / name)

    cli.find_photos(photos_dir)

    assert "ignorés (ni HEIC, ni JPG, ni PNG) : IMG_2.DNG, IMG_3.webp\n" in capsys.readouterr().out


def test_missing_folder_is_an_error(photos_dir):
    with pytest.raises(SystemExit, match="Dossier introuvable"):
        cli.find_photos(photos_dir)


def test_folder_without_photos_is_an_error(photos_dir):
    make_photo(photos_dir / "clip.mov")
    with pytest.raises(SystemExit, match="Aucune photo"):
        cli.find_photos(photos_dir)


def test_folder_without_photos_names_the_subfolders_that_have_some(photos_dir):
    make_photo(photos_dir / "roman" / "IMG_1.HEIC")
    for name in ["videos/clip.mov", ".thumbs/IMG_1.jpg", "usb/._IMG_1.jpg"]:
        make_photo(photos_dir / name)

    with pytest.raises(SystemExit) as error:
        cli.find_photos(photos_dir)

    hints = [line for line in str(error.value).splitlines() if "Il y en a dans" in line]
    assert hints == [f"Il y en a dans : {photos_dir / 'roman'}"]


def test_two_photos_with_the_same_stem_are_an_error_naming_only_them(photos_dir):
    for name in ["IMG_1.HEIC", "img_1.jpg", "IMG_2.HEIC"]:
        make_photo(photos_dir / name)

    with pytest.raises(SystemExit) as error:
        cli.find_photos(photos_dir)

    assert "IMG_1.HEIC" in str(error.value)
    assert "img_1.jpg" in str(error.value)
    assert "IMG_2" not in str(error.value)


# Profile


LANDSCAPE, PORTRAIT = (60, 40), (40, 60)


@pytest.mark.parametrize(
    ("sizes", "profile"),
    [
        ([PORTRAIT, PORTRAIT, LANDSCAPE], "book_flat_x1"),
        ([PORTRAIT, LANDSCAPE], "book_curved_x2"),
        ([PORTRAIT, LANDSCAPE, LANDSCAPE], "book_curved_x2"),
    ],
)
def test_one_page_profile_needs_a_majority_of_portrait_photos(tmp_path, sizes, profile):
    photos = [
        make_photo(tmp_path / f"IMG_{i}.png", width=width, height=height)
        for i, (width, height) in enumerate(sizes)
    ]

    assert cli.choose_profile(photos, None) == profile


@pytest.mark.parametrize(
    ("orientation", "stored", "profile"),
    [
        (6, LANDSCAPE, "book_flat_x1"),
        (8, PORTRAIT, "book_curved_x2"),
        (3, PORTRAIT, "book_flat_x1"),  # a half turn: still portrait
    ],
)
def test_profile_follows_the_photo_as_displayed(tmp_path, orientation, stored, profile):
    photo = make_exif_photo(tmp_path / "IMG_1.jpg", orientation, *stored)

    assert cli.choose_profile([photo], None) == profile


def test_requested_profile_wins_over_the_shape_of_the_photos(tmp_path):
    photo = make_photo(tmp_path / "IMG_1.png", width=40, height=60)

    assert cli.choose_profile([photo], "book_flat_x2") == "book_flat_x2"


def test_profile_is_chosen_after_the_photos_are_turned_upright(tools, photos_dir, monkeypatch):
    make_photo(photos_dir / "IMG_1.jpg", width=60, height=40)
    monkeypatch.setattr(cli, "text_line_angles", lambda image: [90.0] * 3)

    cli.main([str(photos_dir)])

    assert tools.profile["name"] == "book_flat_x1"


@pytest.mark.parametrize("name", ["book_curved_x1", "sheet_flat_x1", "book_curved_x2"])
@pytest.mark.parametrize("color", [False, True])
def test_written_profile_changes_only_the_color_and_single_page_steps(tmp_path, name, color):
    expected = yaml.safe_load(cli.bundled_profile(name).read_text(encoding="utf-8"))
    if name.endswith("_x1"):
        # The photo is cropped to the paper already, and Aglaïa misreads the tilt of colour images.
        removed = ["PageDetector", "Binarizer", "SkewFinder"] if color else ["PageDetector"]
        expected["pipeline"] = [
            step for step in expected["pipeline"] if step["processor"] not in removed
        ]
    for step in expected["pipeline"]:
        if step["processor"] == "SkewFinder" and name.endswith("_x1"):
            step["options"]["max_angle"] = 5
        if step["processor"] == "Binarizer" and color:
            step["options"] = {"method": "none"}

    path = cli.write_profile(name, color, tmp_path)

    assert path.parent == tmp_path
    assert yaml.safe_load(path.read_text(encoding="utf-8")) == expected


@pytest.mark.parametrize("name", ["book_curved_x1", "book_flat_x1", "sheet_flat_x1"])
def test_aglaia_accepts_a_profile_without_page_detection(tmp_path, monkeypatch, name):
    # Aglaïa refuses a profile when a step needs data that no earlier step provides.
    for variable in ("AGLAIA_APP_DATA_DIR", "AGLAIA_LOG_DIR", "AGLAIA_CACHE_DIR"):
        monkeypatch.setenv(variable, str(tmp_path / "state"))
    from aglaia.workers import Initializer

    # The real chain starts processes: keep only the configured steps it is given.
    monkeypatch.setattr(Initializer, "IntegratedProcessingChain", lambda steps, *_, **__: steps)
    profile = cli.write_profile(name, False, tmp_path)
    args = SimpleNamespace(pipeline=profile, debug=False, options={}, workers=1)

    steps = Initializer.create_processing_chain(args, None, db_path="unused")

    written = yaml.safe_load(profile.read_text(encoding="utf-8"))["pipeline"]
    assert [step.processor_name for step in steps] == [step["processor"] for step in written]


# DPI


@pytest.fixture(scope="module")
def iphone_photo(tmp_path_factory) -> Path:
    return make_photo(tmp_path_factory.mktemp("iphone") / "IMG_1.png", width=5712, height=4284)


def set_estimate(monkeypatch, dpi: float, confidence: float) -> None:
    estimate = SimpleNamespace(dpi=dpi, confidence=confidence)
    monkeypatch.setattr(cli, "estimate_dpi", lambda images: estimate)


@pytest.mark.parametrize(
    ("profile", "options", "dpi"),
    [
        # 25.4 * 0.85 * min(5712 / book width, 4284 / book height)
        ("book_curved_x2", {"page_format": "a4"}, 293.6),
        ("book_curved_x2", {"page_format": "a5"}, 416.6),
        ("book_curved_joint", {"page_format": "poche"}, 519.6),
        ("book_curved_x1", {"page_format": "a4"}, 311.4),
        ("book_curved_x2", {"dpi": 350}, 350),
    ],
)
def test_dpi_and_format_win_over_a_confident_estimate(
    iphone_photo, monkeypatch, profile, options, dpi
):
    set_estimate(monkeypatch, dpi=222, confidence=1.0)

    assert cli.choose_dpi([iphone_photo], profile, **options) == pytest.approx(dpi, abs=0.1)


@pytest.mark.parametrize(("orientation", "stored"), [(1, (3024, 4032)), (6, (4032, 3024))])
def test_format_uses_the_displayed_width_of_a_portrait_photo_of_an_open_book(
    tmp_path, orientation, stored
):
    photo = make_exif_photo(tmp_path / "IMG_1.jpg", orientation, *stored)

    # 3024 px cover the 420 mm of the spread: 25.4 * 0.85 * 3024 / 420
    dpi = cli.choose_dpi([photo], "book_curved_x2", page_format="a4")
    assert dpi == pytest.approx(155.4, abs=0.1)


@pytest.mark.parametrize(
    ("option", "dpi"), [("--dpi=350", "force:350"), ("--format=a5", "force:4")]
)
def test_scale_options_reach_aglaia(tools, photos_dir, option, dpi):
    make_photo(photos_dir / "IMG_1.jpg")  # 60 x 40: 25.4 * 0.85 * 40 / 210 = 4.1 for A5

    cli.main([str(photos_dir), option])

    assert tools.option("--input-dpi") == dpi


@pytest.mark.parametrize(("confidence", "dpi"), [(0.3, 222), (0.29, 293.6)])
def test_estimate_is_used_only_from_a_confidence_of_0_3(iphone_photo, monkeypatch, confidence, dpi):
    set_estimate(monkeypatch, dpi=222, confidence=confidence)

    assert cli.choose_dpi([iphone_photo], "book_curved_x2") == pytest.approx(dpi, abs=0.1)


def test_a4_is_assumed_when_no_page_can_be_estimated(iphone_photo):
    # A blank photo: Aglaïa's real estimator finds no text.
    assert cli.choose_dpi([iphone_photo], "book_curved_x2") == pytest.approx(293.6, abs=0.1)


# Lowercase letters are 0.0718 inch tall (11 pt text, x-height of 0.47 em), so on a photo 1200 px
# long, letters of N px mean that it covers 1200 / N * 0.0718 * 25.4 = 2188 / N mm.
@pytest.mark.parametrize(
    ("letter_height", "kept"),
    [
        (3, False),  # 729 mm
        (4, True),  # 547 mm
        (20, True),  # 109 mm
        (24, False),  # 91 mm
    ],
)
def test_reading_is_kept_only_if_the_photo_covers_100_to_700_mm(tmp_path, letter_height, kept):
    odd = make_text_photo(tmp_path / "IMG_2.png", letter_height)
    good = make_text_photo(tmp_path / "IMG_1.png", 10)

    readings = [reading.xheight_px for reading in cli.estimate_dpi([good, odd]).per_page]

    assert readings == ([letter_height, 10] if kept else [10])


def test_estimate_looks_past_bad_readings_until_it_has_five_good_ones(tmp_path):
    # Read from the middle outwards: 5, 6, 4, 7, 3, 8, 2, 9, then 1, 10, 0.
    heights = {5: 24, 6: 24, 4: 24, 7: 10, 3: 10, 8: 10, 2: 10, 9: 10, 1: 20, 10: 20, 0: 20}
    photos = [make_text_photo(tmp_path / f"IMG_{i}.png", heights[i]) for i in range(11)]

    estimate = cli.estimate_dpi(photos)

    assert [reading.xheight_px for reading in estimate.per_page] == [10] * 5
    assert estimate.dpi == pytest.approx(10 / (0.47 * 11 / 72), abs=0.1)


@pytest.mark.parametrize("options", [["--dpi", "0.4"], ["--dpi", "nan"], ["--dpi=-300"]])
def test_dpi_must_be_at_least_1(options, capsys):
    with pytest.raises(SystemExit):
        cli.parse_args(["photos", *options])
    assert "nombre d'au moins 1 attendu" in capsys.readouterr().err


def test_dpi_and_format_cannot_be_combined(capsys):
    with pytest.raises(SystemExit):
        cli.parse_args(["photos", "--dpi", "300", "--format", "a5"])
    assert "not allowed with" in capsys.readouterr().err


# Preparing the photos


def test_order_and_content_survive_mixed_formats_and_rotations(tools, photos_dir, monkeypatch):
    greys = {
        "IMG_1.HEIC": 40,
        "img_2.jpg": 90,
        "IMG_3.png": 140,
        "IMG_4.heic": 190,
        "IMG_5.JPG": 240,
    }
    originals = {make_photo(photos_dir / name, grey) for name, grey in greys.items()}
    before = {path: path.read_bytes() for path in originals}
    sideways = {90, 190}
    monkeypatch.setattr(
        cli,
        "text_line_angles",
        lambda image: [90.0 if any(abs(image.mean() - g) < 5 for g in sideways) else 0.0] * 3,
    )

    assert cli.main([str(photos_dir), "--dpi", "300"]) == 0

    assert [Path(name).stem for name in tools.names] == [
        "IMG_1",
        "img_2",
        "IMG_3",
        "IMG_4",
        "IMG_5",
    ]
    assert [image.mean() for image in tools.images] == pytest.approx(list(greys.values()), abs=2)
    upright, turned = (40, 60), (60, 40)
    assert [image.shape for image in tools.images] == [upright, turned, upright, turned, upright]
    assert {path: path.read_bytes() for path in photos_dir.iterdir()} == before


def test_photo_with_too_little_text_is_left_as_is_and_named(tools, photos_dir, monkeypatch, capsys):
    photo = make_photo(photos_dir / "IMG_7.jpg")
    monkeypatch.setattr(cli, "text_line_angles", lambda image: [90.0])

    cli.main([str(photos_dir), "--dpi", "300"])

    assert str(photo.resolve()) in tools.command
    unsure = [line for line in capsys.readouterr().out.splitlines() if "sens incertain" in line]
    assert len(unsure) == 1
    assert unsure[0].endswith(": IMG_7")


def test_unreadable_photo_stops_before_aglaia_and_is_named(tools, photos_dir):
    make_photo(photos_dir / "IMG_1.jpg")
    (photos_dir / "IMG_2.jpg").write_bytes(b"not an image")

    with pytest.raises(SystemExit, match=r"IMG_2\.jpg"):
        cli.main([str(photos_dir)])

    assert tools.command is None


def test_incomplete_heic_conversion_stops_before_aglaia_and_names_the_photo(tools, photos_dir):
    for name in ["IMG_1.HEIC", "IMG_2.HEIC"]:
        make_photo(photos_dir / name)
    tools.unconvertible = {"IMG_2.HEIC"}

    with pytest.raises(SystemExit) as error:
        cli.main([str(photos_dir)])

    assert "IMG_2.HEIC" in str(error.value)
    assert "IMG_1.HEIC" not in str(error.value)
    assert tools.command is None


def test_single_pages_are_cropped_after_the_dpi_is_chosen(tools, photos_dir, monkeypatch, capsys):
    for name, grey in [("IMG_1.jpg", 160), ("IMG_2.jpg", 200)]:
        make_photo(photos_dir / name, grey, width=400, height=600)
    before = read_files(photos_dir)
    page = np.float32([[50, 100], [350, 100], [350, 500], [50, 500]])
    monkeypatch.setattr(cli, "page_corners", lambda image: page if image.mean() < 180 else None)

    cli.main([str(photos_dir), "--format", "a4"])

    assert tools.names == ["IMG_1.jpg", "IMG_2.jpg"]
    cropped, whole = tools.images
    assert max(cropped.shape) < 600  # the page is 400 px high, plus its white border
    assert cropped[cropped.shape[0] // 2, cropped.shape[1] // 2] == pytest.approx(160, abs=2)
    assert whole.shape == (600, 400)
    # Measured on the whole photo: 25.4 * 0.85 * 400 / 210
    assert tools.option("--input-dpi") == "force:41"
    assert read_files(photos_dir) == before
    assert "photos gardées entières : IMG_2\n" in capsys.readouterr().out


@pytest.fixture
def redone(monkeypatch) -> list[tuple[str, list[str]]]:
    """Projects processed again in colour, with the pages asked for. Dark means below 100 here."""
    calls = []

    def redo(project: Path, profile: Path, pages: list[str]) -> int:
        assert project.exists()
        assert profile.exists()
        calls.append((project.name, pages))
        return 3

    monkeypatch.setattr(cli, "has_dark_area", lambda image: image.mean() < 100)
    monkeypatch.setattr(cli, "redo_in_color", redo)
    return calls


def test_dark_single_pages_are_kept_in_color_and_named(tools, photos_dir, redone, capsys):
    for name, grey in [("IMG_1.jpg", 60), ("IMG_2.jpg", 200), ("IMG_3.jpg", 60)]:
        make_photo(photos_dir / name, grey, width=400, height=600)

    code = cli.main([str(photos_dir), "--name", "livre"])

    assert redone == [("livre.agl", ["IMG_1", "IMG_3"])]
    assert code == 3
    assert "gardées en photo couleur : IMG_1, IMG_3\n" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("size", "grey", "options"),
    [
        ((400, 600), 200, []),  # nothing dark
        ((400, 600), 60, ["--color"]),  # everything is in colour already
        ((600, 400), 60, []),  # two pages per photo
    ],
)
def test_book_is_not_processed_twice_without_need(tools, photos_dir, redone, size, grey, options):
    make_photo(photos_dir / "IMG_1.jpg", grey, *size)

    assert cli.main([str(photos_dir), *options]) == 0

    assert redone == []


def test_dark_pages_are_not_redone_when_aglaia_made_no_project(tools, photos_dir, redone):
    make_photo(photos_dir / "IMG_1.jpg", 60, width=400, height=600)
    tools.produces_book = False

    with pytest.raises(SystemExit, match="n'a pas produit le livre"):
        cli.main([str(photos_dir)])

    assert redone == []


def test_only_the_dark_pages_lose_their_result_and_skip_the_black_and_white_steps(
    tmp_path, monkeypatch
):
    from aglaia.storage import StepOverrideRepo, open_db

    project = tmp_path / "livre.agl"
    connection = open_db(project)
    connection.execute("PRAGMA foreign_keys = OFF")
    for i in (1, 2):
        connection.execute(
            "INSERT INTO scans (id, idx, source, source_ref, pipeline_version_id, created_at)"
            " VALUES (?, ?, 'import', ?, 1, '')",
            (i, i, f"/tmp/IMG_{i}.jpg"),
        )
        connection.execute(
            "INSERT INTO branches VALUES (?, ?, '', 1, 1, '', '', NULL)",
            (i, i),
        )
    connection.close()
    profile = cli.write_profile("book_flat_x1", False, tmp_path)
    commands = []

    def run(command: list[str], **_: object) -> subprocess.CompletedProcess:
        commands.append(command)
        return subprocess.CompletedProcess(command, 4)

    monkeypatch.setattr(cli.subprocess, "run", run)

    assert cli.redo_in_color(project, profile, ["IMG_2"]) == 4

    connection = open_db(project)
    left = [row["scan_id"] for row in connection.execute("SELECT scan_id FROM branches")]
    skipped = {i: StepOverrideRepo(connection).map_for_scan(i) for i in (1, 2)}
    connection.close()
    assert left == [1]
    assert skipped[1] == set()
    steps = yaml.safe_load(profile.read_text(encoding="utf-8"))["pipeline"]
    names = {steps[index - 1]["processor"] for _, index in skipped[2]}
    assert names == {"Binarizer", "SkewFinder"}
    assert len(skipped[2]) == 3  # SkewFinder is there twice
    assert commands[0][4] == str(project)


def test_two_page_photos_are_not_cropped(tools, photos_dir, monkeypatch):
    photo = make_photo(photos_dir / "IMG_1.jpg", width=600, height=400)
    page = np.float32([[50, 50], [550, 50], [550, 350], [50, 350]])
    monkeypatch.setattr(cli, "page_corners", lambda image: page)

    cli.main([str(photos_dir)])

    assert str(photo.resolve()) in tools.command


# Running Aglaïa


def test_aglaia_receives_the_book_settings(tools, photos_dir):
    make_photo(photos_dir / "IMG_1.jpg")

    cli.main([str(photos_dir), "--name", "vol. 2", "--dpi", "299.6"])

    assert tools.option("--input-dpi") == "force:300"
    assert tools.option("--export") == "pdf"
    assert "--ocr" not in tools.command
    assert tools.option("--project-name") == "vol. 2"
    book = tools.books_dir / "vol. 2"
    assert sorted(path.name for path in book.iterdir()) == ["vol. 2.agl", "vol. 2.pdf"]


def test_defaults_are_the_folder_name_and_black_and_white(tools, tmp_path):
    make_photo(tmp_path / "mon-livre" / "IMG_1.jpg")

    cli.main([str(tmp_path / "mon-livre")])

    assert tools.option("--project-name") == "mon-livre"
    binarizer = next(s for s in tools.profile["pipeline"] if s["processor"] == "Binarizer")
    assert binarizer["options"]["method"] != "none"


def test_color_option_reaches_aglaia(tools, photos_dir):
    make_photo(photos_dir / "IMG_1.jpg")

    cli.main([str(photos_dir), "--color"])

    binarizer = next(s for s in tools.profile["pipeline"] if s["processor"] == "Binarizer")
    assert binarizer["options"] == {"method": "none"}


def test_partial_book_is_kept_and_the_exit_code_returned(tools, photos_dir, capsys):
    make_photo(photos_dir / "IMG_1.jpg")
    tools.exit_code = 3

    assert cli.main([str(photos_dir), "--name", "livre"]) == 3

    assert "code 3" in capsys.readouterr().err
    assert (tools.books_dir / "livre" / "livre.pdf").read_text() == "new pdf"


@pytest.mark.parametrize(
    ("profile", "pages", "named"),
    [
        ("book_curved_x2", {"IMG_2": 1, "IMG_3": 0}, "IMG_2, IMG_3"),
        ("book_flat_x1", {"IMG_1": 1, "IMG_2": 1, "IMG_3": 0}, "IMG_3"),
    ],
)
def test_photos_with_missing_pages_are_named(tools, photos_dir, capsys, profile, pages, named):
    for number in (1, 2, 3):
        make_photo(photos_dir / f"IMG_{number}.jpg")
    tools.pages = pages

    assert cli.main([str(photos_dir), "--profile", profile]) == 0

    output = capsys.readouterr().out
    assert f"pages absentes du livre pour : {named}\n" in output
    # Only two-page profiles look for pages by their text, and so lose the blank ones.
    assert ("Normal pour une couverture" in output) == profile.endswith("_x2")


def test_complete_book_gives_no_warning(tools, photos_dir, capsys):
    make_photo(photos_dir / "IMG_1.jpg")

    cli.main([str(photos_dir)])

    assert "Attention" not in capsys.readouterr().out


def test_first_run_without_network_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "STATE_DIR", tmp_path / "state")
    for name in ("AGLAIA_APP_DATA_DIR", "AGLAIA_LOG_DIR", "AGLAIA_CACHE_DIR"):
        monkeypatch.setenv(name, str(tmp_path / "state"))  # restored after the test

    def offline(*_: object) -> None:
        raise URLError("offline")

    monkeypatch.setattr("aglaia.app_data.models.download_model", offline)

    with pytest.raises(SystemExit, match="Téléchargement impossible"):
        cli.configure_aglaia()


# Existing book


@pytest.fixture
def old_book(tools) -> dict[Path, bytes]:
    folder = tools.books_dir / "vol. 2"
    folder.mkdir(parents=True)
    for suffix in [".agl", ".agl-wal", ".agl-shm", ".pdf"]:
        (folder / f"vol. 2{suffix}").write_bytes(f"old {suffix}".encode())
    (folder / "notes.txt").write_bytes(b"mine")
    return read_files(folder)


def read_files(folder: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in folder.iterdir()}


def test_existing_book_is_refused_without_force(tools, photos_dir, old_book):
    make_photo(photos_dir / "IMG_1.jpg")

    with pytest.raises(SystemExit, match="existe déjà"):
        cli.main([str(photos_dir), "--name", "vol. 2"])

    assert tools.command is None
    assert read_files(tools.books_dir / "vol. 2") == old_book


def test_exported_pdf_alone_is_protected_too(tools, photos_dir):
    make_photo(photos_dir / "IMG_1.jpg")
    exported = tools.books_dir / "livre" / "livre.pdf"
    exported.parent.mkdir(parents=True)
    exported.write_text("old")

    with pytest.raises(SystemExit, match="existe déjà"):
        cli.main([str(photos_dir), "--name", "livre"])

    assert exported.read_text() == "old"


def test_force_replaces_the_old_book_and_nothing_else(tools, photos_dir, old_book):
    make_photo(photos_dir / "IMG_1.jpg")

    assert cli.main([str(photos_dir), "--name", "vol. 2", "--force"]) == 0

    folder = tools.books_dir / "vol. 2"
    files = {path.name: content for path, content in read_files(folder).items()}
    assert set(files) == {"vol. 2.agl", "vol. 2.pdf", "notes.txt"}
    assert files["vol. 2.pdf"] == b"new pdf"
    assert files["vol. 2.agl"].startswith(b"SQLite format 3")
    assert files["notes.txt"] == b"mine"


def test_force_keeps_the_old_book_when_heic_conversion_fails(tools, photos_dir, old_book):
    make_photo(photos_dir / "IMG_1.HEIC")
    tools.unconvertible = {"IMG_1.HEIC"}

    with pytest.raises(SystemExit, match="Conversion impossible"):
        cli.main([str(photos_dir), "--name", "vol. 2", "--force"])

    assert read_files(tools.books_dir / "vol. 2") == old_book


def test_force_keeps_the_old_book_when_aglaia_produces_nothing(tools, photos_dir, old_book):
    make_photo(photos_dir / "IMG_1.jpg")
    tools.produces_book, tools.exit_code = False, 2

    with pytest.raises(SystemExit, match="code 2"):
        cli.main([str(photos_dir), "--name", "vol. 2", "--force"])

    assert read_files(tools.books_dir / "vol. 2") == old_book
