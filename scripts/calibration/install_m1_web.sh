#!/usr/bin/env bash
set -euo pipefail
scripts=$(cd "$(dirname "$0")" && pwd -P)
root=$(cd "$scripts/../.." && pwd -P)
python=${M1_ZED_PYTHON:-$HOME/zedenv/bin/python}
image=${M1_ROS_IMAGE:-osrf/ros:jazzy-desktop}
config=${XDG_CONFIG_HOME:-$HOME/.config}
apps=${XDG_DATA_HOME:-$HOME/.local/share}/applications
"$python" -c 'from pyzed import sl; import numpy, cv2; assert hasattr(cv2, "aruco")'
command -v google-chrome >/dev/null
command -v curl >/dev/null
docker info >/dev/null
docker image inspect "$image" >/dev/null 2>&1 || docker pull "$image"
mkdir -p "$config/systemd/user" "$apps" "$config/autostart"
systemctl --user stop m1-waypoint-web.service 2>/dev/null || true
cat > "$config/systemd/user/m1-waypoint-web.service" <<UNIT
[Unit]
Description=M1 ZED capture and waypoint web server
[Service]
ExecStart="$python" -u "$root/src/m1_gui/live/server.py"
Environment="ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-0}" "M1_ROS_IMAGE=$image"
EnvironmentFile=-%h/.config/m1-waypoint/server.env
Restart=on-failure
RestartSec=3
[Install]
WantedBy=default.target
UNIT
cat > "$apps/m1-waypoint.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=M1 Waypoint Studio
Exec="$scripts/open_m1_web.sh"
Terminal=false
DESKTOP
ln -sf "$apps/m1-waypoint.desktop" "$config/autostart/m1-waypoint.desktop"
systemctl --user daemon-reload
systemctl --user enable --now m1-waypoint-web.service
if ! loginctl enable-linger "$(id -un)"; then
  echo '이 호스트에서는 데스크톱 로그인 시 서버 자동 시작' >&2
fi
printf 'M1 Waypoint Studio   http://127.0.0.1:8765/\n'
