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
# Thickness of a dark block, as a share of the page height. On a real book, the black and white
# conversion lost words in blocks of 8 % and more; lines of text and thin friezes are below.
DARK_BLOCK = 0.075
# Height of the page when looking for blocks: a blur of 7 pixels, 5 mm on A4, then erases the text.
BLOCK_SCALE = 400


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


def has_dark_area(page: np.ndarray) -> bool:
    """Whether the page is dark, or holds a dark block such as white text on black or a drawing.

    Only the centre is read: the edges can show the table or a finger.
    """
    grey = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)
    width = round(grey.shape[1] * BLOCK_SCALE / grey.shape[0])
    grey = cv2.resize(grey, (width, BLOCK_SCALE), interpolation=cv2.INTER_AREA)
    centre = grey[BLOCK_SCALE // 10 : -BLOCK_SCALE // 10, width // 10 : -width // 10]
    if np.median(centre) < DARK_PAGE:
        return True
    paper = np.percentile(centre, 80)
    dark = (cv2.medianBlur(centre, 7) < paper / 2).astype(np.uint8)
    # A light frame, so that a block touching the edge is measured whole.
    dark = cv2.copyMakeBorder(dark, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    thickness = 2 * cv2.distanceTransform(dark, cv2.DIST_C, 3).max()
    return bool(thickness >= DARK_BLOCK * BLOCK_SCALE)


def _sides(corners: np.ndarray) -> list[float]:
    """Length of the top, right, bottom and left sides."""
    return [float(np.linalg.norm(corners[(i + 1) % 4] - corners[i])) for i in range(4)]
