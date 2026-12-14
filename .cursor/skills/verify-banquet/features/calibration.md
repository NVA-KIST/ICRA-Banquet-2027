# Calibration

## Sub-features

작업 평면 정합, 독립 검증 마커, 관측 변화 시 재보정, 잘못된 마커·해상도·유효기간 거부.

## How to get to it (user POV)

`.venv/bin/python -m unittest discover -s tests/calibration -v`를 실행한다.

## Driving it with CLI

`config/calibration/robot_station_v05.json`의 asset_dir와 output_dir를 확인한다.\
`measurements/global.png`와 `global_shifted.png`, `intrinsics.json`과 `registered_frames.json`이 있어야 한다.\
네 검사가 통과하면 해당 저장 자료에 대한 검증으로 기록한다.\
자료가 없으면 SKIPPED로 기록하고 새 촬영 성공으로 대체하지 않는다.

## Gotchas

기존 RGB 재검증은 새 장면 캘리브레이션이나 손목 hand-eye 실측을 증명하지 않는다.\
`run_calibration.py`의 일부 명령은 자산을 수정하므로 원본에 무작정 실행하지 않는다.
