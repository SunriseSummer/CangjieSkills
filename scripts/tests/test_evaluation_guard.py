"""Ensure a stable aggregate cannot hide losses on individual questions."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from verify import compare_predictions


def cases(*ranks):
    return {
        "details": [
            {
                "row": n,
                "negative": x in ("empty", "false"),
                "paths": [] if x == "empty" else ["a"],
                "rank": x if isinstance(x, int) else None,
            }
            for n, x in enumerate(ranks, 1)
        ]
    }


class GuardTests(unittest.TestCase):
    def test_swaps_are_visible(self):
        for old, new in [(1, 3), (4, None), ("empty", "false")]:
            with self.subTest(old=old), self.assertRaisesRegex(ValueError, "rows .*1"):
                compare_predictions("test", cases(old, new), cases(new, old))

    def test_improvements_and_inside_top_five_are_allowed(self):
        compare_predictions("test", cases(None, 3, "false", 1), cases(1, 5, "empty", 1))

    def test_removed_question_is_an_error(self):
        with self.assertRaises(ValueError):
            compare_predictions("test", cases(1, 2), cases(1))
