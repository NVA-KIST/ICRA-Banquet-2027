# Banquet 달고나 경로 실험

로봇 달고나 작업을 위한 합성 스테레오 평가와 실제 ZED 기반 경로 추출 실험\
실험명 형식: banquet 목적·목표를 드러내는 작업명_최초 실험 날짜

| 실험 | 목적 | 안내 |
|---|---|---|
| banquet_umbrella_synthetic_path_261129 | 알려진 홈 형상에서 스테레오 복원·중심선 추출 평가 | [실험 설명](banquet_umbrella_synthetic_path_261129/README.md) |
| banquet_umbrella_measured_path_261202 | 실제 ZED 촬영·우산 경로 추출·로봇 경로 추종 시각화 | [실험 설명](banquet_umbrella_measured_path_261202/README.md) |

## 공통 코드

- [run.py](run.py): geometry·render·evaluate·validate·real-path 실행 진입점
- [src/geometry.py](src/geometry.py): 합성 홈 기하와 기준 중심선 생성
- [src/render_stereo.py](src/render_stereo.py): Blender 스테레오 영상과 광축 깊이 정답 생성
- [src/evaluate.py](src/evaluate.py): 깊이 복원·중심선 후보 추출·합성 정답 비교
- [src/validate.py](src/validate.py): 저장 결과의 기하·투영·깊이·지표 검증
- [src/real_path.py](src/real_path.py): 실제 ROS bag 기반 경로 추출
- [../../pyproject.toml](../../pyproject.toml): 프로젝트 공통 Python 의존성
- [../../uv.lock](../../uv.lock): 재현용 패키지 버전 잠금
- [requirements.txt](requirements.txt): 기존 pip 설치용 경로 실험 최소 패키지 목록

## Python 환경

프로젝트 루트에서 `uv sync` 실행 후 `uv run`으로 기존 진입점 사용\
Python 3.12 기반 `.venv/`, Blender·Isaac Sim 전용 Python과 별도 관리

```bash
uv sync
uv run python experiment/path/run.py --help
```

## 저장 규칙

- config/: 실험 설정, 기존 상위 설정은 심볼릭 링크
- data/: 사용한 원본·정제 데이터
- log/: 실행별 설정·진행·오류·검증 기록
- output/: 추출 결과·장면·영상·평가 산출물
- 원본 촬영 폴더: data/zed_stereo_capture/
- Blender·Isaac Sim의 GUI 및 렌더 프로세스 동시 GPU 사용 금지

공통 실행기 사용 시 log/YYMMDD_HHMMSS_ffffff/에 설정 사본·실행 명령·종료 코드·단계별 로그 저장\
실험 날짜는 원래 수행일 유지, 폴더 정리 날짜는 로그에 별도 기록

## 이동 기록

[프로젝트 이동·복사 기록](../../docs/organization_manifest.json)의 path_experiment_reorganization 항목\
정리 전 설명·해시 기록은 각 실험의 log/organization_261203/에 보존
