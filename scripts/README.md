# Commands

프로젝트 루트에서 실행한다.\
실제 구현은 `src/`, 작업별 설정은 `config/`에 둔다.

| Directory | Purpose |
| --- | --- |
| `assets/` | 자산 제작·렌더·검사·배포 |
| `simulation/` | Isaac 부스 실행·ROS 연동 시뮬레이션 |
| `calibration/` | 작업 평면 보정·확인 활동·경로 및 궤적 생성 |
| `presentation/` | 발표자료 포맷·영상 갱신 |

## Entry points

```bash
.venv/bin/python scripts/assets/build_dalgona.py --help
.venv/bin/python scripts/calibration/run_calibration.py --help
.venv/bin/python scripts/simulation/run_ros_path_station.py --help
.venv/bin/python scripts/simulation/open_banquet_isaac.py --help
```

`open_banquet_isaac.py`의 실제 시뮬레이션은 Isaac Python으로 실행한다.\
`--help`는 SDK나 GPU를 시작하지 않는다.\
이전 `scripts/` 최상위 경로는 제거했으므로 개인 명령과 외부 자동화도 새 위치를 사용한다.

## Validation

```bash
.venv/bin/python scripts/run_tests.py
.venv/bin/python scripts/run_tests.py --gpu
```

전체 검사 명령은 최상위에 유지한다.\
테스트는 `tests/`로 통합했고 달고나 형상 검사는 `tests/dalgona/`에 있다.\
GPU 실행 조건과 증거 저장은 [검증 절차](../docs/VALIDATION.md)를 따른다.
