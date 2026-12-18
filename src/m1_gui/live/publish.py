"""ROS 2 Jazzy side of the local web service. Input is one reviewed path."""

import json
import sys
import time
import rclpy
from rclpy.duration import Duration
from nav_msgs.msg import Path
from geometry_msgs.msg import PoseStamped

data = json.load(sys.stdin)
rclpy.init()
node = rclpy.create_node("m1_browser_waypoints")
pub = node.create_publisher(Path, "/m1/preview/waypoints", 1)
deadline = time.monotonic() + 3
while not pub.get_subscription_count() and time.monotonic() < deadline:
    rclpy.spin_once(node, timeout_sec=0.05)
msg = Path()
msg.header.frame_id = "robot_base"
msg.header.stamp = node.get_clock().now().to_msg()
for x, y, z in data:
    p = PoseStamped()
    p.header = msg.header
    p.pose.position.x, p.pose.position.y, p.pose.position.z = x, y, z
    p.pose.orientation.w = 1.0
    msg.poses.append(p)
peers = pub.get_subscription_count()
pub.publish(msg)
acked = pub.wait_for_all_acked(Duration(seconds=2))
print(
    json.dumps(
        dict(
            count=len(msg.poses), subscribers=peers, acknowledged=bool(peers and acked)
        )
    ),
    flush=True,
)
node.destroy_node()
rclpy.shutdown()
