"""Cropping a photo to the paper, with the real Apple Vision."""

import cv2
import numpy as np
import pytest

from scan_book.page_crop import crop_to_page, has_dark_area, page_corners

TABLE = (40, 45, 50)
RED, GREEN, BLUE, YELLOW = (0, 0, 220), (0, 180, 0), (220, 0, 0), (0, 200, 220)


def photograph(page: np.ndarray, corners: list[list[int]], width: int, height: int) -> np.ndarray:
    """The page lying on a dark table, its corners (clockwise from top left) at these pixels."""
    page_height, page_width = page.shape[:2]
    edges = np.float32([[0, 0], [page_width, 0], [page_width, page_height], [0, page_height]])
    transform = cv2.getPerspectiveTransform(edges, np.float32(corners))
    return cv2.warpPerspective(page, transform, (width, height), borderValue=TABLE)


def text_page(width: int, height: int) -> np.ndarray:
    page = np.full((height, width, 3), 235, np.uint8)
    for y in range(100, height - 100, 30):
        page[y : y + 10, 80 : width - 80] = 40
    return page


@pytest.mark.parametrize(
    ("photo_size", "corners"),
    [
        ((900, 1200), [[100, 120], [800, 100], [830, 1100], [70, 1080]]),
        ((900, 1200), [[190, 90], [830, 180], [700, 1110], [60, 1020]]),  # turned by 8 degrees
        ((1200, 900), [[120, 100], [1080, 120], [1100, 800], [100, 780]]),
    ],
)
def test_page_on_a_dark_table_is_found_clockwise_from_its_top_left(photo_size, corners):
    page = text_page(600, 800) if photo_size[0] < photo_size[1] else text_page(800, 600)

    found = page_corners(photograph(page, corners, *photo_size))

    assert found == pytest.approx(np.float32(corners), abs=12)


def test_sheet_covering_too_little_of_the_photo_is_not_taken_for_the_page():
    # 500 x 667 px, 31 % of the photo: Vision is sure of it, but it can be a printed frame.
    corners = [[200, 250], [700, 250], [700, 917], [200, 917]]

    assert page_corners(photograph(text_page(600, 800), corners, 900, 1200)) is None


@pytest.mark.parametrize(
    "corners",
    [
        [[250, 100], [650, 100], [850, 1100], [50, 1100]],  # bottom twice as wide as the top
        [[50, 50], [850, 300], [850, 900], [50, 1150]],  # left side 1.8 times the right one
    ],
)
def test_distorted_outline_is_not_taken_for_the_page(corners):
    assert page_corners(photograph(text_page(600, 800), corners, 900, 1200)) is None


def test_page_filling_the_whole_photo_has_no_edges_to_find():
    # Vision still guesses a plausible outline, with a low confidence.
    assert page_corners(text_page(1000, 1300)) is None


def test_cropped_page_is_a_rectangle_on_white_with_every_corner_in_its_place():
    page = np.zeros((800, 600, 3), np.uint8)
    page[:400, :300], page[:400, 300:] = RED, GREEN
    page[400:, 300:], page[400:, :300] = BLUE, YELLOW
    # Seen at an angle: 500 px wide at the top, 700 at the bottom, and 806 px sides.
    corners = [[200, 150], [700, 150], [800, 950], [100, 950]]

    cropped = crop_to_page(photograph(page, corners, 900, 1200), np.float32(corners))

    border = (cropped.shape[1] - 600) // 2
    assert border > 0
    assert cropped.shape == (806 + 2 * border, 600 + 2 * border, 3)
    page_only = cropped[border:-border, border:-border]
    # Just inside each corner: neither the table nor another part of the page.
    for (y, x), color in {(8, 8): RED, (8, -8): GREEN, (-8, -8): BLUE, (-8, 8): YELLOW}.items():
        assert page_only[y, x] == pytest.approx(np.array(color), abs=5)
    cropped[border:-border, border:-border] = 255
    assert (cropped == 255).all()


@pytest.mark.parametrize("tilt", [4.8, -4.8])
def test_logo_at_the_paper_edge_survives_the_rotation_by_aglaia(tilt):
    from aglaia.ImageBuffer import ImageBuffer, ImageType
    from aglaia.processors.SkewFinder import SkewFinder, SkewFinderOption

    # An A4 page whose text is printed askew, with a logo in each corner of the paper.
    page = np.full((1131, 800, 3), 235, np.uint8)
    for y in range(200, 950, 30):
        page[y : y + 10, 150:650] = 40
    turn = cv2.getRotationMatrix2D((400, 565), tilt, 1)
    page = cv2.warpAffine(page, turn, (800, 1131), borderValue=(235, 235, 235))
    for y in (0, 1091):
        for x in (0, 760):
            page[y : y + 40, x : x + 40] = RED
    corners = [[50, 40], [850, 40], [850, 1171], [50, 1171]]
    cropped = crop_to_page(photograph(page, corners, 900, 1211), np.float32(corners))

    finder = SkewFinder(SkewFinderOption(max_angle=5))
    turned = finder.process(ImageBuffer(cropped, ImageType.COLOR))

    assert abs(turned.meta["skew"]) == pytest.approx(4.8, abs=0.2)
    red = (turned.buffer[..., 2] > 150) & (turned.buffer[..., 1] < 100)
    assert red.sum() == pytest.approx(4 * 40 * 40, rel=0.01)


def with_block(top: int, bottom: int) -> np.ndarray:
    """A page of text with white text on a black block between these rows."""
    page = text_page(900, 1200)
    page[top:bottom, 150:750] = 20
    for y in range(top + 10, bottom - 10, 30):
        for x in range(170, 730, 14):
            page[y : y + 10, x : x + 7] = 235
    return page


@pytest.mark.parametrize(
    "page",
    [255 - text_page(900, 1200), with_block(500, 700), with_block(700, 1200)],
    ids=["whole page", "block", "block up to the edge"],
)
def test_page_with_a_dark_area_is_reported(page):
    assert has_dark_area(page)


@pytest.mark.parametrize(
    "page",
    [
        text_page(900, 1200),
        with_block(500, 550),
        cv2.copyMakeBorder(text_page(900, 1200), 60, 60, 60, 60, cv2.BORDER_CONSTANT, value=TABLE),
    ],
    ids=["text", "thin frieze", "dark table around"],
)
def test_text_friezes_and_the_table_are_not_dark_areas(page):
    assert not has_dark_area(page)
