"""Loopback HTTP interface for the M1 capture-review-publish workflow."""

import json
import logging
import math
import os
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from uuid import uuid4

import numpy as np
from alignment import layout
from vision import BOARD, analyse, camera_frames, circle_preview, groove, register
from calibration.workspace import require_current

HERE = Path(__file__).resolve().parent
WEB = HERE.parent / "web"
SETTINGS = (
    Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    / "m1-waypoint"
    / "station.json"
)
PORT = int(os.environ.get("M1_PORT", "8765"))


def publish_preview(points_m):
    worker = HERE / "publish.py"
    cmd = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--network",
        "host",
        "--ipc",
        "host",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "-e",
        "HOME=/tmp",
        "-e",
        "ROS_DOMAIN_ID=" + os.environ.get("ROS_DOMAIN_ID", "0"),
        "-v",
        f"{worker}:/publish.py:ro",
        os.environ.get("M1_ROS_IMAGE", "osrf/ros:jazzy-desktop"),
        "python3",
        "/publish.py",
    ]
    result = subprocess.run(
        cmd,
        input=json.dumps(points_m, allow_nan=False),
        capture_output=True,
        text=True,
        timeout=45,
    )
    if result.returncode:
        logging.error("ROS publisher: %s", result.stderr)
        raise ValueError("ROS 2 발행기 실행 실패 · Docker 환경 확인")
    return json.loads(result.stdout.strip().splitlines()[-1])


class LiveCamera:
    """One camera owner for all browsers. Release it when preview polling stops."""
    def __init__(self):
        self.worker = None
        self.latest = None
        self.error = "ZED 연결 중"
        self.requested = 0
        self.lock = Lock()

    def latest_frame(self):
        with self.lock:
            self.requested = time.monotonic()
            if not self.worker or not self.worker.is_alive():
                self.latest = None
                self.error = "ZED 연결 중"
                self.worker = Thread(target=self.run, daemon=True)
                self.worker.start()
            if self.latest and self.requested - self.latest["captured"] < 2:
                return self.latest
            raise ValueError(self.error)

    def run(self):
        while time.monotonic() - self.requested < 8:
            source = camera_frames()
            try:
                for sample in source:
                    frame = analyse(*sample)
                    with self.lock:
                        self.latest = frame
                        self.error = "ZED 프레임 수신 대기"
                    if time.monotonic() - self.requested >= 8:
                        return
                    time.sleep(.12)
            except Exception as exc:
                with self.lock:
                    self.latest = None
                    self.error = str(exc)
                logging.warning("ZED: %s", exc)
                time.sleep(2)
            finally:
                source.close()


class Station:
    def __init__(self):
        self.camera = LiveCamera()
        self.frame = None
        self.route = None
        self.settings = json.loads(SETTINGS.read_text()) if SETTINGS.exists() else None
        self.lock = Lock()

    def current(self, capture_id):
        if not self.frame or capture_id != self.frame["id"]:
            raise ValueError("다른 캡처가 활성화됨 · 다시 캡처 필요")
        return self.frame

    def view(self, frame):
        public = dict(frame["public"], alignment=None)
        cal = frame["calibration"]
        if cal:
            transform = np.eye(4)
            height = None
            if self.settings:
                rotation, translation, height, _ = register(self.settings)
                transform[:3, :3], transform[:3, 3] = rotation, translation
            public["alignment_frame"] = "robot_base" if self.settings else "board"
            public["alignment"] = layout(
                np.linalg.inv(cal["T_camera_board"]), cal["K"], cal["image_resolution"],
                height, (public["candy"] or {}).get("board_mm"), transform,
            )
        return public

    def dispatch(self, action, body):
        if action == "status":
            return {
                "settings": self.settings,
                "topic": "/m1/preview/waypoints",
                "domain": os.environ.get("ROS_DOMAIN_ID", "0"),
            }
        if action == "settings":
            settings = {k: body[k] for k in ("centres_mm", "surface_mm")}
            _, _, _, rms = register(settings)
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            tmp = SETTINGS.with_suffix(".tmp")
            tmp.write_text(json.dumps(settings, allow_nan=False))
            tmp.replace(SETTINGS)
            self.settings = settings
            self.route = None
            return {"registration_rms_mm": rms}
        if action == "preview":
            return self.view(self.camera.latest_frame())
        if action == "capture":
            self.frame = self.route = None
            frame = self.camera.latest_frame().copy()
            frame["id"] = uuid4().hex
            self.frame = frame
            return dict(self.view(frame), id=frame["id"])
        if action == "lab/publish":
            points = body.get("points_mm")
            if not isinstance(points, list) or len(points) != 120:
                raise ValueError("저장된 원형 경로 120점 필요")
            points_m = []
            for point in points:
                if (
                    not isinstance(point, list)
                    or len(point) != 3
                    or any(
                        type(x) not in (float, int)
                        or abs(x) > 10000
                        or not math.isfinite(x)
                        for x in point
                    )
                ):
                    raise ValueError("robot_base 기준 XYZ(mm) 값 오류")
                points_m.append([x / 1000 for x in point])
            return publish_preview(points_m)
        frame = self.current(body.get("capture_id"))
        if action == "circle-preview":
            self.route = None
            return {"uv": circle_preview(frame["image"], frame["public"]["candy"])}
        if not self.settings:
            raise ValueError("현장 보정에서 실측 기준점과 윗면 높이 입력 필요")
        cal = frame["calibration"]
        if not cal:
            raise ValueError("마커 4개와 유효한 보드 보정이 필요함")
        require_current(cal, BOARD, frame["image"].shape[1::-1])
        if action == "generate":
            self.route = None
            shape = body["shape"]
            offset = float(body["offset_mm"])
            if shape not in ("circle", "triangle") or not 1 <= offset <= 50:
                raise ValueError("도형 또는 비접촉 높이 범위 오류 (1~50 mm)")
            rot, translation, height, rms = register(self.settings)
            uv, board = groove(frame["image"], cal, height, shape)
            hover = board.copy()
            hover[:, 2] += offset / 1000
            base = hover @ rot.T + translation
            self.route = {"id": uuid4().hex, "points": base.tolist(), "sent": None}
            return dict(
                id=self.route["id"],
                uv=uv.tolist(),
                surface=(board * 1000).tolist(),
                hover=(hover * 1000).tolist(),
                base=(base * 1000).tolist(),
                registration_rms_mm=rms,
            )
        if action == "publish":
            if not self.route or body.get("route_id") != self.route["id"]:
                raise ValueError("검토한 경로를 다시 생성할 필요")
            if self.route["sent"] is None:
                receipt = publish_preview(self.route["points"])
                if not receipt["acknowledged"]:
                    return receipt
                self.route["sent"] = receipt
            return self.route["sent"]
        raise ValueError("알 수 없는 요청")


class Handler(BaseHTTPRequestHandler):
    def send(self, status, data, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        files = {
            "/": ("live.html", "text/html; charset=utf-8"),
            "/lab": ("index.html", "text/html; charset=utf-8"),
            "/studio.js": ("studio.js", "text/javascript"),
            "/data.js": ("data.js", "text/javascript"),
            "/live.js": ("live.js", "text/javascript"),
            "/fonts/GameOfSquids-1GMVL.ttf": ("fonts/GameOfSquids-1GMVL.ttf", "font/ttf"),
            "/fonts/SUIT-Bold.ttf": ("fonts/SUIT-Bold.ttf", "font/ttf"),
            "/fonts/PlusJakartaSans-VariableFont_wght.ttf": (
                "fonts/PlusJakartaSans-VariableFont_wght.ttf", "font/ttf"
            ),
            "/alignment.js": ("alignment.js", "text/javascript"),
            "/alignment-lab.js": ("alignment-lab.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
        }
        if self.path not in files:
            return self.send_error(404)
        name, mime = files[self.path]
        self.send(200, (WEB / name).read_bytes(), mime)

    def do_POST(self):
        host = self.headers.get("Host", "")
        if host not in {f"localhost:{PORT}", f"127.0.0.1:{PORT}"} or self.headers.get(
            "Origin"
        ) not in (None, "http://" + host):
            return self.send_error(403)
        if self.headers.get_content_type() != "application/json":
            return self.send_error(415)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise ValueError("요청 크기 오류")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("JSON 객체 필요")
            if not self.path.startswith("/api/"):
                return self.send_error(404)
            if not self.server.station.lock.acquire(blocking=False):
                raise ValueError("다른 작업 처리 중")
            try:
                result = self.server.station.dispatch(self.path[5:], body)
            finally:
                self.server.station.lock.release()
            status = 200
        except (ValueError, KeyError, TypeError) as exc:
            status, result = 422, {"error": str(exc)}
        except Exception:
            logging.exception("M1 request failed")
            status, result = 500, {"error": "장비 또는 서버 오류 · 서비스 로그 확인"}
        self.send(
            status, json.dumps(result, allow_nan=False).encode(), "application/json"
        )


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.station = Station()
    server.serve_forever()
