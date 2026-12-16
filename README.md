# icra-2027-banquet


[협업](.github/CONTRIBUTING.md) · [검증 절차](docs/VALIDATION.md) · [2026-12-14 검증 기록](docs/VERIFICATION_REPORT.md)

## Demo Overview

ICRA 2027 Banquet에서 로봇의 달고나 작업과 참가자의 달고나 결과 채점을 시연하는 프로젝트

- 로봇 시연 목표 — Stereo Camera로 달고나 홈의 경로 추출 및 작업 중간 상태 재촬영
- 참가자 채점 목표 — Stereo Camera로 촬영한 달고나 상태를 여러 항목으로 평가하고 VLM으로 점수 산출

## Getting Started

1. 아래 Python 환경을 준비
2. [자산 다운로드·해시 검사·외부 디스크 배치](scripts/assets/DELIVERY.md#다운로드와-확인)를 진행
3. 아래 개인 실행 파일 경로를 설정
4. [원본을 보존하는 Blender·Isaac 최소 데모](scripts/assets/DELIVERY.md#최소-데모)를 실행
5. [검증 절차](docs/VALIDATION.md)에 따라 공통 CPU 검사와 필요한 자산·GPU 검사를 실행


자산 배포 버전은 `banquet-assets-20261214-r2`\
코드는 Git으로 받고 대용량 자산은 [팀 배포 폴더](https://drive.google.com/drive/folders/1WLBk-sNTbL7vqr6G_fYynZ1LRv8MS5ow)에서 별도로 다운\
Ubuntu Google Drive 동기화 앱 없이 브라우저 다운로드로 준비 가능\
종류별 `booth`, `tools`, `dalgona`, `robots`, `grippers`, `cameras` 중 필요한 것만 다운로드\
완성 부스 최소 데모는 `booth` 묶음을 사용\
자산 재제작에는 설정에서 참조하는 입력 종류도 필요\
기존 작업 PC의 D 드라이브 연결과 개인 설정은 재설치하지 않음



## Project Layout

| 경로 | 용도 |
|---|---|
| `scripts/` | 자산 생성·렌더링·검증 등 반복 실행 명령 |
| `src/` | 모델 생성·경로 처리·채점 등 재사용 기능 |
| `tests/` | 자동 검증 코드 |
| `config/` | 입출력 경로, 물체 크기, 카메라 배치, 경로 추출 임곗값, 렌더링 옵션 |
| `assets/` | 확정된 3D 모델·장면과 필수 의존 파일을 보관하는 외부 저장소 연결 |
| `data/` | 촬영 이미지, 측정값, 원본 ROS bag |
| `experiment/` | 공통 코드로 반영하기 전 경로 추출·채점 등의 실험 기록 |
| `outputs/` | 생성 모델, 렌더 이미지·영상, 실행 로그, 검증 결과 |
| `docs/` | 공유 작업 규칙·검증 문서와 로컬 설계·작업 기록 |
| `presentation/` | Lab Meeting 및 Doosan Meeting 발표 자료 |
| `reference/` | 로봇·경로 추출 관련 외부 코드, 논문, 참고 프로젝트 |

`experiment/`와 `docs/`의 개인 설계·작업 기록은 로컬 관리 대상이므로 새로 복제한 저장소에는 없을 수 있음

## Python Setup

새 참여자는 코드를 복제\
대용량 Git LFS 파일은 별도 자산 배포로 받으므로 자동 다운로드를 생략\
이미 작업 중인 저장소에서는 복제 단계를 건너뜀

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/NVA-KIST/icra-2027-banquet.git
cd icra-2027-banquet
```

Python 3.12와 uv를 준비한 뒤 프로젝트 루트에서 실행

```bash
uv sync --locked
.venv/bin/python scripts/presentation/sync_media.py --help
```

이미 별도 패키지를 추가해 사용 중인 환경을 유지하려면 `uv sync --locked --inexact`를 사용\
공통 Python 의존성은 `pyproject.toml`에 선언하고 정확한 버전은 `uv.lock`으로 고정\
미디어 갱신에 필요한 `lxml`도 이 환경에 설치

### Development

- 공통 환경 파일 — `pyproject.toml`, `uv.lock`, `.python-version`, `.gitignore`
- 기기별 `.venv/` 생성 및 Git 추적 제외
- 의존성 추가 시 `uv add <패키지명>`, 잠금 파일 갱신을 허용한 환경 동기화 시 `uv sync` 사용
- `reference/`의 외부 프로젝트는 별도 환경에서 관리
- Docker 및 모델 제작용 이미지는 해당 기능 사용 시 별도 준비
- 로컬 경로 실험이 있는 경우에만 `uv run python experiment/path/run.py --help`로 옵션 확인

## Local Runtime Paths

`config/runtime/paths.example.json`을 `config/runtime/paths.local.json`으로 복사\
Blender, Isaac Sim Python, ZED Python을 실제 설치 경로로 설정\
개인 설정은 Git에서 제외\

명령행 옵션이 환경변수보다 우선하며, 환경변수가 개인 설정보다 우선\
개인 설정이 없으면 PATH와 사용자 홈의 기본 설치 위치를 탐색\
존재하지 않는 경로를 명시하면 다른 프로그램으로 대체하지 않고 오류를 보고

자세한 사용 방법은 [자산 작업 안내](scripts/assets/README.md)와 [보정 실행 안내](src/calibration/README.md)를 참고

## Asset Storage

모든 자산은 외부 드라이브에 두고 프로젝트의 `assets` 전체를 심볼릭 링크로 연결\
새 자산도 같은 외부 루트에 생성\
`enforce_asset_root`와 `require_external_filesystem`을 켜면 공통 자산 쓰기 명령은 드라이브 미연결·잘못된 링크를 감지해 중단\
모델과 개인 디스크 링크는 Git에서 제외\
렌더 이미지·영상·실행 기록은 `outputs/`에 저장\
자산 위치 설정과 프로그램 실행 파일 설정은 별도로 관리

```bash
python3 scripts/assets/check_assets.py
```

다른 PC에서는 [개인 자산 경로 설정 안내](scripts/assets/README.md#개인-자산-저장-경로와-읽기-전용-검사)에 따라 자산을 준비\
검사 명령은 자산을 이동하거나 링크를 변경하지 않음

## Runtime Environments

- 호스트 `.venv`: 이미지 처리, 경로 계산, 검사, GIF와 PPT 갱신
- Blender Python: `bpy`, `bmesh`, `mathutils`를 사용하는 모델 제작과 내보내기
- Isaac Sim Python: `isaacsim`, `omni`, `carb`를 사용하는 시뮬레이터 실행
- ZED와 ROS 환경: ZED SDK의 `pyzed`, ROS의 `rclpy`와 메시지 패키지를 사용하는 장치 촬영

Blender·Isaac Sim·ZED SDK·ROS는 `uv sync`로 설치되지 않음\
Blender에서 USD를 내보내는 작업은 해당 Blender Python에서 `pxr`도 사용할 수 있어야 함\
SDK 패키지를 호스트 가상환경에 임의로 섞지 않음\


## Validation

공통 CPU 검사를 한 번에 실행

```bash
.venv/bin/python scripts/run_tests.py
```

이 명령은 Blender·Isaac Sim이나 실물 장치를 실행하지 않음\
실제 촬영 자료를 사용하는 보정 검사는 자료가 없으면 건너뜀으로 표시됨\
건너뜀은 검증 완료가 아니며 실제 자산·GPU 검사는 [검증 절차](docs/VALIDATION.md)를 따름\
기존 개별 `unittest discover` 명령도 계속 사용 가능

달고나 테스트만 실행할 경우 `uv run python -m unittest discover -s tests/dalgona -p 'test_*.py'` 사용

[CI 설정](.github/workflows/tests.yml)은 push·PR에서 같은 명령을 실행\
GPU가 있는 PC에서는 같은 명령에 `--gpu`를 추가해 CPU → 자산 검사 → Blender → Isaac을 순서대로 실행

```bash
.venv/bin/python scripts/run_tests.py --gpu
```

GPU 프로그램이 이미 실행 중이거나 SDK·자산이 없으면 실패로 보고하며 CPU로 대체하지 않음\
모델 사본은 자산 디스크에 임시 생성하고 자동 정리하며 원본은 유지\
화면·로그·결과는 `outputs/verification/gpu-*/summary.json`과 같은 폴더에 보존\
GitHub CI는 기본 CPU 명령을 유지하며 실물 장치 검증은 별도로 수행


## Collaboration Guidelines

[협업 규칙](.github/CONTRIBUTING.md)
