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

from scan_book import cli


def make_photo(path: Path, grey: int = 128, width: int = 60, height: int = 40) -> Path:
    """A plain grey photo. A .HEIC one holds PNG data, which only the fake sips reads."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(cv2.imencode(".png", np.full((height, width), grey, np.uint8))[1].tobytes())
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
        (folder / f"{name}.md").write_text("new md")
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


def test_two_photos_with_the_same_stem_are_an_error_naming_only_them(photos_dir):
    for name in ["IMG_1.HEIC", "img_1.jpg", "IMG_2.HEIC"]:
        make_photo(photos_dir / name)

    with pytest.raises(SystemExit) as error:
        cli.find_photos(photos_dir)

    assert "IMG_1.HEIC" in str(error.value)
    assert "img_1.jpg" in str(error.value)
    assert "IMG_2" not in str(error.value)


# DPI


@pytest.fixture(scope="module")
def iphone_photo(tmp_path_factory) -> Path:
    return make_photo(tmp_path_factory.mktemp("iphone") / "IMG_1.png", width=5712, height=4284)


def set_estimate(monkeypatch, dpi: float, confidence: float) -> None:
    estimate = SimpleNamespace(dpi=dpi, confidence=confidence)
    monkeypatch.setattr("aglaia.workers.pdf_dpi.estimate_pages", lambda *_: estimate)


@pytest.mark.parametrize(
    ("options", "dpi"),
    [
        # 25.4 * 0.85 * min(5712 / book width, 4284 / book height)
        (["--format", "a4"], 293.6),
        (["--format", "a5"], 416.6),
        (["--format", "poche", "--profile", "book_curved_joint"], 519.6),
        (["--format", "a4", "--profile", "book_curved_x1"], 311.4),
        (["--dpi", "350"], 350),
    ],
)
def test_dpi_and_format_options_win_over_a_confident_estimate(
    iphone_photo, monkeypatch, options, dpi
):
    set_estimate(monkeypatch, dpi=222, confidence=1.0)
    args = cli.parse_args([str(iphone_photo.parent), *options])

    assert cli.choose_dpi([iphone_photo], args) == pytest.approx(dpi, abs=0.1)


def test_format_uses_the_width_of_a_portrait_photo_of_an_open_book(tmp_path):
    photo = make_photo(tmp_path / "IMG_1.png", width=3024, height=4032)
    args = cli.parse_args([str(tmp_path), "--format", "a4"])

    # 3024 px cover the 420 mm of the spread: 25.4 * 0.85 * 3024 / 420
    assert cli.choose_dpi([photo], args) == pytest.approx(155.4, abs=0.1)


@pytest.mark.parametrize(("confidence", "dpi"), [(0.3, 222), (0.29, 293.6)])
def test_estimate_is_used_only_from_a_confidence_of_0_3(iphone_photo, monkeypatch, confidence, dpi):
    set_estimate(monkeypatch, dpi=222, confidence=confidence)
    args = cli.parse_args([str(iphone_photo.parent)])

    assert cli.choose_dpi([iphone_photo], args) == pytest.approx(dpi, abs=0.1)


def test_a4_is_assumed_when_no_page_can_be_estimated(iphone_photo):
    # A blank photo: Aglaïa's real estimator finds no text and returns None.
    args = cli.parse_args([str(iphone_photo.parent)])

    assert cli.choose_dpi([iphone_photo], args) == pytest.approx(293.6, abs=0.1)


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


# Running Aglaïa


def test_aglaia_receives_the_book_settings(tools, photos_dir):
    make_photo(photos_dir / "IMG_1.jpg")

    cli.main([str(photos_dir), "--name", "vol. 2", "--dpi", "299.6", "--lang", "fr-FR+en-US"])

    assert tools.option("--input-dpi") == "force:300"
    assert tools.option("--ocr-lang") == "fr-FR+en-US"
    assert tools.option("--export") == "pdf+md"
    assert tools.option("--project-name") == "vol. 2"
    book = tools.books_dir / "vol. 2"
    assert sorted(path.name for path in book.iterdir()) == ["vol. 2.agl", "vol. 2.md", "vol. 2.pdf"]


def test_defaults_are_the_folder_name_french_and_the_black_and_white_double_page(tools, tmp_path):
    make_photo(tmp_path / "mon-livre" / "IMG_1.jpg")

    cli.main([str(tmp_path / "mon-livre")])

    assert tools.option("--project-name") == "mon-livre"
    assert tools.option("--ocr-lang") == "fr-FR"
    assert tools.option("--pipeline") == str(cli.bundled_profile("book_curved_x2"))


@pytest.mark.parametrize("profile", ["book_curved_x2", "sheet_flat_x1"])
def test_color_changes_only_the_binarizer_step(tools, photos_dir, profile):
    make_photo(photos_dir / "IMG_1.jpg")
    expected = yaml.safe_load(cli.bundled_profile(profile).read_text(encoding="utf-8"))
    binarizers = [step for step in expected["pipeline"] if step["processor"] == "Binarizer"]
    assert len(binarizers) == 1
    binarizers[0]["options"] = {"method": "none"}
    # The variant is a different profile, so its name is the one other thing that differs.
    expected["name"] = f"{profile}_color"

    cli.main([str(photos_dir), "--color", "--profile", profile])

    assert tools.profile == expected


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

    assert f"pages absentes du livre pour : {named}\n" in capsys.readouterr().out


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
    for suffix in [".agl", ".agl-wal", ".agl-shm", ".pdf", ".md"]:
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


@pytest.mark.parametrize("suffix", [".pdf", ".md"])
def test_exported_file_alone_is_protected_too(tools, photos_dir, suffix):
    make_photo(photos_dir / "IMG_1.jpg")
    exported = tools.books_dir / "livre" / f"livre{suffix}"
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
    assert set(files) == {"vol. 2.agl", "vol. 2.pdf", "vol. 2.md", "notes.txt"}
    assert files["vol. 2.pdf"] == b"new pdf"
    assert files["vol. 2.md"] == b"new md"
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
