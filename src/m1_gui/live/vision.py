"""Rectified ZED RGB/XYZ capture and marker-board geometry. Distances in metres."""

import base64
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))
from calibration.workspace import fit, pixel_to_plane
from calibration.markers import detect

BOARD = json.loads((ROOT / "config/calibration/robot_station_v05.json").read_text())


def camera_frames():
    import pyzed.sl as sl

    camera = sl.Camera()
    init = sl.InitParameters()
    init.camera_resolution = sl.RESOLUTION.HD1080
    init.coordinate_units = sl.UNIT.METER
    init.coordinate_system = sl.COORDINATE_SYSTEM.IMAGE
    init.depth_mode = sl.DEPTH_MODE.NEURAL_LIGHT
    init.depth_stabilization = 0
    err = camera.open(init)
    if err != sl.ERROR_CODE.SUCCESS:
        raise ValueError(f"ZED 열기 실패 · {err}")
    try:
        rgb, xyz = sl.Mat(), sl.Mat()
        info = camera.get_camera_information()
        lens = info.camera_configuration.calibration_parameters.left_cam
        k = [[lens.fx, 0, lens.cx], [0, lens.fy, lens.cy], [0, 0, 1]]
        for i in range(8):
            if camera.grab() != sl.ERROR_CODE.SUCCESS:
                raise ValueError("ZED 초기 프레임 읽기 실패")
        while True:
            if camera.grab() != sl.ERROR_CODE.SUCCESS:
                raise ValueError("ZED 실시간 프레임 읽기 실패")
            if (camera.retrieve_image(rgb, sl.VIEW.LEFT) != sl.ERROR_CODE.SUCCESS
                    or camera.retrieve_measure(xyz, sl.MEASURE.XYZ) != sl.ERROR_CODE.SUCCESS):
                raise ValueError("동기 RGB·점군 읽기 실패")
            yield (
                rgb.get_data()[:, :, :3].copy(), xyz.get_data()[::8, ::8, :3].copy(),
                k, info.serial_number, camera.get_timestamp(sl.TIME_REFERENCE.IMAGE).get_nanoseconds(),
            )
    finally:
        camera.close()


def register(settings):
    """Rigid registration using the three measured marker centres in robot_base."""
    measured = np.asarray(settings["centres_mm"], dtype=float)
    height = float(settings["surface_mm"])
    if (
        measured.shape != (3, 3)
        or not np.isfinite(measured).all()
        or not np.isfinite(height)
    ):
        raise ValueError("ID 0·1·2 중심의 XYZ와 윗면 높이가 필요함")
    model = np.array([BOARD["marker_centers_board_m"][str(i)] + [0] for i in range(3)])
    measured = measured / 1000
    u, _, vt = np.linalg.svd((model - model.mean(0)).T @ (measured - measured.mean(0)))
    sign = np.linalg.det(vt.T @ u.T)
    rot = vt.T @ np.diag([1, 1, sign]) @ u.T
    translation = measured.mean(0) - rot @ model.mean(0)
    rms = float(
        np.sqrt(np.mean(np.sum((model @ rot.T + translation - measured) ** 2, axis=1)))
    )
    if rms > BOARD["quality"]["verification_max_m"]:
        raise ValueError(f"마커 기준점 치수 불일치 · 강체 정합 RMS {1000 * rms:.2f} mm")
    return rot, translation, height / 1000, rms * 1000


def detect_candy(image, xyz, k, cal):
    """Locate a single candy-sized, round amber silhouette with measured stereo depth."""
    small = cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    mask = cv2.inRange(cv2.cvtColor(small, cv2.COLOR_BGR2HSV), (6, 40, 35), (45, 255, 255))
    outlines, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in outlines:
        area = cv2.contourArea(contour)
        if area < 100 or len(contour) < 5:
            continue
        (cx, cy), axes, angle = cv2.fitEllipse(contour)
        ellipse_area = np.pi * axes[0] * axes[1] / 4
        if min(axes) < 0.4 * max(axes) or not 0.85 * ellipse_area < area < 1.1 * ellipse_area:
            continue
        if cv2.pointPolygonTest(contour, (cx, cy), False) <= 0:
            continue
        u, v = 2 * cx, 2 * cy
        x, y = round(u / 8), round(v / 8)
        patch = xyz[max(0, y-1):y+2, max(0, x-1):x+2].reshape(-1, 3)
        depth = patch[np.isfinite(patch).all(axis=1), 2]
        if len(depth) < 3:
            continue
        z = float(np.median(depth))
        diameter = 2 * max(axes) * z / k[0][0]
        if not 0.04 <= diameter <= 0.105:
            continue
        point = np.array([(u-k[0][2])*z/k[0][0], (v-k[1][2])*z/k[1][1], z])
        board_mm = None
        if cal:
            t = np.array(cal["T_camera_board"])
            bx, by, bz = (point - t[:3, 3]) @ t[:3, :3]
            if abs(bx) > .13 or abs(by) > .12 or abs(bz) > .10:
                continue
            board_mm = np.round(np.array([bx, by, bz]) * 1000, 1).tolist()
        candidates.append(dict(uv=[u, v], axes_px=[2 * a for a in axes], angle_deg=angle, camera_mm=(point * 1000).round(1).tolist(), board_mm=board_mm))
    return candidates[0] if len(candidates) == 1 else None


def circle_preview(image, candy):
    """Fit the observed inner groove in RGB pixel coordinates on a frozen frame."""
    if not candy:
        raise ValueError("달고나 후보 미검출")
    center = np.asarray(candy["uv"])
    angle = np.deg2rad(candy["angle_deg"])
    rotation = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    phase = np.arange(120) * (2 * np.pi / 120)
    directions = np.column_stack((np.cos(phase), np.sin(phase)))
    rays = (directions * np.array(candy["axes_px"]) / 2) @ rotation.T
    radii = np.arange(.30, .94, .005)
    pixels = (center + rays[:, None, :] * radii[None, :, None]).astype(np.float32)
    gray = cv2.GaussianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    strip = cv2.remap(gray, pixels[..., 0], pixels[..., 1], cv2.INTER_LINEAR).astype(float)
    # Two-sided contrast suppresses the lighting gradient across the candy.
    contrast = (strip[:, :-16] + strip[:, 16:]) / 2 - strip[:, 8:-8]
    radii = radii[8:-8]
    anchor = radii[np.argmax(np.median(contrast, axis=0))]
    indices = np.flatnonzero(abs(radii - anchor) < .24)
    best = indices[np.argmax(contrast[:, indices], axis=1)]
    observed = center + rays * radii[best, None]
    supported = contrast[np.arange(len(best)), best] >= 3
    error = "원형 홈을 충분히 확인할 수 없음 · 조명과 초점 확인 필요"
    if supported.sum() < 75:
        raise ValueError(error)
    # Discard texture that does not follow the fitted groove in all quadrants.
    for _ in range(2):
        (cx, cy), axes, degrees = cv2.fitEllipse(observed[supported].astype(np.float32))
        theta = np.deg2rad(degrees)
        basis = np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])
        half = np.array(axes) / 2
        if min(half) <= 0:
            raise ValueError(error)
        residual = abs(np.linalg.norm((observed - [cx, cy]) @ basis / half, axis=1) - 1)
        supported &= residual < .06
        if min(np.count_nonzero(q) for q in np.split(supported, 4)) < 16:
            raise ValueError(error)
    ellipse = [cx, cy] + (directions * half) @ basis.T
    return np.vstack([ellipse, ellipse[0]]).round(2).tolist()


def analyse(image, xyz, k, serial, stamp):
    h, w = image.shape[:2]
    found = {}
    cal = None
    try:
        found = detect(image, BOARD["dictionary"])
        cal = fit(
            image, BOARD, {"resolution": [w, h], "K": k}, detected_markers=found
        )
        status = "보드 인식 완료"
    except ValueError as exc:
        status = str(exc)
    _, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 92])
    cloud, colours = xyz.reshape(-1, 3), image[::8, ::8, ::-1].reshape(-1, 3)
    valid = np.isfinite(cloud).all(axis=1)
    cloud, colours = cloud[valid], colours[valid]
    if cal:
        transform = np.array(cal["T_camera_board"])
        cloud = (cloud - transform[:3, 3]) @ transform[:3, :3]
        keep = (
            (np.abs(cloud[:, 0]) < 0.145)
            & (np.abs(cloud[:, 1]) < 0.135)
            & (np.abs(cloud[:, 2]) < 0.12)
        )
        cloud, colours = cloud[keep], colours[keep]
    # Fit an unregistered camera cloud to the viewer without including far outliers.
    view = None
    if not cal and len(cloud):
        low, high = np.quantile(cloud * 1000, [0.05, 0.95], axis=0)
        view = dict(
            center=((low + high) / 2).tolist(), span=max(100.0, float(max(high - low)))
        )
    public = dict(
        camera_view=view,
        candy=detect_candy(image, xyz, k, cal),
        image="data:image/jpeg;base64," + base64.b64encode(encoded).decode(),
        markers={str(i): p.tolist() for i, p in found.items()},
        status=status,
        serial=serial,
        timestamp_ns=str(stamp),
        width=w,
        height=h,
        registered=cal is not None,
        error=cal["reprojection_rmse_px"] if cal else None,
        cloud=np.column_stack([cloud * 1000, colours]).round(1).tolist(),
    )
    return dict(image=image, calibration=cal, public=public, captured=time.monotonic())


def groove(image, cal, height, shape):
    """Trace an observed closed groove inside the candy silhouette."""
    transform = np.array(cal["T_camera_board"])
    board = np.float32([[-0.12, 0.11], [0.12, 0.11], [0.12, -0.11], [-0.12, -0.11]])
    camera = np.c_[board, np.full(4, height)] @ transform[:3, :3].T + transform[:3, 3]
    projected = camera @ np.array(cal["K"]).T
    uv = np.float32(projected[:, :2] / projected[:, 2, None])
    rect = np.float32([[0, 0], [960, 0], [960, 880], [0, 880]])
    warp = cv2.getPerspectiveTransform(uv, rect)
    top = cv2.warpPerspective(image, warp, (960, 880))
    hsv = cv2.cvtColor(top, cv2.COLOR_BGR2HSV)
    candy = cv2.inRange(hsv, (6, 40, 35), (45, 255, 255))
    outlines, _ = cv2.findContours(candy, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not outlines:
        raise ValueError("달고나 영역 미검출")
    outline = max(outlines, key=cv2.contourArea)
    mask = np.zeros_like(candy)
    cv2.drawContours(mask, [outline], -1, 255, -1)
    interior = cv2.erode(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (27, 27)))
    gray = cv2.cvtColor(top, cv2.COLOR_BGR2GRAY)
    # A black-hat isolates the recessed dark stroke from gradual lighting changes.
    stroke = cv2.morphologyEx(
        cv2.GaussianBlur(gray, (3, 3), 0),
        cv2.MORPH_BLACKHAT,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)),
    )
    _, binary = cv2.threshold(stroke, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    binary = cv2.morphologyEx(
        binary & interior, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)
    )
    loops, tree = cv2.findContours(binary, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    candidates = []
    for i, inner in enumerate(loops):
        parent = tree[0, i, 3]
        if parent < 0 or cv2.contourArea(inner) < cv2.contourArea(outline) * 0.08:
            continue
        hull = loops[parent]
        if cv2.contourArea(hull) > cv2.contourArea(inner) * 1.6:
            continue
        approx = cv2.approxPolyDP(inner, 0.035 * cv2.arcLength(inner, True), True)
        circularity = (
            4 * np.pi * cv2.contourArea(inner) / cv2.arcLength(inner, True) ** 2
        )
        if (shape == "triangle" and len(approx) == 3) or (
            shape == "circle" and len(approx) > 3 and circularity > 0.68
        ):
            candidates.append((cv2.contourArea(inner), inner, hull))
    if not candidates:
        raise ValueError("선택한 도형의 닫힌 홈 미검출 · 배치와 조명 확인")
    _, inner, outer = max(candidates, key=lambda item: item[0])
    inside = inner[:, 0, :].astype(float)
    outside = outer[:, 0, :].astype(float)
    mid = np.array(
        [
            (q + outside[np.argmin(np.sum((outside - q) ** 2, axis=1))]) / 2
            for q in inside
        ]
    )
    mid = sum(np.roll(mid, k, axis=0) for k in range(-2, 3)) / 5
    mid = np.roll(mid, -np.lexsort((mid[:, 0], mid[:, 1]))[0], axis=0)
    closed = np.vstack([mid, mid[0]])
    arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(closed, axis=0), axis=1))]
    steps = np.linspace(0, arc[-1], 121)
    samples = np.column_stack([np.interp(steps, arc, closed[:, i]) for i in range(2)])
    pixels = cv2.perspectiveTransform(samples[:, None, :], np.linalg.inv(warp))[:, 0, :]
    return pixels, pixel_to_plane(pixels, cal, height)
