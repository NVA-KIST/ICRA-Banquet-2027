# Verification and branch integration

검증일: 2026-12-14.\
대상: 최신 main과 hyeonjin 작업의 통합.

## Changes

- `scripts/run_tests.py --gpu`: CPU → 자산 검사 → Blender → Isaac 순차 실행.
- `src/verification.py`: 실행별 증거 폴더, 단계 실패 전파, 원본을 보존하는 임시 모델 사본과 정리.
- `scripts/simulation/open_banquet_isaac.py`: 외부 디스크 경로 기록 오류와 검증 실패 시 종료 코드 0 문제 수정.
- `scripts/assets/render_asset_previews.py`: GPU 명시 시 CPU 대체 방지와 중복 초기화 제거.
- `src/assets/storage.py`: 내부 심볼릭 링크를 통한 외부 자산 루트 이탈 차단.
- `src/presentation/media.py`: 명시한 교체 영상이 없을 때 이전 영상으로 대체하지 않고 실패 처리.
- `.cursor/skills/verify-banquet/`: 반복 검증용 실행 방법과 기능 지도.

hyeonjin 고유 렌더 설정·PPT 포맷 코드·실험 실행 코드는 병합에 포함했다.\
충돌에서는 main의 최신 개인 경로 분리·자산 정책·GIF 실패 처리와 이번 검증 수정을 유지했다.\
assets·새 렌더 출력·개인 설정은 병합 파일 목록에서 제외했다.\
이전 커밋 이력 자체를 삭제하거나 재작성하지는 않았다.

## Results

공통 CPU: 69개 통과, 6묶음 실패 0.\
기존 촬영 자료 기반 보정 4개를 포함하며 실물 장치의 신규 촬영은 아니다.\
GPU 없는 GitHub CI에서는 보정 자료 부재가 skipped로 표시될 수 있다.\
booth r2 배포 해시: 185개 일치.

실제 통합 `--gpu` 실행: 자산 PASS, Blender GPU PASS, Isaac FAIL.\
Isaac R01 밝기 평균 12.26이 기존 허용 범위 15–230을 벗어나 종료 코드 1을 반환했다.\
로그·실패 이미지는 보존되고 임시 모델 사본은 정리되었다.\
이전 별도 실행에서는 Isaac 6장 캡처가 성공했지만 조명 차이의 원인은 확정되지 않았다.\
이 PR은 GPU 검증을 통합하며 해당 조명 문제를 해결했다고 주장하지 않는다.

GPU 환경: RTX 3090, Blender 5.3.1, Isaac Sim 6.2.0-rc.14.\
전체 영상·실물 로봇·힘 제어·충돌 안전·실시간 카메라는 검증하지 않았다.\
복구한 개별 렌더 프로필 전체를 재렌더한 것은 아니다.

## Commands and evidence

```bash
.venv/bin/python scripts/run_tests.py
.venv/bin/python scripts/run_tests.py --gpu
```

GPU 증거는 실행 때 출력되는 `outputs/verification/gpu-*/`에 저장된다.\
이번 로컬 실행은 `outputs/verification/gpu-2zppnc24/summary.json`과 같은 폴더의 로그·이미지에 기록했다.\
증거 파일은 대용량 결과물로 Git에 추가하지 않았다.\
실행과 판정 기준은 [검증 절차](VALIDATION.md)를 따른다.
