"""Crop a photo to the sheet of paper, found by its edges (Apple Vision)."""

from __future__ import annotations

import cv2
import numpy as np

from scan_book.orientation import run_vision

# Vision gives 0.94 and more when the edges are visible, 0.55 and less when it guesses.
MIN_CONFIDENCE = 0.8
# A frame printed on the page can be taken for a sheet: cropping to it would lose the text around.
MIN_PHOTO_SHARE = 0.4
# Opposite sides of a page differ little on a photo taken from above. More means a wrong outline.
MAX_SIDE_RATIO = 1.2

# Share of the page height. Aglaïa turns the page inside its image and loses what goes out: the
# white border leaves room for the 5 degrees allowed by the profile.
BORDER = 0.045

# Median brightness of the page, out of 255. On a real book: 95 to 116 for a dark cover, a colour
# plate and white text on black, 177 to 192 for the other pages.
DARK_PAGE = 145


def page_corners(image: np.ndarray) -> np.ndarray | None:
    """Corners of the page in pixels, clockwise from top left, or None when unsure."""
    import Vision

    pages = run_vision(image, Vision.VNDetectDocumentSegmentationRequest.alloc().init())
    if not pages or pages[0].confidence() < MIN_CONFIDENCE:
        return None
    page = pages[0]
    height, width = image.shape[:2]
    # Vision coordinates are normalised, with y pointing up.
    corners = np.float32(
        [
            [corner.x * width, (1 - corner.y) * height]
            for corner in (page.topLeft(), page.topRight(), page.bottomRight(), page.bottomLeft())
        ]
    )
    top, right, bottom, left = _sides(corners)
    if (
        cv2.contourArea(corners) < MIN_PHOTO_SHARE * width * height
        or max(top, bottom) > MAX_SIDE_RATIO * min(top, bottom)
        or max(left, right) > MAX_SIDE_RATIO * min(left, right)
    ):
        return None
    return corners


def crop_to_page(image: np.ndarray, corners: np.ndarray) -> np.ndarray:
    """The page as a rectangle seen from the front, at the scale of the photo, on a white border."""
    top, right, bottom, left = _sides(corners)
    width, height = round((top + bottom) / 2), round((left + right) / 2)
    rectangle = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    transform = cv2.getPerspectiveTransform(corners, rectangle)
    page = cv2.warpPerspective(image, transform, (width, height), flags=cv2.INTER_CUBIC)
    border = round(BORDER * height)
    return cv2.copyMakeBorder(
        page, border, border, border, border, cv2.BORDER_CONSTANT, value=(255, 255, 255)
    )


def is_dark(page: np.ndarray) -> bool:
    """Whether the background of the page is dark, from its centre: the edges can show the table."""
    height, width = page.shape[:2]
    centre = page[height // 10 : -height // 10, width // 10 : -width // 10]
    return float(np.median(cv2.cvtColor(centre, cv2.COLOR_BGR2GRAY))) < DARK_PAGE


def _sides(corners: np.ndarray) -> list[float]:
    """Length of the top, right, bottom and left sides."""
    return [float(np.linalg.norm(corners[(i + 1) % 4] - corners[i])) for i in range(4)]
