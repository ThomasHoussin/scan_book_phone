"""Which way up a photo is: the vote between text lines, then the real Apple Vision."""

import cv2
import numpy as np
import pytest

from scan_book.orientation import rotation_consensus, text_line_angles, turn_upright


@pytest.mark.parametrize(
    ("angles", "rotation"),
    [
        ([1.5, -3.0, 0.0], 0),
        ([88.0, 91.0, 93.5], 90),
        # Upside-down lines come out on both sides of the ±180 seam.
        ([178.0, -179.0, 180.0], 180),
        ([-88.0, -91.0, -90.0], 270),
    ],
)
def test_consensus_gives_the_quarter_turn_shared_by_the_lines(angles, rotation):
    assert rotation_consensus(angles) == rotation


@pytest.mark.parametrize("angles", [[], [90.0, 90.0]])
def test_fewer_than_three_lines_are_not_enough(angles):
    assert rotation_consensus(angles) is None


def test_consensus_needs_80_percent_agreement():
    assert rotation_consensus([90.0] * 4 + [0.0]) == 90
    assert rotation_consensus([90.0] * 3 + [0.0]) is None


@pytest.fixture(scope="module")
def text_page() -> np.ndarray:
    page = np.full((900, 1200, 3), 255, np.uint8)
    lines = [
        "The river was quiet that morning",
        "and nobody had crossed the bridge",
        "since the lamps were put out.",
        "She closed the book and waited",
        "for the first boat to arrive.",
    ]
    for row, line in enumerate(lines):
        origin = (80, 180 + 130 * row)
        cv2.putText(page, line, origin, cv2.FONT_HERSHEY_COMPLEX, 1.6, (0, 0, 0), 3, cv2.LINE_AA)
    return page


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_vision_detects_a_turned_page_and_it_is_put_back_upright(text_page, rotation):
    # np.rot90 turns counter-clockwise; the rotation is the clockwise turn of the text.
    photo = np.rot90(text_page, -rotation // 90).copy()

    detected = rotation_consensus(text_line_angles(photo))

    assert detected == rotation
    if rotation:
        assert np.array_equal(turn_upright(photo, detected), text_page)
