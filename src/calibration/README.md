# 작업대 자동 보정과 공중 검증

Isaac Sim RGB에서 네 개의 ArUco 마커를 검출해 작업 평면과 카메라 외부 파라미터를 추정한다.\
별도 검증 마커 다섯 개로 오차를 확인한 뒤 R01 바늘이 검증점 위를 방문하고 삼각형을 공중에 그린다.\
이 구현은 위치 관계와 좌표 변환을 확인하는 기구학 실험이다.

## 실행

프로젝트 루트에서 실행한다.\
기존 Blender·Isaac Sim GUI와 백그라운드 렌더 프로세스를 종료한 뒤 실행한다.\
공통 진입점이 Blender와 Isaac Sim을 순차 실행한다.

```bash
# 최초 생성부터 촬영·보정·검증·공중 그리기까지
.venv/bin/python scripts/calibration/run_calibration.py all

# 기존 v05 모델로 반복 실험
.venv/bin/python scripts/calibration/run_calibration.py cycle

# 단계별 실행
.venv/bin/python scripts/calibration/run_calibration.py capture
.venv/bin/python scripts/calibration/run_calibration.py calibrate
.venv/bin/python scripts/calibration/run_calibration.py verify
.venv/bin/python scripts/calibration/run_calibration.py air-draw

# 실제 Isaac 캡처를 사용하는 회귀 검사
.venv/bin/python -m unittest discover -s tests/calibration -v
```

`prepare`는 v03과 v06 원본에서 v05 모델을 다시 만든다.\
`cycle`은 기존 모델을 유지하며 같은 출력 폴더의 실험 결과를 갱신한다.\
촬영 결과와 보정값의 사용 기한은 기본 300초이므로 오래된 결과로 실행하면 다시 `cycle`을 실행한다.

## 코드 배치

- `scripts/calibration/run_calibration.py`: 사용자 실행 진입점과 렌더 프로세스 검사.
- `config/calibration/robot_station_v05.json`: 장면 경로·마커 위치·카메라·활동 경로·오차 기준.
- `station_blender.py`: v03 파생 장면 생성과 R01 관절 경로 적용.
- `isaac_station.py`: 실제 RTX RGB 촬영·카메라 이동 시험·USD 동작 렌더링.
- `markers.py`: 마커 텍스처 생성과 이미지 검출.
- `workspace.py`: 평면 정합·PnP·높이를 고려한 광선 교차·보정 유효성 검사.
- `validation.py`: 보정에 사용하지 않은 검증점 평가와 실패 조건 검사.
- `kinematics.py`: M1013 순기구학과 역기구학.
- `activities.py`: 검증점 방문과 삼각형 공중 경로 생성.
- `pipeline.py`: 이미지 기반 단계 연결과 검증을 통과한 보정값 채택.

## 처리 흐름

1. 바늘을 작업대를 가리지 않는 주차 자세로 이동시킨다.
2. R01 고정 카메라에서 RGB 이미지를 촬영한다.
3. ID 0~3의 코너 16개로 이미지–작업대 평면 호모그래피와 카메라 자세를 추정한다.
4. 검증판의 ID 20~24를 별도로 검출해 알려진 높이의 평면으로 투영한다.
5. 독립 검증 오차와 누락·해상도·유효기간·카메라 이동 검사를 통과해야 동작을 생성한다.
6. 검증점 다섯 곳의 20mm 위를 방문하고 같은 높이에서 삼각형을 그린 뒤 주차 자세로 돌아온다.
7. Blender와 USD에서 각각 실제 평가된 TCP 위치를 명령 경로와 비교한다.

영상 코너는 AprilTag 방식의 직선 적합으로 구하고, 놓친 ID는 적응형 임계값·서브픽셀 검출로 보완한다.\
중복 ID나 서로 다른 위치의 동일 ID는 오류로 처리한다.\
실패한 보정이나 독립 검증은 실행 허가로 채택하지 않는다.

## 좌표계와 사전 입력

`T_A_B`는 B 좌표를 A 좌표로 바꾸는 4×4 행렬이다.\
길이 단위는 m이며 로봇 관절 입력은 rad이다.\
카메라 좌표계는 OpenCV 기준으로 X 오른쪽·Y 아래·Z 전방이다.

| 관계 | 이번 구현의 출처 |
|---|---|
| 카메라 내부 파라미터 K·왜곡 | 시뮬레이터의 카메라 설정 |
| 로봇 베이스 ↔ 작업대 | 설치 시 등록한 기준값 |
| 고정 카메라 ↔ 작업대 | RGB 마커 코너로 추정 |
| 플랜지 ↔ 손목 카메라 | v06 모델의 명목 변환 |
| 플랜지 ↔ 바늘 TCP | v06 모델의 명목 변환 |
| 작업대 ↔ 검증판 | 별도로 등록한 높이·검증점 좌표 |

네 개의 평면 마커만으로 미지의 로봇 베이스·손목 카메라·바늘 TCP를 동시에 알아낼 수는 없다.\
실물에서는 카메라 내부 보정, 마커 실제 크기와 배치, 로봇 베이스–작업대 관계를 먼저 등록해야 한다.\
여러 로봇 자세를 이용하는 hand–eye 추정과 재파지 후 TCP 추정은 이번 명목값 기반 실험에 포함되지 않는다.

평면 호모그래피를 높은 달고나 표면에 그대로 적용하면 시차 오차가 생긴다.\
이 구현은 추정 카메라 자세와 목표 높이를 이용해 광선을 해당 평면과 교차시킨다.\
알려지지 않은 높이나 비평면 표면은 별도의 깊이 추정이 필요하다.

## 판정 기준

| 항목 | 기본 기준 |
|---|---|
| 작업대 마커 | ID 0~3 모두 검출 |
| 최소 마커 변 길이 | 12px |
| 코너 최대 재투영 오차 | 1.5px |
| 독립 검증 XY RMS / 최대 | 1mm / 2mm |
| 기존 보정 대비 최대 코너 변화 | 2px |
| 보정 사용 기한 | 촬영 후 300초 |
| 검증판 위 바늘 높이 | 20mm |
| 경로 속도 | 15mm/s |
| 프레임 간 최대 관절 변화 | 0.035rad |

카메라를 실제 렌더 장면에서 5mm 이동·3° 회전시킨 별도 RGB로 기존 보정 거부와 재보정을 시험한다.\
이 변형은 세션 레이어에만 적용하고 기본 자산에는 저장하지 않는다.\
현재 활동 실행은 저장된 캡처와 설정의 일치 여부를 확인하는 오프라인 방식이며, 실시간 카메라 감시 루프는 아니다.\
PTZ 이동 후에는 다시 보정하고, 줌 변경 후에는 해당 줌의 내부 파라미터도 사용해야 한다.

## 범위와 후속 연결

시뮬레이터의 정답 카메라 자세는 추정 함수에 전달하지 않는다.\
정답은 추정·독립 검증이 끝난 뒤 평가용 JSON에서만 읽는다.\
보고된 작은 오차는 이상적인 시뮬레이션 영상의 결과이며 실물 정밀도 보증이 아니다.

이번 동작은 FK/IK로 작성한 관절 애니메이션이다.\
PhysX 서보·충돌 회피·힘 제어·실제 달고나 접촉·실로봇 명령은 포함하지 않는다.\
Gemini API 연결 없이 실행되며, 이후 Gemini는 승인된 활동 선택에 연결하고 좌표 계산과 오차 판정은 이 모듈에서 담당한다.

다음 연결 단계는 다양한 자세의 손목 카메라 영상으로 hand–eye 변환을 추정하는 작업이다.\
이후 재파지 전후 바늘 끝 관측으로 TCP를 갱신하고, 관절 제어·충돌 검사·힘 제어를 갖춘 물리 실험에 연결한다.

## 참고

- [Ekumen Workspace calibration](https://github.com/Ekumen-OS/GeminiRobotics-SO101#workspace-calibration): 네 개 마커로 작업 평면을 로봇 좌표에 연결하는 출발점.
- 로컬 참고 코드: `reference/GeminiRobotics-SO101`.

SO101의 로봇별 좌표 오프셋을 M1013에 복사하지 않는다.\
본 구현은 네 마커의 16개 코너, 높이 보정, 별도 검증점과 실패 조건 검사를 사용한다.

## v03 세 달고나의 영상 경로

우산·별·원의 홈을 기존 `experiment/path/src/real_path.py` 추출기로 검출한다.\
각 작업대의 같은 영상에서 마커를 보정하고, 높이를 반영해 해당 로봇 베이스 기준 XYZ로 변환한다.\
전체 부스 원본은 유지하고 촬영용 사본에서 v05 주차 자세와 보정 마커를 사용한다.

```bash
.venv/bin/python scripts/calibration/run_calibration.py paths \
  --config config/calibration/booth_paths_v03.json
```

구현: `src/calibration/booth_paths.py`.\
출력: `outputs/booth/banquet/v03/paths/R01`, `R02`, `R03`.\
`path_robot_base_m.csv`는 약 1mm 간격의 표면 경로다.\
`air_waypoints_robot_base_m.csv`는 그보다 20mm 높은 확인용 XYZ다.\
바늘 자세·접근 및 후퇴 동작·IK·충돌 검사를 거친 실행 궤적은 별도로 생성해야 한다.\
실제 홈의 깊이는 추정하지 않으며 달고나 표면 높이는 모델 등록값을 사용한다.

## v03 세 로봇에 경로 적용

`booth_motion.py`가 각 로봇 베이스 기준 경로에 v06 명목 TCP를 적용하여 관절값을 계산한다.\
접근·공중 경로·후퇴·복귀를 구성하고 기존 v03 파일의 로봇 동작만 갱신한다.

```bash
.venv/bin/python scripts/calibration/run_calibration.py booth-motion \
  --config config/calibration/booth_paths_v03.json
```

각 작업대의 `trajectory.csv`에는 프레임·구간·월드 기준 목표 XYZ·관절각 rad를 저장한다.\
`motion_validation.json`은 저장된 모델에서 평가한 TCP 오차를 기록한다.

## 개인별 실행 파일 설정

`config/runtime/paths.example.json`을 `paths.local.json`으로 복사해 Blender와 Isaac Python 위치를 지정한다.\
개인 설정은 Git에서 제외하며 자산 연결은 바꾸지 않는다.\
`--blender`와 `--isaac-python` 옵션이 환경변수와 개인 설정보다 우선한다.\
`paths`와 `booth-motion`도 상위 명령에서 선택한 실행 파일을 하위 프로세스에 전달한다.\
자세한 우선순위와 예시는 `scripts/assets/README.md`의 개인 실행 프로그램 경로 절에 있다.
