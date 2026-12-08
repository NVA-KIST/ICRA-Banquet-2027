"""One-point check for the ideal Isaac Sim D405. Launch with the SDK Python."""
import json
import math
import struct
import subprocess
import sys
import time


def receive():
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import CameraInfo, Image

    rclpy.init()
    node = rclpy.create_node("check_d405_point")
    samples = {}
    for key, kind in (("depth", Image), ("camera_info", CameraInfo)):
        node.create_subscription(kind, "/d405/" + key,
                                 lambda msg, key=key: samples.update({key: msg}),
                                 qos_profile_sensor_data)
    deadline = time.monotonic() + 8
    try:
        while len(samples) < 2 and time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.2)
    finally:
        node.destroy_node()
        rclpy.shutdown()
    if len(samples) < 2:
        sys.exit("수신하지 못한 토픽: " + ", ".join("/d405/" + k for k in ("depth", "camera_info") if k not in samples))
    img, info = samples["depth"], samples["camera_info"]
    if img.encoding != "32FC1" or (img.width, img.height, img.header.frame_id) != (info.width, info.height, info.header.frame_id):
        sys.exit("32FC1 깊이 영상과 같은 크기·frame_id의 CameraInfo가 필요해.")
    if any(info.d) or min(info.k[0], info.k[4]) <= 0:
        sys.exit("이 실습은 유효한 초점거리와 왜곡 없는 가상 렌즈 설정을 사용해.")
    u, v = img.width // 2, img.height // 2
    z, = struct.unpack_from((">" if img.is_bigendian else "<") + "f", img.data, v * img.step + 4 * u)
    if not math.isfinite(z) or z <= 0:
        sys.exit("중앙 픽셀의 깊이가 유효하지 않아. RGB 화면 중앙에 달고나가 보이는지 확인해.")
    print(json.dumps([img.width, img.height, list(info.k), u, v, z]))


def deproject():
    import pyrealsense2 as rs

    raw = subprocess.check_output(["/usr/bin/python3", __file__, "--ros"], text=True)
    w, h, k, u, v, z = json.loads(raw)
    lens = rs.intrinsics()
    lens.width, lens.height = w, h
    lens.fx, lens.fy, lens.ppx, lens.ppy = k[0], k[4], k[2], k[5]
    lens.model, lens.coeffs = rs.distortion.none, [0.0] * 5
    x, y, z_cam = rs.rs2_deproject_pixel_to_point(lens, [u, v], z)
    print(f"중앙 픽셀 ({u}, {v}) | ROS 깊이 {z:.4f} m")
    print(f"RealSense SDK 렌즈 기준 (X, Y, Z) = ({x:.4f}, {y:.4f}, {z_cam:.4f}) m")


if __name__ == "__main__":
    if sys.argv[1:] == ["--ros"]:
        receive()
    else:
        try:
            deproject()
        except subprocess.CalledProcessError as error:
            sys.exit(error.returncode)
