```text
icra-2027-banquet/                              # 달고나 로봇 작업과 채점 시연 프로젝트
├── assets/                                    # 재사용할 모델·장면·재질·보정 자료
│   ├── robots/                                # 로봇 모델
│   │   └── doosan_m1013/                       # M1013 URDF와 부품 형상
│   ├── cameras/                               # 카메라 모델과 관련 자료
│   │   ├── zed/                               # ZED 2i 외형과 보정 자료
│   │   └── realsense/                         # RealSense D405·D435 모델
│   ├── dalgona/                               # 달고나 모델·텍스처·제작 정보
│   │   ├── intact/                            # 온전한 달고나
│   │   └── broken/                            # 깨진 달고나
│   ├── tools/                                 # 작업 도구와 고정 장치
│   │   ├── needle/                            # 바늘 도구와 손목 카메라 장착 구성
│   │   └── fixtures/                          # 달고나 고정틀
│   └── booth/                                 # 작업 공간과 행사 부스 장면
│       ├── robot_station/                     # 로봇 작업 공간 한 세트
│       ├── scoring_zone/                      # 사람의 달고나 작업 채점 공간
│       └── banquet/                           # 로봇 스테이션과 채점대를 합친 전체 부스
├── config/                                    # 코드와 분리한 크기·배치·경로·실행 설정
│   ├── booth/                                 # 스테이션·채점대·부스 배치 설정
│   ├── cameras/                               # 카메라 모델과 장착 설정
│   ├── dalgona/                               # 달고나 사진·치수·모델 생성 설정
│   ├── tools/                                 # 바늘 도구와 고정틀 제작 설정
│   ├── path/                                  # 경로 추출과 경로 적용 실험 설정
│   └── rendering/                             # 모델 미리보기 렌더링 설정
├── scripts/                                   # 사용자가 실행하는 공통 진입점
│   ├── assets/                                # 모델 제작과 미리보기 실행 스크립트
│   ├── camera_sdk/                            # 카메라 SDK를 사용하는 실행 스크립트
│   │   └── d405_sdk_point.py                  # D405 깊이 영상의 중앙 픽셀을 3D 좌표로 변환
│   ├── tests/                                 # 자동 검증 코드
│   ├── build_dalgona.py                        # 사진과 측정 치수로 달고나 모델 생성
│   ├── open_banquet_isaac.py                   # Isaac Sim에서 부스 열기·화면 및 영상 저장
│   └── run_ros_path_station.py                 # 측정 경로 기반 스테이션 제작·렌더 실행
├── src/                                       # 실행 스크립트가 사용하는 기능 구현
│   ├── assets/                                # 로봇 작업 공간·카메라·도구 모델 제작 코드
│   ├── dalgona_pipeline/                      # 달고나 사진 처리·형상 생성·변환 코드
│   └── path_experiments/                      # 측정 경로 적용·IK 애니메이션·검증 코드
├── experiment/                                # 개별 실험과 관련 산출물
│   └── path/                                  # 경로 관련 실험
│       └── banquet_umbrella_measured_path_261202/ # 우산 달고나 측정 경로 적용 실험
├── README.md                                  # 프로젝트 폴더 구조 안내
├── PROJECTS.md                                # 프로젝트 목표와 폴더별 관리 규칙
├── AGENTS.md                                  # AI 코딩 도구가 따라야 할 작업 규칙
├── pyproject.toml                             # Python 버전 조건과 필요한 패키지 목록
├── uv.lock                                    # 재현 가능한 설치를 위한 패키지 버전 고정
├── .python-version                            # 사용할 Python 버전 지정
├── .gitignore                                 # Git에서 제외할 파일과 폴더 지정
└── .gitattributes                             # 큰 모델 파일의 Git LFS 관리 설정
```
