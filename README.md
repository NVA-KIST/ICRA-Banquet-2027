# icra-2027-banquet

## 처음 실행하는 순서

1. 아래 Python 환경을 준비한다.
2. [자산 다운로드·해시 검사·외부 디스크 배치](scripts/assets/DELIVERY.md#다운로드와-확인)를 진행한다.
3. 아래 개인 실행 파일 경로를 설정한다.
4. [원본을 보존하는 Blender·Isaac 최소 데모](scripts/assets/DELIVERY.md#최소-데모)를 실행한다.
5. [검증 절차](VALIDATION.md)에 따라 공통 CPU 검사와 필요한 자산·GPU 검사를 실행한다.

자산 배포 버전은 `banquet-assets-20261214-r1`이다.\
코드는 Git으로 받고 대용량 자산은 [팀 배포 폴더](https://drive.google.com/drive/folders/1crliTmphpqia1yQKnjB6hBLpHpmNeXM8)에서 별도로 받는다.\
Ubuntu Google Drive 동기화 앱 없이 브라우저 다운로드로 준비할 수 있다.\
기존 작업 PC의 D드라이브 연결과 개인 설정은 다시 설치하지 않는다.

## Python 환경 준비

새 참여자는 코드를 복제한다.\
대용량 Git LFS 파일은 별도 자산 배포로 받으므로 자동 다운로드를 생략한다.\
이미 작업 중인 저장소에서는 복제 단계를 건너뛴다.

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/NVA-KIST/icra-2027-banquet.git
cd icra-2027-banquet
```

Python 3.12와 uv를 준비한 뒤 프로젝트 루트에서 실행한다.

```bash
uv sync --locked
.venv/bin/python scripts/presentation/sync_media.py --help
```

이미 별도 패키지를 추가해 사용 중인 환경을 유지하려면 `uv sync --locked --inexact`를 사용한다.\
공통 Python 의존성은 `pyproject.toml`에 선언하고 정확한 버전은 `uv.lock`으로 고정한다.\
미디어 갱신에 필요한 `lxml`도 이 환경에 설치된다.

## 개인 실행 파일 경로

`config/runtime/paths.example.json`을 `config/runtime/paths.local.json`으로 복사한다.\
Blender, Isaac Sim Python, ZED Python을 실제 설치 경로로 설정한다.\
개인 설정은 Git에서 제외된다.\
현재 PC에서는 기존 설치 경로를 이 개인 설정에 보존했다.

명령행 옵션이 환경변수보다 우선하며, 환경변수가 개인 설정보다 우선한다.\
개인 설정이 없으면 PATH와 사용자 홈의 기본 설치 위치를 탐색한다.\
존재하지 않는 경로를 명시하면 다른 프로그램으로 대체하지 않고 오류를 보고한다.

자세한 사용 방법은 [자산 작업 안내](scripts/assets/README.md)와 [보정 실행 안내](src/calibration/README.md)를 참고한다.

## 자산 연결 확인

대용량 자산은 외부 드라이브에 두고 프로젝트의 기존 `assets/...` 연결을 사용한다.\
자산 위치 설정과 프로그램 실행 파일 설정은 별도로 관리한다.

```bash
python3 scripts/assets/check_assets.py
```

다른 PC에서는 [개인 자산 경로 설정 안내](scripts/assets/README.md#개인-자산-저장-경로와-읽기-전용-검사)에 따라 자산을 준비한다.\
검사 명령은 자산을 이동하거나 링크를 변경하지 않는다.

## 실행 환경 구분

- 호스트 `.venv`: 이미지 처리, 경로 계산, 검사, GIF와 PPT 갱신.
- Blender Python: `bpy`, `bmesh`, `mathutils`를 사용하는 모델 제작과 내보내기.
- Isaac Sim Python: `isaacsim`, `omni`, `carb`를 사용하는 시뮬레이터 실행.
- ZED와 ROS 환경: ZED SDK의 `pyzed`, ROS의 `rclpy`와 메시지 패키지를 사용하는 장치 촬영.

Blender·Isaac Sim·ZED SDK·ROS는 `uv sync`로 설치되지 않는다.\
Blender에서 USD를 내보내는 작업은 해당 Blender Python에서 `pxr`도 사용할 수 있어야 한다.\
SDK 패키지를 호스트 가상환경에 임의로 섞지 않는다.\
이번 환경 정리는 기존 Blender·Isaac Sim·ZED 설치 내부를 변경하지 않는다.

## 검증 절차

공통 CPU 검사를 한 번에 실행한다.

```bash
.venv/bin/python scripts/run_tests.py
```

이 명령은 Blender·Isaac Sim이나 실물 장치를 실행하지 않는다.\
실제 촬영 자료를 사용하는 보정 검사는 자료가 없으면 건너뜀으로 표시된다.\
건너뜀은 검증 완료가 아니며 실제 자산·GPU 검사는 [검증 절차](VALIDATION.md)를 따른다.\
기존 개별 `unittest discover` 명령도 계속 사용할 수 있다.

[CI 설정](.github/workflows/tests.yml)은 관련 코드와 함께 GitHub에 반영한 뒤 push·PR에서 같은 명령을 실행한다.\
현재 로컬 작업만으로 GitHub 자동 검사나 브랜치 보호가 활성화되지는 않는다.

## 협업 규칙 초안

[협업 규칙](CONTRIBUTING.md)에 코드 리뷰·담당 역할·결과물 채택·자산 배포 절차를 제안했다.\
담당자·필수 승인 인원·공유 권한은 팀에서 확정한다.\
초안 작성으로 실제 권한이나 담당자를 변경하지 않는다.
