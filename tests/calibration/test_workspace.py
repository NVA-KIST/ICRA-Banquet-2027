"""Regression checks using actual Isaac RGB and independently registered targets."""
import copy
import json
from pathlib import Path
import sys
import unittest

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from calibration.workspace import CalibrationError, assess_view, fit, pixel_to_plane, require_current
from calibration.validation import guard_checks, verify


class WorkspaceImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = json.loads((ROOT / 'config/calibration/robot_station_v05.json').read_text())
        asset = ROOT / cls.config['asset_dir']
        output = ROOT / cls.config['output_dir']
        cls.image = cv2.imread(str(output / 'measurements/global.png'))
        cls.shifted = cv2.imread(str(output / 'measurements/global_shifted.png'))
        if cls.image is None or cls.shifted is None:
            raise unittest.SkipTest('Run capture first to generate the real Isaac RGB fixture')
        cls.intrinsics = json.loads((asset / 'intrinsics.json').read_text())[cls.config['global_camera']]
        cls.height = json.loads((asset / 'registered_frames.json').read_text())['verification_plane_height_m']
        cls.calibration = fit(cls.image, cls.config, cls.intrinsics)

    def test_independent_targets_on_raised_plane(self):
        result = verify(self.image, self.calibration, self.config, self.height)
        self.assertTrue(result['passed'], result)
        self.assertTrue(set(result['independent_marker_ids']).isdisjoint(self.calibration['marker_ids']))
        # A tabletop-only homography would miss this elevated target plane.
        pixels = [r['image_center_px'] for r in result['points']]
        wrong = pixel_to_plane(pixels, self.calibration, height=0.)
        expected = np.array([r['registered_board_xy_m'] for r in result['points']])
        self.assertGreater(np.linalg.norm(wrong[:, :2] - expected, axis=1).max(), .002)

    def test_changed_camera_requires_recalibration(self):
        self.assertTrue(assess_view(self.image, self.calibration, self.config)['passed'])
        with self.assertRaisesRegex(CalibrationError, 'view changed'):
            assess_view(self.shifted, self.calibration, self.config)
        recalibrated = fit(self.shifted, self.config, self.intrinsics)
        self.assertTrue(verify(self.shifted, recalibrated, self.config, self.height)['passed'])

    def test_missing_marker_resolution_and_age_fail_closed(self):
        self.assertTrue(all(r['rejected'] for r in guard_checks(self.image, self.calibration, self.config, self.intrinsics)))
        with self.assertRaises(CalibrationError):
            fit(None, self.config, self.intrinsics)
        invalid = dict(self.calibration, valid=False)
        with self.assertRaises(CalibrationError):
            require_current(invalid, self.config, self.intrinsics['resolution'])

    def test_wrong_marker_id_and_bad_layout_are_rejected(self):
        config = copy.deepcopy(self.config)
        config['quality']['required_marker_ids'] = [0, 1, 2, 49]
        with self.assertRaisesRegex(CalibrationError, 'Missing'):
            fit(self.image, config, self.intrinsics)
        config = copy.deepcopy(self.config)
        config['marker_centers_board_m']['0'][0] += .025
        with self.assertRaises(CalibrationError):
            fit(self.image, config, self.intrinsics)


if __name__ == '__main__':
    unittest.main()
