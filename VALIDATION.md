# 검증 절차

검사는 공통 CPU 회귀 검사, 실제 자산 검사, 촬영 자료 기반 보정 검사, Blender·Isaac 확인으로 나눈다.\
CPU 검사 통과만으로 렌더 결과나 실제 로봇 동작을 검증했다고 기록하지 않는다.

## 변경별 검사 범위

| 변경 대상 | 실행할 검사 | 추가 확인 |
|---|---|---|
| 공통 Python·개인 경로 설정·의존성 | 공통 CPU 회귀 검사 | 사용한 Python과 잠금 파일 기록 |
| 자산 전달·배치·파일 변경 | CPU 검사와 실제 자산 검사 | 새 배포 버전의 해시 확인 |
| 보정·경로 계산 | CPU 검사와 촬영 자료 기반 검사 | 카메라·보정값·입력 자료가 일치하는지 확인 |
| Blender 모델·재질·카메라·동작 | 위 관련 검사와 Blender 확인 | 필요한 경우 Blender 종료 후 Isaac 확인 |
| USD·Isaac 통합·발표 영상 | 위 관련 검사와 Isaac 확인 | 프레임·카메라·표정·바늘 위치를 확인 |

## 공통 CPU 회귀 검사

[README](README.md)의 Python 환경을 준비한 다음 프로젝트 루트에서 실행한다.

```bash
.venv/bin/python scripts/run_tests.py
```

명령은 `tests/`와 `scripts/tests/` 아래의 `test_*.py`를 폴더별 별도 Python 프로세스에서 실행한다.\
하위 폴더의 테스트를 중복 실행하지 않는다.\
경로 설정, 자산 검사·배포, GIF 변환, 달고나 형상, 테스트 실행기를 검사한다.\
촬영 자료 기반 보정 검사도 발견하지만 자료가 없으면 `skipped`로 표시한다.\
Blender·Isaac Sim·실제 카메라·실물 로봇은 실행하지 않는다.

한 묶음이 실패해도 나머지를 실행하고 마지막에 실패한 묶음과 종료 코드 1을 반환한다.\
테스트 파일이 없거나 검사 묶음에서 테스트 케이스가 하나도 발견되지 않으면 실패한다.\
의도적으로 건너뛴 검사는 통과한 검사 수에 포함하지 않는다.\
기존 개별 `python -m unittest discover` 명령도 사용할 수 있다.

로그를 남길 때는 Bash에서 다음 명령을 실행한다.

```bash
mkdir -p outputs/verification
set -o pipefail
.venv/bin/python scripts/run_tests.py 2>&1 | tee outputs/verification/cpu-tests.log
```

`pipefail`은 로그 저장이 성공해도 테스트 실패를 명령 실패로 유지한다.\
같은 로그 파일은 다음 검사에서 갱신하므로 검토에 필요한 이전 기록은 PR이나 관련 실행 기록에 연결한다.

## 실제 자산 검사

현재 PC의 외부 드라이브를 마운트하고 개인 자산 경로 설정을 준비한다.\
다음 명령은 실제 자산·링크를 읽으며 변경하지 않는다.

```bash
python3 scripts/assets/check_assets.py
python3 scripts/assets/release_assets.py verify \
  --manifest config/assets/releases/banquet-assets-20261214-r2/booth/booth.manifest.json
```

첫 명령은 외부 링크·필수 자산·설정에 명시된 자산 경로를 검사한다.\
두 번째 명령은 booth 배포 명세의 모든 파일 크기와 SHA-256을 검사한다.\
다른 종류도 해당 종류별 명세 경로로 같은 명령을 실행한다.\
현재 작업 파일을 수정했다면 배포 명세와 불일치하는 것이 정상일 수 있다.\
이 경우 이전 파일로 자동 복구하지 말고 변경 내용을 검토한 뒤 새 배포 명세를 만든다.\
자산 검사 성공은 Blender·USD 내부의 모든 참조나 화면 결과가 올바르다는 뜻이 아니다.

## 촬영 자료 기반 보정 검사

다음 검사는 기존 Isaac 촬영 자료를 읽어 CPU에서 실행한다.

```bash
.venv/bin/python -m unittest discover -s tests/calibration -v
```

입력 위치는 `config/calibration/robot_station_v05.json`이 정한다.\
출력 폴더의 `measurements/global.png`와 `measurements/global_shifted.png`, 자산 폴더의 `intrinsics.json`과 `registered_frames.json`이 필요하다.\
자료가 없으면 해당 검사 묶음은 `skipped`이며 보정 검증을 완료한 것으로 기록하지 않는다.\
카메라나 장면을 바꾼 작업은 변경된 조건의 자료로 다시 검사한다.\
기존 자료로 통과한 결과를 새 카메라 조건의 검증으로 사용하지 않는다.

새 촬영이 필요하면 [보정 실행 안내](src/calibration/README.md)를 따른다.\
촬영은 GPU·SDK가 필요한 별도 작업이며 공통 CPU 검사나 CI에서 자동 실행하지 않는다.\
기존 제작·촬영 명령은 자산이나 결과를 갱신할 수 있으므로 검토용 복사본과 출력 경로를 지정한다.

## Blender와 Isaac 확인

[최소 데모 안내](scripts/assets/DELIVERY.md#최소-데모)에 따라 원본을 복사한다.\
기존 자산 원본을 직접 저장하거나 덮어쓰지 않고 `outputs/demo/banquet-v03/scene`에서 확인한다.

1. Blender에서 복사본을 열고 누락된 이미지·폰트·연결 모델이 없는지 확인한다.
2. 시작·중간·마지막 프레임과 변경된 구간에서 세 작업대의 바늘·경로·모니터 표정·툴 부착을 확인한다.
3. 렌더하는 경우 빈 배경을 RGB `(185, 187, 189)`, HEX `#B9BBBD`로 설정하고 모델 재질을 유지한다.
4. Blender GUI와 관련 백그라운드 프로세스가 모두 종료됐는지 확인한다.
5. Isaac Sim에서 데모 복사본을 열고 USD·텍스처 로딩, 타임라인 재생, 카메라 구도와 변경 구간을 확인한다.
6. Isaac Sim을 종료한 뒤 다른 GPU 프로그램을 시작한다.

두 프로그램은 GUI 미리보기도 동시에 GPU에 올리지 않는다.\
판정은 현재 설정의 프레임·좌표·단위·바늘 높이를 기준으로 기록한다.\
저장된 운동학 애니메이션은 실제 힘 제어·충돌 안전·버튼 제어·절삭 성공을 보장하지 않는다.\
실물 로봇 검증은 이 문서와 CI의 범위 밖이다.

## GitHub 자동 검사

[CI 설정](.github/workflows/tests.yml)은 push·pull request·수동 실행에서 공통 CPU 명령을 실행한다.\
Ubuntu 24.04와 Python 3.12를 사용하고 `uv sync --locked`로 의존성을 설치한다.\
개인 경로 설정, D드라이브, Git LFS 대용량 모델, GPU SDK는 요구하지 않는다.\
실제 촬영 자료가 없는 CI에서 보정 검사가 건너뛰어지는 것은 로그에 남는다.

워크플로와 관련 코드·테스트·설정·`pyproject.toml`·`uv.lock`이 GitHub에 반영된 뒤 CI가 실행된다.\
이 설정만으로 필수 리뷰나 병합 차단 규칙이 활성화되지는 않는다.\
저장소 보호 규칙은 팀 합의 후 별도로 설정한다.

## 결과 기록

PR이나 실행 기록에는 다음 항목을 남긴다.

- 코드 커밋과 미커밋 변경 여부.
- 자산 배포 버전과 사용한 설정 파일 경로.
- 실행 명령과 Python·Blender·Isaac 버전.
- 성공·실패·건너뜀·미실행을 구분한 결과.
- GPU 검사를 했다면 확인한 카메라·프레임·바늘 높이와 화면 증거 경로.
- 실패 원인과 남은 확인 사항.

로그·렌더·동영상은 `outputs/`의 관련 작업 폴더에 한 벌만 저장한다.\
모델 의존 텍스처를 검증용 미리보기로 오인해 삭제하지 않는다.
