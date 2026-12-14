# CPU regression

## Sub-features

공통 테스트 발견, 폴더별 실행, 실패 집계, 촬영 자료 부족 시 건너뜀.

## How to get to it (user POV)

프로젝트 루트에서 `.venv/bin/python scripts/run_tests.py`를 실행한다.

## Driving it with CLI

표준 출력·오류를 `outputs/verification/branch_audit/cpu.log`에 저장한다.\
종료 코드와 각 묶음의 실행 수·실패·건너뜀을 확인한다.\
`failed: 0`이어도 건너뛴 기능은 별도로 기록한다.

## Gotchas

`.venv`는 Python 3.12 환경이어야 한다.\
CI 환경과 실제 RGB 자료가 있는 PC의 검사 수는 다를 수 있다.\
GPU·장치는 실행하지 않는다.
