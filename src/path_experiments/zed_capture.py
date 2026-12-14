"""Record real ZED stereo video and publish/record stamped ROS 2 measurements."""
import argparse
import csv
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import signal
import time
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    args = parser.parse_args()
    cfg = json.loads(args.config.read_text())
    os.environ['ROS_DOMAIN_ID'] = str(cfg['ros_domain_id'])
    import cv2
    import numpy as np
    import pyzed.sl as sl
    import rclpy
    from rclpy.serialization import serialize_message
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import Image, CameraInfo
    from rosbags.rosbag2 import Writer, CompressionMode, CompressionFormat
    from rosbags.typesys import Stores, get_typestore

    run = datetime.now(ZoneInfo('Asia/Seoul')).strftime('%y%m%d_%H%M%S_%f')
    exp = ROOT/cfg['experiment']
    data = ROOT/cfg.get('data', str(exp/'data'))/run
    output, log = ROOT/cfg['output']/run, exp/'log'/run
    for d in [data, output, log, exp/'config']: d.mkdir(parents=True, exist_ok=True)
    link = exp/'config'/args.config.name
    if not link.exists(): link.symlink_to(os.path.relpath(args.config.resolve(), link.parent))
    (log/'config.json').write_text(json.dumps(cfg, indent=2)+'\n')
    status_path = log/'status.json'
    print('ZED_CAPTURE_RUN', run, flush=True)
    stopping = False
    def stop(*_):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    zed = sl.Camera()
    init = sl.InitParameters()
    init.set_from_serial_number(cfg['camera_serial'])
    init.camera_resolution = getattr(sl.RESOLUTION, cfg['resolution'])
    init.camera_fps = cfg['camera_fps']
    init.coordinate_units = sl.UNIT.METER
    init.depth_mode = getattr(sl.DEPTH_MODE, cfg['depth_mode'])
    init.depth_minimum_distance = cfg['depth_min_m']
    init.depth_maximum_distance = cfg['depth_max_m']
    init.depth_stabilization = 0
    result = zed.open(init)
    if result != sl.ERROR_CODE.SUCCESS: raise RuntimeError(str(result))
    bag = video = node = None
    frame_count = published = errors = 0
    stamps = []
    counts = {}
    reason = 'duration_complete'
    started = None
    try:
        info = zed.get_camera_information()
        calibration = info.camera_configuration.calibration_parameters
        width = info.camera_configuration.resolution.width
        height = info.camera_configuration.resolution.height
        def camera_dict(c):
            return {'fx': c.fx, 'fy': c.fy, 'cx': c.cx, 'cy': c.cy, 'distortion': list(c.disto)}
        metadata = {'camera_serial': info.serial_number, 'camera_model': str(info.camera_model),
                    'sdk_version': sl.Camera.get_sdk_version(), 'width': width, 'height': height,
                    'left': camera_dict(calibration.left_cam), 'right': camera_dict(calibration.right_cam),
                    'baseline_m': calibration.get_camera_baseline(), 'timestamp_source': 'ZED IMAGE timestamp, nanoseconds',
                    'depth_units': 'm', 'scope': cfg['scope'], 'turntable_angle': None,
                    'raw_left': camera_dict(info.camera_configuration.calibration_parameters_raw.left_cam),
                    'raw_right': camera_dict(info.camera_configuration.calibration_parameters_raw.right_cam)}
        (data/'calibration.json').write_text(json.dumps(metadata, indent=2)+'\n')
        mats = {k: sl.Mat() for k in ['left', 'right', 'depth', 'confidence']}
        rt = sl.RuntimeParameters()
        rt.confidence_threshold = cfg['confidence_threshold']
        rt.texture_confidence_threshold = cfg['texture_confidence_threshold']
        for _ in range(25): zed.grab(rt)
        result = zed.enable_recording(sl.RecordingParameters(str(data/'stereo.svo2'), sl.SVO_COMPRESSION_MODE.H265))
        if result != sl.ERROR_CODE.SUCCESS: raise RuntimeError(f'SVO recording: {result}')
        video = cv2.VideoWriter(str(output/'left_video.mp4'), cv2.VideoWriter_fourcc(*'mp4v'), cfg['camera_fps'], (width, height))
        if not video.isOpened(): raise RuntimeError('MP4 writer unavailable')
        rclpy.init()
        node = rclpy.create_node('zed_rotation_capture')
        prefix = cfg['topic_prefix']
        topics = {'left': prefix+'/left/image_rect_color', 'right': prefix+'/right/image_rect_color',
                  'depth': prefix+'/depth/depth_registered', 'confidence': prefix+'/confidence/confidence_map',
                  'left_info': prefix+'/left/camera_info', 'right_info': prefix+'/right/camera_info'}
        publishers = {k: node.create_publisher(CameraInfo if k.endswith('info') else Image, topic, qos_profile_sensor_data) for k, topic in topics.items()}
        bag = Writer(data/'rosbag2', version=9)
        bag.set_compression(CompressionMode.MESSAGE, CompressionFormat.ZSTD)
        bag.open()
        types = get_typestore(Stores.ROS2_JAZZY)
        connections = {k: bag.add_connection(topic, 'sensor_msgs/msg/CameraInfo' if k.endswith('info') else 'sensor_msgs/msg/Image', typestore=types) for k, topic in topics.items()}
        counts = dict.fromkeys(topics.values(), 0)
        started = time.monotonic()
        last_publish = last_status = 0
        title = 'ZED ROTATION RECORDING - 120 seconds'
        cv2.namedWindow(title, cv2.WINDOW_NORMAL); cv2.resizeWindow(title, 1104, 621)
        def status(state):
            value = {'state': state, 'run': run, 'elapsed_seconds': time.monotonic()-started,
                     'video_frames': frame_count, 'published_sets': published, 'grab_errors': errors,
                     'topics': counts, 'data': str(data), 'output': str(output), 'stop_reason': reason}
            pending = status_path.with_suffix('.pending.json')
            pending.write_text(json.dumps(value, indent=2)+'\n'); pending.replace(status_path)
            return value
        print('RECORDING_STARTED', json.dumps(status('recording')), flush=True)
        with (data/'frame_timestamps.csv').open('w') as stream:
            times = csv.writer(stream); times.writerow(['video_frame', 'camera_timestamp_ns', 'ros_published'])
            while not stopping and time.monotonic()-started < cfg['duration_seconds']:
                if zed.grab(rt) != sl.ERROR_CODE.SUCCESS:
                    errors += 1
                    if errors > 100: raise RuntimeError('Repeated camera capture failures')
                    continue
                stamp = zed.get_timestamp(sl.TIME_REFERENCE.IMAGE).get_nanoseconds()
                zed.retrieve_image(mats['left'], sl.VIEW.LEFT)
                left = np.ascontiguousarray(mats['left'].get_data()[:, :, :3])
                if left[::8, ::8].std(axis=(0, 1)).max() < 10: continue
                video.write(left); frame_count += 1; stamps.append(stamp)
                publish = stamp-last_publish >= int(1e9/cfg['publish_hz'])
                if publish:
                    zed.retrieve_image(mats['right'], sl.VIEW.RIGHT)
                    zed.retrieve_measure(mats['depth'], sl.MEASURE.DEPTH)
                    zed.retrieve_measure(mats['confidence'], sl.MEASURE.CONFIDENCE)
                    for k in topics:
                        msg = CameraInfo() if k.endswith('info') else Image()
                        msg.header.stamp.sec, msg.header.stamp.nanosec = divmod(stamp, 1000000000)
                        msg.header.frame_id = 'zed_right_camera_optical_frame' if k.startswith('right') else 'zed_left_camera_optical_frame'
                        msg.width, msg.height = width, height
                        if k.endswith('info'):
                            cam = calibration.right_cam if k.startswith('right') else calibration.left_cam
                            msg.distortion_model = 'plumb_bob'; msg.d = [0.0]*5
                            msg.k = [cam.fx, 0., cam.cx, 0., cam.fy, cam.cy, 0., 0., 1.]
                            msg.r = [1., 0., 0., 0., 1., 0., 0., 0., 1.]
                            tx = -cam.fx*calibration.get_camera_baseline() if k.startswith('right') else 0.
                            msg.p = [cam.fx, 0., cam.cx, tx, 0., cam.fy, cam.cy, 0., 0., 0., 1., 0.]
                        else:
                            arr = left if k == 'left' else mats[k].get_data()
                            if k in ['left', 'right']:
                                arr = np.ascontiguousarray(arr[:, :, :3]); msg.encoding = 'bgr8'; msg.step = width*3
                            else:
                                arr = np.ascontiguousarray(arr, dtype=np.float32); msg.encoding = '32FC1'; msg.step = width*4
                            msg.is_bigendian = 0; msg.data = arr.tobytes()
                        publishers[k].publish(msg)
                        bag.write(connections[k], stamp, serialize_message(msg))
                        counts[topics[k]] += 1
                    last_publish = stamp; published += 1
                times.writerow([frame_count-1, stamp, int(publish)])
                preview = cv2.resize(left, (1104, 621))
                cv2.putText(preview, f'REC {time.monotonic()-started:.0f} / {cfg["duration_seconds"]} s | ROS sets {published}', (20, 35), cv2.FONT_HERSHEY_SIMPLEX, .8, (0, 0, 255), 2)
                cv2.imshow(title, preview)
                if cv2.waitKey(1) == 27: stopping = True; reason = 'user_escape'
                if time.monotonic()-last_status > 2:
                    status('recording'); last_status = time.monotonic(); stream.flush()
                    if shutil.disk_usage(data).free < cfg['min_free_gb']*1e9:
                        reason = 'disk_space_limit'; break
            if stopping and reason == 'duration_complete': reason = 'signal'
        summary = status('finalizing')
        summary['camera_timestamp_span_seconds'] = (stamps[-1]-stamps[0])/1e9 if len(stamps)>1 else 0
        summary['mp4_nominal_fps'] = cfg['camera_fps']
        summary['mp4_duration_seconds'] = frame_count/cfg['camera_fps']
        summary['timing_note'] = 'MP4 is constant-rate; use SVO timestamps and frame_timestamps.csv for physical timing if capture frames were dropped'
        (output/'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    except BaseException as exc:
        reason = f'error: {exc}'
        (log/'error.txt').write_text(reason+'\n')
        raise
    finally:
        zed.disable_recording(); zed.close()
        if video: video.release()
        if bag: bag.close()
        if node: node.destroy_node(); rclpy.shutdown()
        cv2.destroyAllWindows()
        if started is not None:
            final = status('completed' if not reason.startswith('error:') else 'failed')
            print('RECORDING_FINISHED', json.dumps(final), flush=True)


if __name__ == '__main__':
    main()
