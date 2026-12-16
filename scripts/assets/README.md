# 공통 자산 미리보기

반복 렌더링은 render_asset_previews.py 하나로 처리.\
입력 형식은 .blend이며 다른 형식은 먼저 Blender 자산으로 준비.\
Blender·호스트 Python Pillow 필요.\
실행 위치는 ICRA-Banquet-2027 프로젝트 루트.

```bash
python3 scripts/assets/render_asset_previews.py --asset assets/tools/fixtures/three_point_fixture_v02/three_point_fixture.blend
```

새 자산은 카메라·조명이 없어도 자동으로 구성.\
렌더링 가능한 물체의 범위에 맞춰 시점별로 구도를 계산.\
Z-up 좌표계 기준으로 front.jpg·diag.jpg·perspective.jpg 생성.\
front·diag는 6시점의 3열×2행 배열.

등록된 자산은 config/rendering/asset_previews.json의 output_dir에만 저장.\
미등록 assets 모델은 outputs 아래 자산 상대 폴더에 저장하며 같은 폴더에 .blend가 여러 개면 파일명으로 구분.\
outputs 내부 모델은 해당 실행 폴더에 미리보기를 바로 저장.\
프로젝트 외부 모델에는 --output을 명시.\
--output으로 저장 위치를 바꿀 수 있지만 프로젝트 내부 경로는 outputs 아래여야 함.\
assets 옆 images/·videos/ 생성과 outputs에 대한 중복 복사 기능은 사용하지 않음.\
임시 렌더·로그는 작업 후 제거.\
원본 모델 파일은 수정하지 않음.

## 선택 설정

- `--scene 이름`: .blend의 특정 장면 선택
- `--collection 이름`: 특정 컬렉션과 하위 객체만 렌더링
- `--exclude 객체이름`: 바닥 등 제외할 객체 지정, 여러 번 사용 가능
- `--frame 숫자`: 기본 렌더 프레임 지정
- `--output 경로`: 최종 저장 폴더 또는 단일 JPG·동영상 MP4 파일 경로 지정
- `--blender 경로`: Blender 실행 파일 지정
- `--single`: 6시점 배열을 생략하고 perspective.jpg만 생성
- `--camera 객체명`: 기존 카메라의 위치·방향·투영과 장면 해상도를 유지해 camera_view.jpg 생성
- `--stereo LEFT RIGHT`: 같은 프레임의 좌우 카메라 이미지와 비교 이미지를 한 출력 폴더에 생성

바닥이나 주변 환경도 메시이면 기본 촬영 범위에 포함.\
자산만 찍으려면 --collection 또는 --exclude 사용.\
다중 장면 파일의 기본 대상은 파일의 활성 장면.

## 기존 고정틀

```bash
python3 scripts/assets/render_asset_previews.py --version all
```

--version v1 또는 v2로 개별 실행 가능.\
config/rendering/asset_previews.json에는 장면·닫힘/열림 프레임·제외 대상·단일 결과 경로 output_dir 지정.\
aliases는 같은 자산을 표현하는 다른 .blend 경로이며 같은 결과 폴더를 사용.\
output_names는 장면별 결과 파일명을 지정하며 통합 장면은 workcell.jpg 등으로 구분.\
등록된 .blend를 --asset으로 지정해도 해당 설정 자동 적용.\
opened가 설정된 경우 open.jpg를 추가 생성.\
mechanism_hide가 함께 있으면 해당 객체를 숨긴 mechanism_open.jpg 추가 생성.\
새 .blend 자산의 기본 렌더링에는 설정 등록 불필요.

## 동영상

```bash
python3 scripts/assets/render_asset_previews.py --version all --video
```

--video는 장면의 전체 타임라인을 1280×720·24fps H.264 MP4로 렌더링.\
영상 전체의 물체 범위를 기준으로 카메라를 고정해 개폐 중 구도 변화 방지.\
고정틀 영상은 outputs/tools/fixture_v01·v02/animation.mp4에 저장.\
일반 .blend도 이미지와 동일한 outputs 경로에 animation.mp4로 저장.\
--output으로 다른 저장 폴더 지정 가능.\
이미지 생성과 동영상 생성은 별도 실행 옵션이며 원본 모델 파일은 수정하지 않음.

## 자산 제작

`build_asset.py`는 `src/assets/build_<자산명>.py`를 별도의 Blender 프로세스에서 실행.\
새 자산마다 실행 스크립트를 추가하지 않고 같은 진입점 사용.\
기존 출력의 덮어쓰기 방지는 각 제작 구현에서 담당.

```bash
python3 scripts/assets/build_asset.py --asset needle_tool_v01
```

바늘툴 치수·경로·가정은 `config/tools/needle/needle_tool_v01.json`에서 관리.\
제작 후 렌더링은 기존 `render_asset_previews.py --asset ...` 사용.\
`--version all`은 기존 고정틀 v1·v2를 대상으로 유지.

`--camera`는 자동 사선 구도 대신 지정한 카메라의 시점을 사용하며 --video와 함께 사용 가능.\
조명은 기존 공통 미리보기 조명을 사용하므로 실제 센서의 광도·노이즈를 재현한 데이터가 아님.\
정확한 센서 시뮬레이션에는 별도 보정값과 렌더 설정 검토 필요.

```bash
python3 scripts/assets/render_asset_previews.py --asset assets/tools/needle/with_camera/v01/needle_tool.blend --scene Needle_V01_Exploded --single --output outputs/tools/needle/with_camera/v01/exploded.jpg
python3 scripts/assets/render_asset_previews.py --asset assets/tools/needle/with_camera/v01/needle_tool.blend --scene Needle_V01_Workcell --collection NE01_CONTACT_REVIEW --single --output outputs/tools/needle/with_camera/v01/contact.jpg
```

한 장짜리 상태별 결과는 하위 폴더 대신 compressed.jpg·contact.jpg·exploded.jpg·workcell.jpg처럼 파일명으로 구분.

## 장면별 파일 분리

```bash
python3 scripts/assets/build_asset.py --export-scenes config/tools/needle/needle_scene_exports.json
```

설정에 지정한 장면만 포함하는 독립 Blender 파일 생성.\
각 파일은 지정한 활성 장면으로 열리며 원본은 수정하지 않음.\
이미 존재하는 출력 경로는 덮어쓰지 않으므로 재실행 시 새 출력 경로 지정 필요.\
분리 구현은 `src/assets/export_blender_scenes.py`에서 공통 관리.

장면 분리 설정의 `active_camera`로 기본 카메라 지정.\
`open_in_camera_view`를 true로 설정하면 파일을 열 때 해당 카메라 시점 표시.\
`show_camera_helpers`를 true로 설정하면 외부 시점에서 카메라 방향 표시.\
이 설정은 카메라의 광학 위치나 투영을 변경하지 않음.

## 손목 스테레오와 촬영 자세

```bash
python3 scripts/assets/build_asset.py --asset needle_inspection
python3 scripts/assets/render_asset_previews.py --asset assets/tools/needle/with_camera/v02/workcell.blend --stereo D405_Left D405_Right
python3 scripts/assets/render_asset_previews.py --asset assets/tools/needle/with_camera/v02/workcell.blend --camera D405_Left --video --output outputs/tools/needle/with_camera/v02/d405_left_cycle.mp4
```

반복 제작 구현은 src/assets/build_needle_inspection.py, 배치·광학·동작 설정은 config/tools/needle/needle_inspection.json에서 관리.\
--stereo는 동시 프레임의 정지 영상 2개와 좌우 비교 JPG를 생성.\
좌우 동영상은 각 --camera를 지정해 같은 타임라인으로 생성.\
카메라 영상은 원본 장면의 투영과 해상도를 유지하며 외부 관찰 영상은 자동 구도 1280×720 사용.\
모든 동영상은 24fps이며 한 장짜리 결과와 마찬가지로 상태별 하위 폴더를 만들 필요 없음.

## D405와 후면 체결 브래킷

공식 D405 메시를 별도 카메라 자산으로 만들고 니들·통합 장면에 체결.\
구현은 src/assets/build_d405.py, 경로·치수·케이블 경로는 config/cameras/d405.json.\
이미 있는 출력은 덮어쓰지 않으므로 재생성에는 새 출력 경로 필요.

```bash
python3 scripts/assets/build_asset.py --asset d405
python3 scripts/assets/render_asset_previews.py --asset assets/tools/needle/with_camera/v03/needle_camera.blend --camera Mount_Rear_View --output outputs/tools/needle/with_camera/v03/mount_rear.jpg
```

## 바늘 단독 추출과 버전 관리

config/tools/needle/needle_standalone.json에서 카메라 컬렉션과 그 자손을 제외하여 바늘 단독 파일을 생성.\
공통 내보내기의 exclude_collections 옵션을 사용하며 별도 일회성 실행 파일은 추가하지 않음.\
standalone과 with_camera는 assets 및 outputs 아래에서 같은 버전 구조를 사용.

```bash
python3 scripts/assets/build_asset.py --export-scenes config/tools/needle/needle_standalone.json
python3 scripts/assets/render_asset_previews.py --asset assets/tools/needle/standalone/v01/needle.blend
```

## 전체 장면과 카메라 영상 합성

--compose-videos는 같은 프레임 수와 fps를 가진 기존 MP4 두 개를 좌우로 합성.\
각 시야를 자르지 않고 1280×720 패널에 맞추고 상단 40px에 이름을 표시.\
출력은 2560×760 H.264이며 불일치하는 프레임 수나 fps는 오류로 처리.\
기존 영상 렌더와 합성 모두 같은 스크립트를 사용.\
프로필의 camera_video_names는 카메라별 기본 영상 파일명을 지정해 전체 영상과의 덮어쓰기를 방지.

```bash
python3 scripts/assets/render_asset_previews.py --asset assets/tools/needle/with_camera/v03/workcell.blend --video
python3 scripts/assets/render_asset_previews.py --asset assets/tools/needle/with_camera/v03/workcell.blend --camera D405_Left --video
python3 scripts/assets/render_asset_previews.py --asset assets/tools/needle/with_camera/v03/workcell.blend --camera D405_Right --video
python3 scripts/assets/render_asset_previews.py --compose-videos outputs/tools/needle/with_camera/v03/workcell_animation.mp4 outputs/tools/needle/with_camera/v03/d405_left_animation.mp4 --labels WORKCELL "D405 LEFT" --output outputs/tools/needle/with_camera/v03/workcell_with_left.mp4
python3 scripts/assets/render_asset_previews.py --compose-videos outputs/tools/needle/with_camera/v03/workcell_animation.mp4 outputs/tools/needle/with_camera/v03/d405_right_animation.mp4 --labels WORKCELL "D405 RIGHT" --output outputs/tools/needle/with_camera/v03/workcell_with_right.mp4
```

## 로봇 시연 한 칸

config/booth/robot_station.json에서 낮은 로봇 받침·5면 테이블·오른쪽 측면 버튼을 설정.\
구현은 src/assets/build_robot_station.py이며 기존 공통 실행기를 사용.

```bash
python3 scripts/assets/build_asset.py --asset robot_station
python3 scripts/assets/render_asset_previews.py --asset assets/booth/robot_station/v01/station.blend --camera Station_Overview --output outputs/booth/robot_station/v01/overview.jpg
```

## 독립 카메라 외형 모델

config/cameras/camera_models.json에서 ZED 2i·D435 원본과 출력 경로를 관리.\
src/assets/build_camera_models.py는 본체 모델만 만들며 센서 설정이나 장면 통합은 수행하지 않음.

```bash
python3 scripts/assets/build_asset.py --asset camera_models
```

카메라 외형의 미리보기 방향은 config/rendering/asset_previews.json의 preview_front_axis·preview_up_axis로 지정.\
ZED 2i와 D435는 -Z 전면·+Y 위쪽을 기준으로 렌더하며 모델 파일은 수정하지 않음.

```bash
python3 scripts/assets/render_asset_previews.py --asset assets/cameras/zed/zed2i/zed2i.blend
python3 scripts/assets/render_asset_previews.py --asset assets/cameras/realsense/d435/d435.blend
```

## 가벽 ZED 시야와 부분 영역 렌더

robot_station의 backdrop 설정으로 가벽·장착 구조·ZED 좌우 시점을 구성.\
카메라 영상은 해당 ZED Scene을 함께 지정하여 16:9 광학 시야를 유지.\
--crop은 왼쪽 아래를 원점으로 하는 정규화된 이미지 영역을 렌더하며 카메라 위치나 렌즈를 바꾸지 않음.\
video_resolution은 원래 종횡비를 유지하는 동영상 출력 크기를 지정.

```bash
python3 scripts/assets/render_asset_previews.py --asset assets/booth/robot_station/v02/station.blend --scene ZED_Left_View --camera ZED_Left --frame 84 --crop .40 .30 .72 .70 --output outputs/booth/robot_station/v02/zed_work_detail.jpg
```

## 기울인 D405와 꺾인 브래킷

바늘 끝을 향해 기울인 D405를 툴 앞면 또는 뒷면에 꺾인 브래킷으로 체결.\
구현은 src/assets/build_needle_angled_camera.py 하나이며 장착 면·거리·각도·사이클은 버전별 설정 파일에서 관리.\
v03 장면에서 시작해 브래킷·카메라 자세·로봇 사이클을 다시 만들고 가림·간섭을 검사.

```bash
python3 scripts/assets/build_asset.py --asset needle_angled_camera --config config/tools/needle/needle_camera_v04.json
python3 scripts/assets/build_asset.py --asset needle_angled_camera --config config/tools/needle/needle_camera_v05.json
python3 scripts/assets/build_asset.py --asset needle_angled_camera --config config/tools/needle/needle_camera_v06.json
python3 scripts/assets/render_asset_previews.py --asset assets/tools/needle/with_camera/v04/workcell.blend --stereo D405_Left D405_Right
python3 scripts/assets/render_asset_previews.py --asset assets/tools/needle/with_camera/v04/workcell.blend --camera D405_Left --frame 84 --output outputs/tools/needle/with_camera/v04/work_left.jpg
```

v06은 src/assets/needle_gripper_stack.py에서 공식 RG2 관절 형상을 가져와 F/T·홀더 후보를 구성.\
설정의 `tool_stack: ft_rg2_needle`과 `gripper_asset`으로 선택하며 v04/v05의 기존 빌드 경로는 유지.\
TCP·임시 payload·카메라와 닫힌 그리퍼의 간섭 검사를 추가하고 편집 모델과 USD를 함께 저장.

실행 중 프로세스 확인은 ROS 2 CLI 데몬(ros2cli.daemon)을 제외.\
이 데몬은 Isaac Sim의 Python으로 실행되지만 GPU를 사용하지 않음.

## 부스 부품 라이브러리 추출

`include_objects`로 객체 이름이나 와일드카드 패턴을 지정하여 전체 장면에서 필요한 부품만 추출.\
각 패턴은 실제 객체와 일치해야 하며 선택 밖 부모·제약이 있는 객체는 오류로 처리.\
`pivot_object`는 본체 중심을 원점으로, `pivot_mode: base_center`는 바닥 중심을 원점으로 사용.\
지정하지 않으면 형상 범위 중심을 원점으로 사용.\
`root_name`의 최상위 Empty와 컬렉션을 만들고 선택 프레임의 정적 자산으로 저장.\
`export_usd: true`이면 같은 이름의 USD와 출처·원점·치수 메타데이터도 생성.\
서울 캐릭터 등 투명 도안은 `cutout_objects`로 지정하여 USD의 컷아웃 투명도를 보존.\
기본적으로 기존 파일은 덮어쓰지 않으며 갱신에는 프로필의 `update_existing: true`를 명시.

```bash
python3 scripts/assets/build_asset.py --export-scenes config/booth/banquet_component_exports.json
```

부품 목록과 사용법은 `assets/booth/components/README.md` 참조.\
전체 부스 원본은 수정하지 않으며 Blender에는 실제 사용하는 이미지·폰트만 포함.\
USD에는 같은 버전 폴더의 텍스처를 상대 경로로 연결.

## 여러 자산 순차 미리보기

`--batch-config`는 `assets` 배열에 지정한 자산들을 순서대로 렌더링.\
각 항목의 `asset`·`output_dir`·`output_names`로 입력과 결과를 지정.\
`preview_angles`는 단일 미리보기의 방위각·고도각이며 기본값은 `[35, 40]`.\
`preview_resolution`은 단일 미리보기 해상도이며 기본값은 `[1200, 1000]`.\
부품 상태별 JPG는 각 버전 출력 폴더에 저장.

```bash
python3 scripts/assets/render_asset_previews.py --batch-config config/rendering/booth_components_v01.json --single
```

기존 부스의 툴만 교체할 때는 부스 설정의 `update_scope: robot_hardware`와 `update_existing: true`를 사용.\
현재 `banquet.blend`의 장식을 유지하고 설정의 `needle_workcell`에서 툴·로봇 자세를 가져와 세 작업대에 배치.\
기존 모니터 텍스처와 같은 경로의 Blender·USD·미리보기를 갱신하고 비하드웨어 객체의 형상·로컬 변환 보존을 검사.

## 기존 모니터 표정 수정

`monitor_expressions` 범위는 설정의 `expression_targets`에 지정한 기존 Blender·USD 파일에서 표정만 갱신.\
눈높이·대칭·눈물 형태는 `design.monitors.expression_style`로 관리하며 다른 객체의 형상과 배치를 보존.

```bash
.venv/bin/python scripts/assets/build_asset.py --asset banquet_booth \
  --config config/booth/banquet_booth_v03.json \
  --update-scope monitor_expressions

.venv/bin/python scripts/calibration/run_calibration.py preview
```

`preview`는 전체 장면과 E-STOP·FAIL 확대 이미지만 갱신.\
캘리브레이션 입력 영상·보정값·검증 기록은 변경하지 않음.

## 개인 자산 저장 경로와 읽기 전용 검사

대용량 자산은 외부 드라이브에 유지하고 기존 `assets/...` 연결을 그대로 사용한다.\
검사 명령은 자산·심볼릭 링크·기존 실행 설정을 변경하지 않는다.\
현재 D드라이브 연결에서 개인 설정만 생성하려면 다음 명령을 실행한다.

```bash
python3 scripts/assets/check_assets.py --init-local
python3 scripts/assets/check_assets.py
python3 scripts/assets/check_assets.py --json
```

`--init-local`은 전체 `assets` 루트 링크 또는 종류별 기존 링크에서 공통 저장 루트를 추론한다.\
연결이 없거나 끊어졌거나 서로 다른 루트를 사용하면 생성하지 않는다.\
기존 개인 설정도 덮어쓰지 않는다.\
기본 검사에서 실패하면 종료 코드는 1이며, 드라이브 마운트와 연결 또는 개인 설정을 확인한다.

- `config/assets/paths.local.json`: 개인별 절대 저장 경로이며 Git에서 제외한다.
- `config/assets/paths.example.json`: 다른 참여자가 복사해 사용할 경로 설정 예시다.
- `config/assets/storage.json`: 공통 외부 폴더와 필수 자산·검사할 설정 파일 목록이다.

새 참여자는 `paths.example.json`을 `paths.local.json`으로 복사하고 `roots.external_assets`를 자신의 실제 자산 루트로 변경한다.\
개인 설정은 검사 기준이며 경로를 자동 연결하거나 기존 제작 코드의 경로를 덮어쓰지 않는다.\
신규 설정은 `assets` 전체를 외부 루트에 연결하며 `booth`와 이후 추가하는 자산도 외부 디스크에 저장한다.\
`enforce_asset_root: true`는 공통 자산 쓰기 전에 루트 링크를 확인한다.\
`require_external_filesystem: true`는 프로젝트와 다른 파일시스템인지 확인하여 드라이브 미마운트 시 로컬 저장을 막는다.\
이 두 값은 개인 설정에 명시하며 `--init-local`은 기존 링크만 추론하고 정책을 자동 활성화하지 않는다.\
일부 종류만 받은 경우 해당 배포 명세로 검사하고, 전체 작업용 `check_assets.py`의 미설치 자산 보고와 구분한다.\
이 명령은 링크 생성·복사·다운로드·파일 삭제를 수행하지 않는다.\
기존 제작·보정·렌더 명령은 계속 프로젝트 상대 경로를 사용한다.

검사는 외부 루트, 연결 대상 일치, 필수 자산, 지정한 JSON 설정의 명시적 `assets/` 경로와 Git LFS 포인터를 확인한다.\
필수 자산 항목에 `sha256`을 지정하면 그 파일만 전체 해시를 검사한다.\
기본 검사는 대용량 파일을 전부 해시하지 않는다.\
Blender·USD 내부의 모든 텍스처·참조 파일이나 실제 렌더 동작까지 검사하지는 않는다.

```bash
python3 -m unittest discover -s tests/assets -v
```

## 개인 실행 프로그램 경로

Blender·Isaac Sim·ZED Python 경로는 `config/runtime/paths.local.json`의 `executables`에서 개인별로 지정한다.\
이 파일은 Git에서 제외하며 `config/runtime/paths.example.json`을 복사해 사용할 수 있다.\
자산 저장 위치 설정인 `config/assets/paths.local.json`과는 별도다.

실행 파일 선택 순서는 명령행 옵션, 환경변수, 개인 설정, 기본 검색 순서다.\
환경변수는 `BLENDER_BIN`, `ISAAC_PYTHON`, `ZED_PYTHON`이며 `ISAAC_PYTHON`이 없으면 `ISAAC_SIM_DIR/python.sh`를 사용한다.\
기본값은 PATH의 `blender`, 현재 사용자의 `~/isaacsim/python.sh`, `~/zedenv/bin/python`이다.\
명시한 실행 파일이 없으면 다른 프로그램으로 조용히 바꾸지 않고 오류를 반환한다.\
`--help`나 CPU 전용 작업은 사용하지 않는 GPU 실행 파일을 요구하지 않는다.

```bash
python3 scripts/assets/build_asset.py --asset banquet_booth \
  --config config/booth/banquet_booth_v03.json --blender /your/blender
python3 scripts/calibration/run_calibration.py paths \
  --config config/calibration/booth_paths_v03.json \
  --blender /your/blender --isaac-python /your/isaacsim/python.sh
python3 scripts/simulation/run_ros_path_station.py zed-capture --zed-python /your/zedenv/bin/python
```

공통 자산 생성·미리보기·달고나 생성·보정·ROS 작업 명령이 같은 실행 경로 해석기를 사용한다.\
경로 생성과 동작 적용의 하위 프로세스에도 선택한 실행 파일이 전달된다.\
Blender·Isaac의 GPU 프로세스 동시 실행 차단은 기존대로 유지한다.

## 자산 전달과 첫 실행

버전별 배포 파일·SHA-256 검사·신규 PC 설치·최소 데모는 [자산 전달 안내](DELIVERY.md)를 따른다.\
배포 생성은 `release_assets.py create`, 받은 파일 검사는 `release_assets.py verify`를 사용한다.\
이 명령은 기존 작업 자산이나 D드라이브 연결을 교체하지 않는다.
