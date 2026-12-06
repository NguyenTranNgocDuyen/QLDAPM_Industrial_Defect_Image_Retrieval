"""Small geometric regression checks for bbox/quad metrics."""
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

import numpy as np

from eval_bbox_vs_quad import (
    bbox_from_quad,
    coverage_fraction,
    excess_fraction,
    iou,
    warn_if_small_sample,
)


class MetricsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(
            prefix="eval-metrics-", dir="outputs/keyboard-training/_test_tmp"
        )

    def test_exact_enclosing_box(self):
        quad = np.array([[10, 10], [30, 10], [30, 30], [10, 30]])
        box = bbox_from_quad(quad)
        self.assertEqual(iou(box, box), 1)
        self.assertAlmostEqual(excess_fraction(box, quad, (50, 50, 3)), 0, delta=.01)
        self.assertAlmostEqual(coverage_fraction(box, quad, (50, 50, 3)), 1, delta=.01)

    def test_box_twice_width(self):
        quad = np.array([[10, 10], [30, 10], [30, 30], [10, 30]])
        box = np.array([10, 10, 50, 30])
        self.assertAlmostEqual(iou(box, bbox_from_quad(quad)), .5)
        self.assertAlmostEqual(excess_fraction(box, quad, (60, 60, 3)), .5, delta=.02)
        self.assertAlmostEqual(coverage_fraction(box, quad, (60, 60, 3)), 1, delta=.02)

    def test_small_sample_warning_threshold(self):
        output = StringIO()
        with redirect_stdout(output):
            warn_if_small_sample(1)
        self.assertEqual(
            output.getvalue().strip(),
            "CANH BAO: chi co n=1 anh; khong du de ket luan H1/H2/H3",
        )

        output = StringIO()
        with redirect_stdout(output):
            warn_if_small_sample(10)
        self.assertEqual(output.getvalue(), "")


if __name__ == "__main__":
    # Honor the requested temporary location without touching pre-existing contents.
    with tempfile.TemporaryDirectory(prefix="eval-metrics-", dir="outputs/keyboard-training/_test_tmp"):
        unittest.main()
