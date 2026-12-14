"""Extract a real-camera groove path directly from synchronized ROS 2 bag samples."""
import csv
import hashlib
import json
import sys
from pathlib import Path

import cv2
import numpy as np

from evaluate import thin, sample_curve

ROOT = Path(__file__).resolve().parents[1]


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n')


def read_samples(capture, store):
    """Read actual serialized messages, and independently compare with image/NPY exports."""
    from rosbags.rosbag2 import Reader

    manifest = json.loads((capture / 'manifest.json').read_text())
    if manifest['status'] != 'complete':
        raise ValueError('Capture is not complete')
    stems = {f['timestamp_ns']: f['stem'] for f in manifest['frames']}
    samples, counts = {}, {}
    checked = 0
    with Reader(capture / 'rosbag2') as reader:
        for conn, stamp, raw in reader.messages():
            msg = store.deserialize_cdr(raw, conn.msgtype)
            assert msg.header.stamp.sec * 10**9 + msg.header.stamp.nanosec == stamp
            assert stamp in stems
            counts[conn.topic] = counts.get(conn.topic, 0) + 1
            sample = samples.setdefault(stamp, {'timestamp_ns': stamp, 'stem': stems[stamp]})
            if conn.msgtype == 'sensor_msgs/msg/CameraInfo':
                side = 'left' if '/left/' in conn.topic else 'right'
                sample[side + '_info'] = msg
                continue
            assert conn.msgtype == 'sensor_msgs/msg/Image' and msg.is_bigendian == 0
            key = ('left' if '/left/' in conn.topic else 'right' if '/right/' in conn.topic
                   else 'confidence' if conn.topic.endswith('confidence') else 'depth')
            if key in ['left', 'right']:
                assert msg.encoding == 'bgr8' and msg.step == msg.width * 3
                array = msg.data.reshape(msg.height, msg.width, 3).copy()
                exported = cv2.imread(str(capture / key / (stems[stamp] + '.png')))
            else:
                assert msg.encoding == '32FC1' and msg.step == msg.width * 4
                array = msg.data.view('<f4').reshape(msg.height, msg.width).copy()
                exported = np.load(capture / key / (stems[stamp] + '.npy'))
            assert np.array_equal(array, exported, equal_nan=True), f'Export mismatch: {key}'
            sample[key] = array
            checked += 1
    required = {'left', 'right', 'depth', 'confidence', 'left_info', 'right_info'}
    assert len(samples) == 3 and all(required <= s.keys() for s in samples.values())
    assert len(counts) == 6 and set(counts.values()) == {3}
    return [samples[t] for t in sorted(samples)], dict(topic_counts=counts, messages=18,
                                                        identical_array_exports=checked)


def extract(image, cfg):
    x0, y0, x1, y1 = cfg['search_roi_xyxy']
    crop = image[y0:y1, x0:x1]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    candy = cv2.inRange(hsv, np.array(cfg['hsv_lower']), np.array(cfg['hsv_upper']))
    contours, _ = cv2.findContours(candy, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        raise ValueError('No candy in configured search ROI')
    outline = max(contours, key=cv2.contourArea)
    candy[:] = 0
    cv2.drawContours(candy, [outline], -1, 255, -1)
    k = 2 * cfg['rim_exclusion_px'] + 1
    interior = cv2.erode(candy, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))) > 0
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (0, 0), cfg['blur_sigma_px'])
    k = cfg['blackhat_size_px']
    response = cv2.morphologyEx(blurred, cv2.MORPH_BLACKHAT,
                              cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    raw_mask = ((response > cfg['blackhat_threshold']) & interior).astype('uint8') * 255
    k = cfg['closing_size_px']
    mask = cv2.morphologyEx(raw_mask, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if count < 2:
        raise ValueError('No groove candidate')
    mask = (labels == 1 + np.argmax(stats[1:, cv2.CC_STAT_AREA])).astype('uint8')
    skeleton = thin(mask)
    for _ in range(500):
        degree = cv2.filter2D(skeleton, -1, np.ones((3, 3), np.uint8)) - skeleton
        leaves = (skeleton > 0) & (degree <= 1)
        if not leaves.any():
            break
        skeleton[leaves] = 0
    contours, hierarchy = cv2.findContours(skeleton * 255, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    holes = [c for i, c in enumerate(contours) if hierarchy[0, i, 3] >= 0] if hierarchy is not None else []
    if not holes or max(cv2.contourArea(c) for c in holes) < cfg['minimum_loop_area_px2']:
        raise ValueError('No substantial observed closed groove; do not invent a missing connection')
    # Union substantial observed faces: retain canopy and handle while removing
    # tiny attached texture cycles. A 3-pixel closing removes internal cross-links.
    # This is topology cleanup of observed image evidence, not template fitting.
    faces = [c for c in holes if cv2.contourArea(c) >= cfg['minimum_face_area_px2']]
    region = np.zeros_like(skeleton)
    cv2.drawContours(region, faces, -1, 255, -1)
    region = cv2.morphologyEx(region, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    exterior, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if len(exterior) != 1:
        raise ValueError('Observed groove faces are disconnected; no long-gap bridging allowed')
    contour = max(exterior, key=cv2.contourArea)[:, 0, :].astype(float)
    half = cfg['smoothing_window_samples'] // 2
    smooth = sum(np.roll(contour, j, axis=0) for j in range(-half, half + 1)) / (2 * half + 1)
    # Deterministic start at the topmost location and clockwise image traversal.
    if cv2.contourArea(smooth.astype('float32'), oriented=True) < 0:
        smooth = smooth[::-1]
    smooth = np.roll(smooth, -np.lexsort((smooth[:, 0], smooth[:, 1]))[0], axis=0)
    smooth = np.vstack([smooth, smooth[0]]) + [x0, y0]
    moments = cv2.moments(outline)
    center = [x0 + moments['m10'] / moments['m00'], y0 + moments['m01'] / moments['m00']]
    return smooth, dict(crop=crop, candy=candy, interior=interior, mask=mask,
                        skeleton=skeleton, response=response, raw_mask=raw_mask,
                        center=center, crop_origin=[x0, y0],
                        retained_face_areas_px2=[float(cv2.contourArea(c)) for c in faces],
                        introduced_closing_pixels=int(((mask > 0) & (raw_mask == 0)).sum()))


def interpolate(array, pixels):
    return cv2.remap(array.astype('float32'), pixels[:, 0].astype('float32')[None],
                     pixels[:, 1].astype('float32')[None], cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_CONSTANT, borderValue=float('nan')).ravel()


def project(pixels, depth, K):
    z = interpolate(depth, pixels)
    if not (np.isfinite(z) & (z > 0)).all():
        raise ValueError('Path contains invalid depth; no gap filling is performed')
    return np.column_stack([(pixels[:, 0] - K[0, 2]) * z / K[0, 0],
                            (pixels[:, 1] - K[1, 2]) * z / K[1, 1], z])


def export_csv(path, pixels, xyz, confidence):
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(xyz, axis=0), axis=1))]
    with path.open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['index', 'u_px', 'v_px', 'x_m', 'y_m', 'z_m', 'arc_length_m',
                         'zed_confidence_lower_is_better'])
        for i in range(len(xyz)):
            writer.writerow([i, *pixels[i], *xyz[i], s[i], float(confidence[i])])


def write_path_bag(path, xyz, stamp, frame, store):
    from rosbags.rosbag2 import Reader, Writer

    T = store.types
    header = T['std_msgs/msg/Header'](T['builtin_interfaces/msg/Time'](stamp // 10**9, stamp % 10**9), frame)
    poses = [T['geometry_msgs/msg/PoseStamped'](header, T['geometry_msgs/msg/Pose'](
        T['geometry_msgs/msg/Point'](*map(float, p)),
        T['geometry_msgs/msg/Quaternion'](0., 0., 0., 1.))) for p in xyz]
    msg = T['nav_msgs/msg/Path'](header, poses)
    with Writer(path, version=9) as writer:
        conn = writer.add_connection('/dalgona/groove_path', msg.__msgtype__, typestore=store)
        writer.write(conn, stamp, store.serialize_cdr(msg, msg.__msgtype__))
    with Reader(path) as reader:
        messages = list(reader.messages())
        assert len(messages) == 1
        conn, _, data = messages[0]
        restored = store.deserialize_cdr(data, conn.msgtype)
        recovered = [[p.pose.position.x, p.pose.position.y, p.pose.position.z] for p in restored.poses]
        assert np.array_equal(recovered, xyz)


def make_report_plot(out, samples, results, cfg):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    ref = cfg['reference_frame_index']
    sample = samples[ref]
    pixels, xyz, metrics, detail = results[ref]
    x0, y0, x1, y1 = cfg['search_roi_xyxy']
    depth = sample['depth'][y0:y1, x0:x1]
    yy, xx = np.indices(depth.shape)
    valid = detail['interior'] & np.isfinite(depth)
    # Remove the large-scale plane only for a diagnostic display, not for XYZ output.
    away_from_groove = cv2.dilate(detail['mask'], np.ones((7, 7), np.uint8)) == 0
    plane_roi = valid & away_from_groove
    A = np.column_stack([xx[plane_roi], yy[plane_roi], np.ones(plane_roi.sum())])
    z = depth[plane_roi]
    coef = np.linalg.lstsq(A, z, rcond=None)[0]
    for _ in range(3):
        residual = z - A @ coef
        keep = abs(residual - np.median(residual)) < max(0.0001, 3 * np.median(abs(residual - np.median(residual))))
        coef = np.linalg.lstsq(A[keep], z[keep], rcond=None)[0]
    residual_mm = (depth - (coef[0] * xx + coef[1] * yy + coef[2])) * 1000
    groove = valid & (detail['mask'] > 0)
    nearby = valid & away_from_groove & (cv2.dilate(detail['mask'], np.ones((17, 17), np.uint8)) > 0)
    diagnostic = dict(groove_depth_independently_verified=False,
        groove_minus_nearby_median_depth_residual_mm=float(np.median(residual_mm[groove]) - np.median(residual_mm[nearby])),
        nearby_residual_p5_p95_mm=np.percentile(residual_mm[nearby], [5, 95]).tolist(),
        warning='Plane residual is a diagnostic, not calibrated physical groove depth; XYZ uses unmodified SDK depth.')
    write_json(out / 'depth_diagnostic.json', diagnostic)
    np.save(out / 'depth_plane_residual_mm.npy', np.where(valid, residual_mm, np.nan))
    fig = plt.figure(figsize=(15, 9), layout='constrained')
    ax = fig.add_subplot(231)
    ax.imshow(cv2.cvtColor(detail['crop'], cv2.COLOR_BGR2RGB))
    ax.set_title('Captured left image (2K crop)')
    ax.axis('off')
    ax = fig.add_subplot(232)
    ax.imshow(cv2.cvtColor(detail['crop'], cv2.COLOR_BGR2RGB))
    ax.plot(pixels[:, 0] - x0, pixels[:, 1] - y0, color='#00ff44', linewidth=1.3)
    ax.scatter(pixels[0, 0] - x0, pixels[0, 1] - y0, color='red', s=20)
    ax.set_title(f'Image-derived closed path | {len(xyz)} points')
    ax.axis('off')
    ax = fig.add_subplot(233)
    heat = ax.imshow(np.where(valid, residual_mm, np.nan), cmap='coolwarm', vmin=-1, vmax=1)
    ax.set_title('Depth minus fitted surface plane (mm)\nDiagnostic only; not groove-bottom truth', fontsize=10)
    ax.axis('off')
    fig.colorbar(heat, ax=ax, shrink=.7)
    ax = fig.add_subplot(234)
    for i, (uv, points, _, _) in enumerate(results):
        ax.plot(points[:, 0] * 1000, points[:, 1] * 1000, linewidth=1, label=f'Frame {i + 1}')
    ax.set_aspect('equal'); ax.invert_yaxis()
    ax.set_xlabel('Camera X (mm)'); ax.set_ylabel('Camera Y (mm, down)')
    ax.set_title('Independent extraction from 3 captures')
    ax.legend(fontsize=8); ax.grid(alpha=.2)
    ax = fig.add_subplot(235)
    for i, (_, points, _, _) in enumerate(results):
        distance = np.r_[0, np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))] * 1000
        ax.plot(distance, points[:, 2] * 1000, label=f'Frame {i + 1}', linewidth=1)
    ax.set_xlabel('Distance along path (mm)'); ax.set_ylabel('Measured camera Z (mm)')
    ax.set_title('SDK depth sampled along each image path')
    ax.grid(alpha=.2)
    ax = fig.add_subplot(236, projection='3d')
    ax.plot(*xyz.T * 1000, color='#167d62', linewidth=1.4)
    ax.set_xlabel('X (mm)'); ax.set_ylabel('Y (mm)'); ax.set_zlabel('Z (mm)')
    from matplotlib.ticker import MaxNLocator
    ax.zaxis.set_major_locator(MaxNLocator(3))
    ax.tick_params(labelsize=8)
    ax.set_box_aspect((1, 1, .4)); ax.view_init(elev=35, azim=-65)
    ax.set_title('3D camera-frame candidate\nZ axis magnified; no robot transform', fontsize=10)
    fig.suptitle('ZED 2i | Dalgona groove path | 2026-12-02\nRGB centerline + actual ROS-bag depth; physical groove accuracy remains unverified', fontsize=14)
    fig.savefig(out / 'overview.png', dpi=160)
    plt.close(fig)


def main(config_path):
    from rosbags.typesys import Stores, get_typestore

    cfg = json.loads(Path(config_path).read_text())
    capture, out = ROOT / cfg['capture'], ROOT / cfg['output']
    out.mkdir(parents=True, exist_ok=False)
    store = get_typestore(Stores.ROS2_JAZZY)
    samples, bag_audit = read_samples(capture, store)
    results = []
    for i, sample in enumerate(samples):
        frame_out = out / f'frame_{i:03d}'
        frame_out.mkdir()
        K = sample['left_info'].k.reshape(3, 3)
        curve, details = extract(sample['left'], cfg)
        center = np.array([details['center']])
        median_z = float(interpolate(sample['depth'], center)[0])
        spacing_px = cfg['sample_spacing_mm'] / 1000 * K[0, 0] / median_z
        pixels = sample_curve(curve, spacing_px)
        xyz = project(pixels, sample['depth'], K)
        conf = interpolate(sample['confidence'], pixels)
        export_csv(frame_out / 'path_camera_m.csv', pixels, xyz, conf)
        np.save(frame_out / 'path_camera_m.npy', xyz)
        np.save(frame_out / 'path_pixels.npy', pixels)
        overlay = sample['left'].copy()
        cv2.polylines(overlay, [np.rint(pixels).astype('int32')], True, (0, 255, 0), 1, cv2.LINE_AA)
        cv2.circle(overlay, tuple(np.rint(pixels[0]).astype(int)), 3, (0, 0, 255), -1)
        cv2.imwrite(str(frame_out / 'overlay_full.jpg'), overlay)
        x0, y0, x1, y1 = cfg['search_roi_xyxy']
        cv2.imwrite(str(frame_out / 'overlay_detail.png'), cv2.resize(overlay[y0:y1, x0:x1], None, fx=3, fy=3))
        cv2.imwrite(str(frame_out / 'groove_mask.png'), details['mask'] * 255)
        cv2.imwrite(str(frame_out / 'centerline.png'), details['skeleton'] * 255)
        support_distance = cv2.distanceTransform((details['raw_mask'] == 0).astype('uint8'), cv2.DIST_L2, 5)
        support = interpolate(support_distance, pixels - [x0, y0])
        residual = xyz[:, 2] - np.column_stack([xyz[:, 0], xyz[:, 1], np.ones(len(xyz))]) @ np.linalg.lstsq(
            np.column_stack([xyz[:, 0], xyz[:, 1], np.ones(len(xyz))]), xyz[:, 2], rcond=None)[0]
        report = dict(frame_index=i, timestamp_ns=sample['timestamp_ns'], sample_count=len(xyz),
                      length_mm=float(np.linalg.norm(np.diff(xyz, axis=0), axis=1).sum() * 1000),
                      closed=bool(np.array_equal(xyz[0], xyz[-1])), center_px=details['center'],
                      median_depth_m=float(np.median(xyz[:, 2])), all_depth_valid=True,
                      zed_confidence_p50_p95=np.percentile(conf, [50, 95]).tolist(),
                      image_support_distance_p95_max_px=[float(np.percentile(support, 95)), float(support.max())],
                      local_depth_residual_p5_p95_mm=(np.percentile(residual, [5, 95]) * 1000).tolist(),
                      retained_face_areas_px2=details['retained_face_areas_px2'],
                      introduced_closing_pixels=details['introduced_closing_pixels'])
        write_json(frame_out / 'metrics.json', report)
        results.append((pixels, xyz, report, details))
    ref = cfg['reference_frame_index']
    pixels, xyz, metrics, details = results[ref]
    sample = samples[ref]
    export_csv(out / 'path_camera_m.csv', pixels, xyz, interpolate(sample['confidence'], pixels))
    payload = dict(status='image_guided_3d_path_candidate', frame_id=cfg['frame_id'], units='meters',
                   source_bag=str((capture / 'rosbag2').relative_to(ROOT)),
                   source_timestamp_ns=sample['timestamp_ns'], reference_frame_index=ref,
                   method=cfg['method'], closed=True, points_camera_m=xyz.tolist(),
                   pixels_uv=pixels.tolist(), metrics=metrics,
                   tool_orientation_available=False, robot_transform_available=False,
                   groove_bottom_accuracy_verified=False,
                   limitations=['Image intensity identifies the groove; depth alone did not identify the path.',
                                'ZED estimated depth is sampled directly without assuming a groove depth.',
                                'Morphological closing and small contour smoothing are recorded in config.',
                                'No robot base transform, tool orientation, IK or execution command is provided.',
                                'Path bag uses identity orientations as placeholders, not tool poses.'])
    write_json(out / 'path_camera_m.json', payload)
    write_path_bag(out / 'path_rosbag2', xyz, sample['timestamp_ns'], cfg['frame_id'], store)
    # Repeatability is independent extraction on three frames, not ground-truth accuracy.
    comparisons = []
    for i, (uv, points, report, _) in enumerate(results):
        if i == ref:
            continue
        distances = np.linalg.norm(pixels[:-1, None] - uv[None, :-1], axis=2)
        distances3 = np.linalg.norm(xyz[:-1, None] - points[None, :-1], axis=2) * 1000
        comparisons.append(dict(frame_index=i,
            symmetric_pixel_distance_p95=float(max(np.percentile(distances.min(0), 95), np.percentile(distances.min(1), 95))),
            symmetric_3d_distance_p95_mm=float(max(np.percentile(distances3.min(0), 95), np.percentile(distances3.min(1), 95)))))
    audit = dict(capture=bag_audit, frames=[r[2] for r in results], repeatability=comparisons,
                 path_rosbag_roundtrip_verified=True,
                 source_bag_sha256=hashlib.sha256((capture / 'rosbag2/rosbag2.db3').read_bytes()).hexdigest(),
                 interpretation='Repeatability and image support are not physical accuracy.')
    write_json(out / 'verification.json', audit)
    make_report_plot(out, samples, results, cfg)
    print(json.dumps(audit, indent=2))


if __name__ == '__main__':
    main(sys.argv[1])
