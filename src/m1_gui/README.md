# M1 Waypoint Studio

## 실물 캡처 서버

Ubuntu GPU 노트북에서 ZED SDK와 해당 SDK의 Python 바인딩, NumPy, ArUco를 지원하는 OpenCV, Docker, Google Chrome, curl 사용. 설치 계정에 카메라와 Docker 접근 권한 필요. 저장소 루트에서 1회 실행

```bash
./scripts/calibration/install_m1_web.sh
```

기본 Python은 `~/zedenv/bin/python`. 다른 환경이면 설치 명령 앞에 `M1_ZED_PYTHON=/절대경로/bin/python` 지정. 기본 ROS 2 환경은 Jazzy, 도메인은 0. 수신 노드가 다른 도메인이면 설치 시 `ROS_DOMAIN_ID` 지정. 설치 시 Docker 이미지 확보 후 현장 실행은 로컬에서 처리

서버는 GPU 호스트의 사용자 서비스로 실행. 데스크톱 로그인 시 Chrome 앱 창 자동 열림. 같은 기기에서 [M1 Waypoint Studio 열기](http://127.0.0.1:8765/). 창을 닫은 뒤 앱 메뉴의 M1 Waypoint Studio 또는 `scripts/calibration/open_m1_web.sh`로 다시 열기

실물 화면을 열면 같은 ZED 프레임의 좌안 RGB와 컬러 점군이 자동 갱신됨. 색·윤곽·스테레오 깊이로 달고나 크기의 둥근 후보가 하나 잡히면 좌안 광학 좌표계 XYZ(mm)를 표시. 마커 보드가 인식되면 작업 영역 내에서 후보를 검사. 실물 캡처로 검토 프레임을 고정하고 실시간 복귀로 다시 전환

1. 현장 보정에서 ID 0·1·2 중심의 로봇 베이스 기준 XYZ와 마커 평면에서 달고나 윗면까지의 높이 입력. 모두 mm. 배치를 바꾸면 재측정. 값은 사용자 설정 폴더의 `m1-waypoint/station.json`에 저장
2. 실물 캡처로 동일 시각의 정류 좌안 RGB와 깊이 점군 취득. ID 0·1·2·3이 모두 잡히면 보드 좌표계에서 시각화. 마커는 DICT_4X4_50, 한 변 30 mm, 가로 중심 간격 206 mm, 세로 186 mm. 재투영 RMS는 영상 정합 지표이며 독립 실측점 정확도는 별도 측정 대상
3. 원형 또는 세모 선택 후 비접촉 높이 입력. 경로 생성 시 영상에서 닫힌 홈을 찾고 실측 윗면 평면에 투영. 점군과 윗면 경로 및 비접촉 경로를 검토. 경로는 시작점을 끝에 다시 포함한 121점
4. ROS 2 발행 시 `/m1/preview/waypoints`에 `nav_msgs/msg/Path` 한 건 전송. 위치 단위 m, 프레임 `robot_base`. 자세는 단위 쿼터니언 자리표시값. 로봇 구동 명령은 별도의 제어기에서 처리. 같은 도메인의 구독자를 먼저 시작하면 구독 수와 DDS 수신 확인 표시. 미수신 시 재발행 가능. 캡처 후 5분이 지나면 재캡처 필요

서비스 상태 확인 및 수동 중지

```bash
systemctl --user status m1-waypoint-web
journalctl --user -u m1-waypoint-web -n 30
systemctl --user stop m1-waypoint-web
```

## 고정 캡처 데모

서버의 [저장된 실험실 데이터](http://127.0.0.1:8765/lab) 화면에서는 원형 홈 경로 생성 → 비접촉 높이 확인 → ROS 2 발행 순서. 현재 화면에서 검토한 시뮬레이션 120점을 실물 화면과 같은 미리보기 토픽에 발행

현재 M1 패널등·무광 상판 장면의 고정 캡처를 사용하는 원형 홈 검토 GUI. web/index.html을 브라우저로 열거나 outputs/m1-gui/M1-Waypoint-Studio.html 단일 파일 사용

## 데이터와 좌표

ZED 좌안 3840×2160 영상의 (1500,720)에서 1260×780 영역을 잘라 표시. 같은 장면의 Isaac Sim distance_to_image_plane 렌더를 좌안 카메라 투영·월드 자세로 역투영한 작업대 점군 28,614점 사용. 시뮬레이터의 보드 중심과 윗면 높이로 정의한 평면 위에서 원형 홈 예상 반경 주변의 RGB 밝기 골을 탐색해 120점을 생성. CSV 위치 단위 mm, robot_base 축은 월드 축과 평행하고 원점의 월드 높이는 802.5 mm. 경로점 순서는 한 바퀴이며 시작점 중복 없음

마커 중심 투영 RMS는 영상에서 검출한 네 마커 중심과 시뮬레이터 좌표에서 투영한 중심 간 거리의 RMS. 실물 캘리브레이션 결과, 독립 검증점 측정, 실시간 스트림 및 임의 도형 인식은 이 버전의 검증 범위 밖

## RViz2 패널

Qt5 기반 RViz2 개발 환경에서 Qt WebEngine·WebChannel 개발 패키지가 필요. ROS 2 환경을 source한 뒤 저장소 루트에서 다음 명령 실행

```bash
colcon build --base-paths src/m1_gui --packages-select m1_waypoint_studio
source install/setup.bash
rviz2 -d "$(ros2 pkg prefix --share m1_waypoint_studio)/rviz/m1.rviz"
```

기본 설정으로 패널 자동 로드. 다른 RViz2 설정에서는 Panels → Add New Panel → M1/Waypoint Studio. RViz2 패널에서 경로 생성 후 ROS 2 발행을 누르면 /m1/preview/waypoints에 nav_msgs/msg/Path 발행. 좌표 단위 m, frame_id는 robot_base, orientation은 자리표시용 단위 쿼터니언. 로컬 HTML 파일 단독 실행 시 CSV 저장 가능, ROS 2 발행은 비활성

ROS 2 Jazzy 검증 결과 — RViz2에서 고정 시뮬레이션 캡처로 생성·발행 후 독립 구독 노드에서 robot_base 기준 120점 수신. GUI 좌표(mm)와 수신 좌표(m)의 360개 성분 단위 변환 후 최대 차이 0 mm.

## 저장 경로의 Isaac Sim 추종 검증

저장된 실험실 장면과 Isaac Sim 6.2, 내장 ROS 2 Jazzy 라이브러리를 사용하는 1회 검증. 서버와 같은 ROS_DOMAIN_ID의 터미널에서 저장소 루트 기준 실행

```bash
./scripts/simulation/verify_m1_waypoints.sh
```

Isaac Sim이 `READY`를 출력하면 Chrome의 저장된 실험실 데이터 화면에서 원형 홈 경로 생성 후 ROS 2 발행. 검증기가 시뮬레이션 안에서 한 메시지를 받아 바늘 축을 수직으로 유지하는 IK와 중력 보상 관절 구동기로 실행. 마지막 점 다음에는 처음 점으로 복귀. 기본 시뮬레이션 속도 15 mm/s, 물리 간격 1/120 s. 3초 접근·1초 안정화 후 경로 구간만 평가. 매 물리 스텝의 목표와 PhysX 링크 자세에서 읽은 바늘 끝을 robot_base 좌표(m)로 `outputs/m1-gui/isaac_waypoint_trace.csv`에 저장. `--output`으로 별도 기록 경로 지정 가능. 이 구독기는 한 경로의 검증 후 종료
