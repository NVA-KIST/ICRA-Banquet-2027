#!/usr/bin/env bash
set -eu
if [[ -z "${DISPLAY:-}" ]]; then
  if DISPLAY=:20 xdpyinfo >/dev/null 2>&1; then
    export DISPLAY=:20
  else
    echo '디스플레이 연결 필요: 노트북 바탕화면 터미널에서 실행' >&2
    exit 1
  fi
fi
auth=${XAUTHORITY:-$HOME/.Xauthority}
exec docker run --rm --init --shm-size=512m --hostname "$(hostname)" \
  --user "$(id -u):$(id -g)" -e HOME=/home/ubuntu -e DISPLAY -e XAUTHORITY=/tmp/host.xauth \
  -e LIBGL_ALWAYS_SOFTWARE=1 -e QTWEBENGINE_DISABLE_SANDBOX=1 \
  -v /tmp/.X11-unix:/tmp/.X11-unix:ro -v "$auth:/tmp/host.xauth:ro" \
  m1-waypoint-studio:jazzy bash -c 'source /ws/install/setup.bash && exec rviz2 -d "$(ros2 pkg prefix --share m1_waypoint_studio)/rviz/m1.rviz"'
