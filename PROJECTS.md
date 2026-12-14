# Agents & Rules

## Python 실행 환경

프로젝트 루트에서 `uv sync`로 Python 3.12 기반 `.venv/` 생성 및 의존성 설치\
의존성 선언은 `pyproject.toml`, 정확한 패키지 버전은 `uv.lock` 기준\
공유 대상: `pyproject.toml`·`uv.lock`·`.python-version`·`.gitignore`\
`.venv/`는 Git 제외, 각 컴퓨터에서 별도 생성

```bash
uv sync
uv run python experiment/path/run.py --help
uv run python -m unittest discover -s tests/dalgona -p 'test_*.py'
```

잠금 파일 변경 없는 환경 설치: `uv sync --locked`\
패키지 추가: `uv add <패키지명>`\
Blender·Isaac Sim 코드는 각 프로그램의 전용 Python 환경 사용\
ROS 2·ZED SDK·Docker 및 모델 제작용 Docker 이미지는 해당 기능 실행 시 별도 설치\
`reference/`의 외부 프로젝트 환경은 본 환경과 별도 관리

- 프로젝트 목적: ICRA 2027 Banquet 데모
- 프로젝트 목표: ICRA 2027 Banquet에서 로봇의 달고나 작업과 사람의 달고나 작업  scoring을 확인할 수 있도록 함
  - 로봇의 달고나 작업: stereo camera를 이용해 달고나 홈의 path를 추출, 로봇의 달고나 작업 중간중간 카메라로 상태 확인 후 작업 진행
  - 사람의 달고나 작업 scoring: stereo camera를 이용해 사람의 달고나 상태를 확인하고, 다양한 요소를 파악해 점수화 -- VLM 활용

#### 폴더 설정

- assets: 확정된 3D 물체 및 장면 -- booth, cameras, dalgonas, robots, tools | .urdf, .blend 
- config: 코드 변경 없이 실행 조건을 조정하는 설정 파일 -- 입력·출력 경로, 물체 크기, 카메라 배치, 경로 추출 임곗값, 렌더링 옵션 | .json, .yaml
- data: 달고나 이미지, rosabg data 등 실제 물리적으로 측정 가능한 지표들에 대한 raw data
- docs: 규칙, 설명, 진행사항 등에 대한 기록
- experiments: src, scripts 파일 확정 이전의 실험 내용들을 다룰 폴더 -- path, scoring 
- outputs: 확정된 3D 물체 및 장면에 대한 이미지 및 .blend 파일 -- front, diag view
- presentation: lab meeting & doosan meeting을 위한 발표용 ppt 파일 -- 작업을 하면서 계속 업데이트
- reference: robot, path 추출 등 다양하게 활용할 만한 git, paper, project file 등 아카이브 
- scripts: 반복 실행 및 재현을 위한 실행 파일 -- 자산 생성, 렌더링, 경로 추출, 자동 검증 | 검증 코드는 tests/
- src: scripts에서 사용하는 기능 구현 코드 -- 모델 생성, 경로 처리, 채점 등

#### 규칙

1. assets
   - 확정된 재사용 3D 모델·장면·재질·필수 텍스처·보정값·출처 보관
   - Blender와 Isaac Sim 자산은 동일한 버전 폴더에서 관리
   - 모델 의존 파일과 렌더 미리보기 구분(material_0.png·photo_atlas.png 등 모델 의존 텍스처와 원본 참고 이미지)
   - images/·videos/를 만들지 않음
2. config
   - 경로·프레임·숨길 객체 등 자산별 차이와 실행 옵션은 설정 파일로 관리
   - 자산 설정은 booth/·cameras/·dalgona/·tools/로 분류
   - 달고나 설정은 intact/모양/·broken/ 구분
   - 경로 작업은 path/, 공통 미리보기는 rendering/에 배치
   - 설정 내부 자산·데이터·결과 경로는 프로젝트 루트 기준, project_root는 설정 파일 위치 기준
   - 실험 폴더의 공통 설정은 해당 config/ 파일을 가리키는 상대 심볼릭 링크
3. data
   - 실제 촬영 이미지·측정값·원본 ROS bag 보관
   - 촬영 조건·사진 대응 관계·좌표계·단위·측정 출처 함께 기록
   - 새 기하·경로 데이터는 미터·라디안 기준
   - 실측값과 추정값 구분, 미확인 값의 임의 기입 금지
4. docs
   - 문장 또는 설명 단위별 소스 줄 분리
   - 하나의 줄에 한 문장만 적고, ~한다, ~다 등의 어말어미 없이 명사구로 저장
   - 명사구로 끝나는 문장에는 . 적지 않기
   - 연속 설명은 행 끝 역슬래시로 줄바꿈 유지

5. experimets
   - src·scripts에 반영하기 전의 실험 코드·설정·결과 관리
   - 실험 폴더명은 <banquet 목적·목표를 드러내는 작업명>_<날짜> 형식
   - 예시: banquet_umbrella_path_261203
   - 실험별 목적·입력·실행 방법·결과·한계 기록
   - 애니메이션 검증·물리 시뮬레이션·실로봇 검증 구분
   - 실험 내부 폴더 구성
     - config/: 실험 설정, 기존 상위 config/ 설정 사용 시 심볼릭 링크로 연결
     - data/: 실험에 사용한 데이터와 정제한 데이터, 원본·정제본 구분
     - log/: 재현·진행 확인·실패 원인 분석에 필요한 GPU 및 실행 로그
     - output/: 요청한 최종 결과와 반복 실험별 산출물
   - 로그는 실행별로 구분하고 일관된 이름으로 관리
   - 중복 로그·의미 없는 임시 기록의 무분별한 누적 방지
   - 원본 데이터와 재현에 필요한 기록 보존
   - 반복 실험의 설정·로그·결과 간 대응 관계 유지
   - 별도 촬영 폴더가 필요한 경우 capture/보다 대상을 명확히 드러내는 이름 사용
   - 촬영 폴더명 예시: zed_stereo_capture/, dalgona_rgbd_capture/

6. output
   - 렌더 이미지·동영상·생성 모델·실행 로그·검증 산출물 저장
   - front와 diag는 각각 6시점(3열×2행)이며, diag는 front 대비 방위각을 45도 이동
   - 동일 결과의 중복 보관 금지
   - 최종 결과 확인 후 불필요한 임시 파일·렌더 프레임 정리
   - 확정 모델을 assets/로 채택할 때 필수 의존 파일·출처 함께 이동 또는 복사
   - 동영상을 렌더링할 때 배경은 '항상' 밝은 회색으로 할 것
7. presentation
   - 항상 기본 템플릿 기반으로 작성
8. reference
9. scripts
   - 반복 실행과 재현을 위한 공통 실행 진입점 관리
   - 기존 스크립트 확장 우선, 일회성·버전별 실행 파일의 불필요한 추가 금지
   - 자동 검증 코드는 tests/에 배치
   - Blender·Isaac Sim의 동시 GPU 사용 금지 — GUI 미리보기 포함
   - 이전 프로그램과 관련 백그라운드 프로세스의 완전 종료 확인 후 순차 실행
10. src
    - 모델 생성·경로 추출·채점 등 재사용 기능 구현
      - 실행 진입점은 scripts/, 실행 조건은 config/로 분리


