"""Receive one GUI Path and measure the needle TCP on the simulated M1013."""

import argparse
import csv
from pathlib import Path
import traceback
import sys
import time

import numpy as np
from scipy.spatial.transform import Rotation

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from calibration.kinematics import solve


def receive(timeout):
    import rclpy
    from nav_msgs.msg import Path as RosPath

    rclpy.init()
    node = rclpy.create_node("isaac_m1_preview_verifier")
    messages = []
    node.create_subscription(RosPath, "/m1/preview/waypoints", messages.append, 1)
    print("READY · /m1/preview/waypoints", flush=True)
    until = time.monotonic() + timeout
    try:
        while not messages and time.monotonic() < until:
            rclpy.spin_once(node, timeout_sec=0.15)
        if not messages:
            raise TimeoutError("No Path received. Publish from the GUI after READY.")
        msg = messages[0]
        if msg.header.frame_id != "robot_base" or any(
            p.header.frame_id not in ("", "robot_base") for p in msg.poses
        ):
            raise ValueError("Expected robot_base path")
        points = np.array(
            [
                [p.pose.position.x, p.pose.position.y, p.pose.position.z]
                for p in msg.poses
            ]
        )
        if len(points) < 2 or not np.isfinite(points).all():
            raise ValueError("Expected a finite waypoint path")
        return points
    finally:
        node.destroy_node()
        rclpy.shutdown()


def verify(args):
    import omni.usd
    import omni.physics.tensors as tensors
    from omni.physx import get_physx_simulation_interface
    from pxr import UsdGeom

    ctx = omni.usd.get_context()
    if not ctx.open_stage(str(ROOT / "lab-preview/setting/lab/lab.usda")):
        raise RuntimeError("Failed to open lab.usda")
    stage = ctx.get_stage()
    stage.SetEditTarget(stage.GetSessionLayer())
    base = stage.GetPrimAtPath("/World/M1013/Geometry/base_link")
    chain = [base]
    for i in range(1, 7):
        chain.append(chain[-1].GetChild(f"link_{i}"))
    seed = np.deg2rad(
        [p.GetAttribute("xformOp:rotateZ:jointPose").Get() for p in chain[1:]]
    )
    # Extract neutral joint transforms from the stage's posed link hierarchy.
    origins = []
    for p, angle in zip(chain[1:], seed):
        local = np.array(UsdGeom.Xformable(p).GetLocalTransformation()).T
        undo = np.eye(4)
        undo[:3, :3] = Rotation.from_rotvec([0, 0, -angle]).as_matrix()
        origins.append(local @ undo)
    tip = chain[-1].GetChild("NeedleTool").GetChild("NeedleTip")
    vertices = np.asarray(UsdGeom.Mesh(tip).GetPointsAttr().Get())
    cache = UsdGeom.XformCache()
    tip_to_link = (
        np.linalg.inv(np.asarray(cache.GetLocalToWorldTransform(chain[-1])).T)
        @ np.asarray(cache.GetLocalToWorldTransform(tip)).T
    )
    vertices_link = vertices @ tip_to_link[:3, :3].T + tip_to_link[:3, 3]
    tcp = vertices_link[np.argmax(vertices_link[:, 2])]
    tool = np.eye(4)
    tool[:3, 3] = tcp
    pts = receive(args.timeout)
    # M1 closed contour: revisit the first point when closure is implicit.
    close = np.linalg.norm(pts[-1] - pts[0]) > 1e-6
    route = np.vstack((pts, pts[0])) if close else pts
    joints = []
    q = seed
    for target in route:
        q = solve(target, q, origins, np.eye(4), tool, np.diag([1.0, -1.0, -1.0]))
        joints.append(q)

    physics = get_physx_simulation_interface()
    stage_id = ctx.get_stage_id()
    physics.attach_stage(stage_id)
    dt = 1 / 120
    physics.simulate(dt, 0)
    physics.fetch_results()
    simulation = tensors.create_simulation_view("numpy", stage_id)
    simulation.set_subspace_roots("/")
    arm = simulation.create_articulation_view(str(base.GetPath()))
    if arm.count != 1 or arm.shared_metatype.dof_names != [
        f"joint_{i}" for i in range(1, 7)
    ]:
        raise RuntimeError("M1013 articulation or joint order mismatch")
    index = np.array([0], dtype=np.int32)
    # Set initial conditions once, then move only with joint drives.
    arm.set_dof_positions(seed[None, :].astype(np.float32), index)
    arm.set_dof_velocities(np.zeros((1, 6), np.float32), index)
    names = arm.shared_metatype.link_names
    elapsed = dt

    def step(target, velocity):
        nonlocal elapsed
        arm.set_dof_position_targets(target[None, :].astype(np.float32), index)
        arm.set_dof_velocity_targets(velocity[None, :].astype(np.float32), index)
        arm.set_dof_actuation_forces(
            np.ascontiguousarray(
                arm.get_gravity_compensation_forces()[:, -arm.max_dofs :]
            ),
            index,
        )
        physics.simulate(dt, elapsed)
        physics.fetch_results()
        elapsed += dt

    def observed():
        poses = arm.get_link_transforms()[0]
        b, f = poses[names.index("base_link")], poses[names.index("link_6")]
        tip_world = f[:3] + Rotation.from_quat(f[3:]).apply(tcp)
        return Rotation.from_quat(b[3:]).inv().apply(tip_world - b[:3])

    roll = []
    zero = np.zeros(6)
    for n in range(1, 361):
        t = n / 360
        s = 3 * t * t - 2 * t**3
        step(seed + (joints[0] - seed) * s, (joints[0] - seed) * 6 * t * (1 - t) / 3)
    for _ in range(120):
        step(joints[0], zero)

    def record(i, endpoint, ref):
        actual = observed()
        measured_q = np.rad2deg(arm.get_dof_positions()[0]).copy()
        roll.append(
            [
                elapsed,
                i,
                int(endpoint),
                *ref,
                *actual,
                np.linalg.norm(ref - actual) * 1000,
                *measured_q,
            ]
        )

    record(0, True, route[0])
    for i in range(1, len(route)):
        delta = route[i] - route[i - 1]
        steps = max(1, int(np.ceil(np.linalg.norm(delta) / (0.015 * dt))))
        dq = joints[i] - joints[i - 1]
        for n in range(1, steps + 1):
            t = n / steps
            step(joints[i - 1] + t * dq, dq / (dt * steps))
            record(i, n == steps, route[i - 1] + t * delta)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "sim_s",
                "target_index",
                "endpoint",
                *[f"{kind}_{axis}_m" for kind in ("ref", "tcp") for axis in "xyz"],
                "error_mm",
                *[f"joint_{i}_deg" for i in range(1, 7)],
            ]
        )
        writer.writerows(roll)
    errs = np.array([r[9] for r in roll if r[2] and r[1] < len(pts)])
    print(
        f"Measured {len(errs)} received points, closure added={close}, "
        f"waypoint RMS={np.sqrt(np.mean(errs**2)):.4f} mm, max={errs.max():.4f} mm; "
        f"trace={args.output}",
        flush=True,
    )
    physics.detach_stage()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "outputs/m1-gui/isaac_waypoint_trace.csv"
    )
    args = parser.parse_args()
    from isaacsim import SimulationApp

    app = SimulationApp({"headless": True, "limit_cpu_threads": 6})
    try:
        verify(args)
    except Exception:
        traceback.print_exc()
        app.close(exit_code=1)
        raise
    app.close()
