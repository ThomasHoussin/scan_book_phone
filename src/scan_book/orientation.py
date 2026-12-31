"""Find which way up a photo is, from the direction of its text lines (Apple Vision)."""

from __future__ import annotations

import math
from collections import Counter
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from Vision import VNObservation, VNRequest

# Same rule as the scan_book project: a few strong votes, or the photo is left alone.
MIN_LINES = 3
MIN_AGREEMENT = 0.8
# Enough for Vision to read body text on a double page.
PREVIEW_SIDE = 2400

_UPRIGHT_ROTATION = {
    90: cv2.ROTATE_90_COUNTERCLOCKWISE,
    180: cv2.ROTATE_180,
    270: cv2.ROTATE_90_CLOCKWISE,
}


def run_vision(image: np.ndarray, request: VNRequest) -> list[VNObservation]:
    """Run one Apple Vision request on a reduced copy of the image."""
    import Vision
    from Foundation import NSData

    scale = min(1.0, PREVIEW_SIDE / max(image.shape[:2]))
    preview = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    jpeg = cv2.imencode(".jpg", preview)[1].tobytes()
    data = NSData.dataWithBytes_length_(jpeg, len(jpeg))
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
    ok, error = handler.performRequests_error_([request], None)
    if not ok:
        raise RuntimeError(f"Apple Vision : {error}")
    return list(request.results() or [])


def text_line_angles(image: np.ndarray) -> list[float]:
    """Reading direction of each text line, in degrees clockwise from horizontal."""
    import objc
    import Vision

    height, width = image.shape[:2]
    with objc.autorelease_pool():
        request = Vision.VNRecognizeTextRequest.alloc().init()
        # The fast level reports every line as horizontal, whatever the rotation.
        request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        request.setUsesLanguageCorrection_(False)
        angles = []
        for line in run_vision(image, request):
            start, end = line.topLeft(), line.topRight()
            # Vision coordinates are normalised, with y pointing up.
            dx, dy = (end.x - start.x) * width, (start.y - end.y) * height
            angles.append(math.degrees(math.atan2(dy, dx)))
        return angles


def rotation_consensus(angles: list[float]) -> int | None:
    """Quarter turn (0, 90, 180 or 270) shared by the lines, or None when unsure."""
    if len(angles) < MIN_LINES:
        return None
    votes = Counter(round(angle / 90) % 4 * 90 for angle in angles)
    rotation, count = votes.most_common(1)[0]
    return rotation if count / len(angles) >= MIN_AGREEMENT else None


def turn_upright(image: np.ndarray, rotation: int) -> np.ndarray:
    return cv2.rotate(image, _UPRIGHT_ROTATION[rotation])
