---
name: verify-banquet
description: Verify ICRA banquet CLI workflows, asset delivery, calibration evidence, presentation media and sequential Blender/Isaac GPU previews without changing authored models.
---

# Verify banquet

검증 대상은 공통 Python CLI와 Blender·Isaac Sim 장면이다.\
실물 로봇·힘 제어·절삭 성공은 이 스킬의 검증 범위가 아니다.\
[기능 지도](features/README.md)의 필요한 항목을 선택하고 PASS·FAIL·SKIPPED·NOT RUN을 구분한다.

## Launch

프로젝트 루트에서 시작한다.\
`git rev-parse HEAD`와 `git status --short`를 기록하여 커밋과 미커밋 작업을 구분한다.\
기존 환경이 없으면 `uv sync --locked`로 준비한다.\
기존 환경에 추가 패키지가 있으면 `uv sync --locked --inexact`를 사용한다.\
외부 자산과 개인 실행 파일은 [설치 안내](../../../scripts/assets/DELIVERY.md)를 따른다.

```bash
mkdir -p outputs/verification/branch_audit
.venv/bin/python scripts/run_tests.py > outputs/verification/branch_audit/cpu.log 2>&1
```

종료 코드 0과 `Suites: ..., failed: 0`을 함께 확인한다.\
실제 촬영 자료가 없는 `skipped`는 보정 통과가 아니다.\
이 명령은 GPU 프로그램을 시작하지 않는다.

## Doctor

```bash
.venv/bin/python scripts/assets/check_assets.py --json > outputs/verification/branch_audit/assets.json
```

실제 외부 디스크·필수 자산·링크 검사 결과의 `passed: true`가 자산 기능의 준비 상태다.\
GPU 작업 전에 `nvidia-smi`로 GPU·드라이버·메모리를 기록하고 `/proc/*/cmdline`에서 기존 Blender·Isaac 실행을 확인한다.\
다른 사용자가 연 프로그램을 종료하지 않는다.\
Blender와 Isaac은 GUI까지 포함하여 한 번에 하나만 실행한다.

## Drive

자산을 읽기 전용으로 검증한다.

```bash
.venv/bin/python scripts/assets/release_assets.py verify \
  --manifest config/assets/releases/banquet-assets-20261214-r2/booth/booth.manifest.json \
  > outputs/verification/branch_audit/booth_release.json
```

출력 `passed: true`와 실제 파일 수를 확인한다.\
수정한 개발 자산이 배포와 다르면 불일치를 보고하며 자동 복원하지 않는다.

Blender GPU 캡처는 기존 공통 진입점과 검증 프로필을 사용한다.

```bash
.venv/bin/python scripts/assets/render_asset_previews.py \
  --captures config/verification/banquet_blender.json \
  > outputs/verification/branch_audit/blender.log 2>&1
```

`CAPTURE_DEVICE GPU`, 종료 코드 0, 프로필의 6개 JPG 및 `capture_manifest.json`을 확인한다.\
빈 배경은 `#B9BBBD`이며 모델의 재질·조명은 유지한다.\
실패·외부 종료가 있으면 성공으로 간주하지 않는다.\
진단 로그를 보존한 뒤 해당 프로그램이 완전히 종료됐는지 확인한다.

CPU와 두 GPU 프로그램을 한 번에 검사하려면 [GPU 기능 지도](features/gpu.md)의 `scripts/run_tests.py --gpu`를 사용한다.\
Blender 종료 후에만 Isaac을 시작한다.\
Isaac이 수정하는 USD 통합 레이어는 검증 사본이어야 한다.

## Evidence

증거는 `outputs/verification/branch_audit/`에 저장한다.\
실행 명령·커밋·미커밋 변경 여부·버전·설정·종료 코드와 로그를 함께 기록한다.\
GPU는 실제 이미지, 사용 장치, 카메라·프레임, USD 누락 의존성 목록을 확인한다.\
이미지를 직접 보고 바늘·경로·모니터·전체 배치를 검사한다.\
프로세스 시작 또는 파일 생성만으로 정상 동작을 주장하지 않는다.\
자산 원본의 배포 해시를 실행 전후 비교하고 개인 설정을 변경하지 않는다.\
수정 사항은 `outputs/verification/branch_audit/REPORT.md`에 위치·원인·수정·검사·남은 한계를 기록한다.

## Cleanup

단발 CLI는 종료 코드로 종료를 확인한다.\
중단이 필요하면 이번 실행에서 기록한 PID 또는 프로세스 그룹만 종료한다.\
프로그램 이름으로 일괄 종료하지 않는다.\
통합 `--gpu` 명령은 자신이 만든 임시 모델 폴더만 자동 제거한다.\
실행 로그·JPG·JSON·보고서는 삭제하지 않는다.\
정리 후 증거 파일이 존재하는지 다시 확인한다.

## Helpers

새 전용 실행기는 추가하지 않는다.\
CPU는 `scripts/run_tests.py`, 자산은 `scripts/assets/check_assets.py`와 `release_assets.py`, 렌더는 `render_asset_previews.py`와 `open_banquet_isaac.py`를 사용한다.\
자산별 차이는 `config/verification/banquet_blender.json`과 임시 Isaac 설정으로 관리한다.\
코드 변경 후에는 `/pstack:maintain-verification-skill`로 기능 지도를 갱신한다.
