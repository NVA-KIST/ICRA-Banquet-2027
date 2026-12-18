#!/usr/bin/env bash
set -e
isaac_root=${ISAAC_SIM_ROOT:-$HOME/isaacsim}
export ROS_DISTRO=${ROS_DISTRO:-jazzy}
ros_lib="$isaac_root/exts/isaacsim.ros2.core/$ROS_DISTRO"
export PYTHONPATH="$ros_lib/rclpy:${PYTHONPATH:-}"
export LD_LIBRARY_PATH="$ros_lib/lib:${LD_LIBRARY_PATH:-}"
exec "$isaac_root/python.sh" "$(dirname "$0")/verify_m1_waypoints.py" "$@"
