"""Planar registration and camera extrinsics from detected image corners."""

import time

import cv2
import numpy as np

from .markers import detect, corners


class CalibrationError(ValueError):
    pass


def fit(image, config, intrinsics, *, detected_markers=None):
    """Fit the board pose, optionally reusing corners detected in this image."""
    if image is None:
        raise CalibrationError("Camera image is missing or unreadable")

    if list(image.shape[1::-1]) != intrinsics["resolution"]:
        raise CalibrationError("Camera resolution changed")

    found = detected_markers
    if found is None:
        found = detect(image, config["dictionary"])
    required = config["quality"]["required_marker_ids"]
    missing = set(required) - set(found)

    if missing:
        raise CalibrationError(f"Missing workspace markers: {sorted(missing)}")

    obj = []
    pix = []
    for mid in required:
        q = found[mid]
        if (
            np.min(np.linalg.norm(q - np.roll(q, 1, axis=0), axis=1))
            < config["quality"]["min_marker_edge_px"]
        ):
            raise CalibrationError("Marker is too small in image")
        obj.extend(
            corners(config["marker_centers_board_m"][str(mid)], config["marker_size_m"])
        )
        pix.extend(q)

    obj = np.array(obj, dtype=np.float64)
    pix = np.array(pix, dtype=np.float64)
    k = np.array(intrinsics["K"])
    dist = np.array(intrinsics.get("distortion", [0] * 5), dtype=float)

    undist = cv2.undistortPoints(pix[:, None, :], k, dist, P=k).reshape(-1, 2)
    h, mask = cv2.findHomography(undist, obj[:, :2], 0)
    if h is None or not np.isfinite(h).all() or np.linalg.cond(h) > 1e9:
        raise CalibrationError("Degenerate workspace homography")

    ok, rvec, tvec = cv2.solvePnP(obj, pix, k, dist, flags=cv2.SOLVEPNP_ITERATIVE)
    if not ok:
        raise CalibrationError("Camera pose estimation failed")
    rot = cv2.Rodrigues(rvec)[0]
    if np.min((obj @ rot.T + tvec.ravel())[:, 2]) <= 0:
        raise CalibrationError("Board is behind camera")

    projected = cv2.projectPoints(obj, rvec, tvec, k, dist)[0].reshape(-1, 2)
    err = np.linalg.norm(projected - pix, axis=1)
    if np.max(err) > config["quality"]["max_reprojection_px"]:
        raise CalibrationError(f"Reprojection error {np.max(err):.3f} px")

    t = np.eye(4)
    t[:3, :3] = rot
    t[:3, 3] = tvec.ravel()
    return {
        "schema": 1,
        "created_unix_s": time.time(),
        "image_resolution": intrinsics["resolution"],
        "K": k.tolist(),
        "distortion": dist.tolist(),
        "H_undistorted_pixel_to_board_xy": h.tolist(),
        "T_camera_board": t.tolist(),
        "marker_ids": required,
        "reprojection_rmse_px": float(np.sqrt(np.mean(err**2))),
        "reprojection_max_px": float(np.max(err)),
        "correspondences": len(pix),
        "valid": True,
        "setup_assumptions": [
            "Known base-to-board registration",
            "Fixed intrinsics; no unreported crop/zoom",
            "Planar rigid marker layout",
        ],
        "scope": "estimated from RGB pixels; fitting residual is not independent accuracy",
    }


def pixel_to_plane(pixels, calibration, height=0.0):
    """Intersect calibrated camera rays with board Z=height, including parallax."""
    p = np.asarray(pixels, dtype=float).reshape(-1, 1, 2)
    k = np.asarray(calibration["K"])
    d = np.asarray(calibration["distortion"])
    normalized = cv2.undistortPoints(p, k, d).reshape(-1, 2)

    board_camera = np.linalg.inv(np.asarray(calibration["T_camera_board"]))
    origin = board_camera[:3, 3]
    directions = np.c_[normalized, np.ones(len(p))] @ board_camera[:3, :3].T
    if np.any(np.abs(directions[:, 2]) < 1e-8):
        raise CalibrationError("Ray is parallel to plane")

    scale = (height - origin[2]) / directions[:, 2]
    if np.any(scale <= 0):
        raise CalibrationError("Plane is behind the camera")
    return origin + directions * scale[:, None]


def require_current(calibration, config, resolution, now=None):
    if not calibration.get("valid"):
        raise CalibrationError("No valid calibration")
    if list(resolution) != calibration["image_resolution"]:
        raise CalibrationError("Camera resolution mismatch")

    age = (time.time() if now is None else now) - calibration["created_unix_s"]
    if age < 0 or age > config["quality"]["max_calibration_age_s"]:
        raise CalibrationError("Calibration expired; capture again")


def assess_view(image, calibration, config):
    """Reject a changed view before using stored extrinsics; do not refit silently."""

    if image is None:
        raise CalibrationError("Camera image is missing or unreadable")

    if list(image.shape[1::-1]) != calibration["image_resolution"]:
        raise CalibrationError("Camera resolution mismatch")

    found = detect(image, config["dictionary"])
    required = config["quality"]["required_marker_ids"]

    if set(required) - set(found):
        raise CalibrationError("Cannot validate view: workspace marker missing")

    obj = np.concatenate(
        [
            corners(config["marker_centers_board_m"][str(mid)], config["marker_size_m"])
            for mid in required
        ]
    )
    pixels = np.concatenate([found[mid] for mid in required])

    transform = np.asarray(calibration["T_camera_board"])
    k = np.asarray(calibration["K"])
    d = np.asarray(calibration["distortion"])
    expected = cv2.projectPoints(
        obj, cv2.Rodrigues(transform[:3, :3])[0], transform[:3, 3], k, d
    )[0].reshape(-1, 2)
    maximum = float(np.linalg.norm(expected - pixels, axis=1).max())
    if maximum > config["quality"]["max_view_drift_px"]:
        raise CalibrationError(f"Camera view changed ({maximum:.2f} px); recalibrate")
    return {"passed": True, "max_corner_drift_px": maximum}
