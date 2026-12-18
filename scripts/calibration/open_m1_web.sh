#!/usr/bin/env bash
set -eu
url=http://127.0.0.1:8765/
systemctl --user start m1-waypoint-web.service
for ((attempt=0; attempt<60; attempt++)); do
  if curl --silent --fail --max-time 1 "$url" >/dev/null; then
    profile=${XDG_DATA_HOME:-$HOME/.local/share}/m1-waypoint/chrome
    exec google-chrome --no-first-run --user-data-dir="$profile" --start-maximized --app="$url"
  fi
  sleep 0.5
done
echo '서버 시작 실패. journalctl --user -u m1-waypoint-web -n 30 확인 필요' >&2
exit 1
