# GPU scenes

## Sub-features

CPU 후 자산 검사, Blender OptiX 캡처, Isaac RTX USD 로딩·타임라인·캡처와 임시 모델 사본 정리.

## How to get to it (user POV)

프로젝트 루트에서 `.venv/bin/python scripts/run_tests.py --gpu`를 실행한다.\
기본 명령은 CPU만 실행하므로 GPU 없는 CI에서도 사용할 수 있다.

## Driving it with CLI

```bash
.venv/bin/python scripts/run_tests.py --gpu
```

`config/verification/gpu.json`이 기존 렌더 진입점에 전달할 설정을 정한다.\
개인 실행 파일은 기존 runtime 설정을 사용한다.\
CPU·자산·Blender·Isaac 순서이며 앞 단계 실패 시 다음 GPU 프로그램을 시작하지 않는다.\
기존 GPU 프로그램이 있으면 실패하고 사용자의 프로그램을 종료하지 않는다.

출력된 `GPU evidence:` 폴더에서 `summary.json`의 PASS와 각 단계 PASS를 확인한다.\
Blender·Isaac 각각 여섯 JPG를 열어 바늘·툴·모니터·배치를 확인한다.\
Isaac의 `validation.json`에서 미해결 참조가 없고 애니메이션이 있는지 확인한다.\
자동 검사는 이미지 디코딩까지이며 외관과 전체 프레임의 정확성을 보장하지 않는다.

## Gotchas

Blender는 원본을 읽기만 하고 Isaac은 자산 디스크의 고유 임시 사본만 수정한다.\
사본은 성공·실패 후 자동 정리되며 로그·설정·JPG·JSON은 outputs에 남는다.\
실행마다 새 증거 폴더를 사용하여 이전 성공 파일과 섞이지 않는다.\
GPU가 없을 때 CPU 렌더로 대체하지 않는다.\
간헐적으로 어두운 Isaac 렌더가 관찰되었으므로 실패 로그와 화면을 보존하고 재실행 성공으로 실패를 지우지 않는다.\
실물 로봇·실시간 카메라·접촉·힘 제어는 검증 범위 밖이다.
