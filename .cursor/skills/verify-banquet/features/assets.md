# Asset delivery

## Sub-features

외부 저장 경로 검사, 종류별 압축 생성·검증, 미연결 드라이브와 경로 이탈 거부.

## How to get to it (user POV)

`scripts/assets/check_assets.py`와 `scripts/assets/release_assets.py`를 사용한다.

## Driving it with CLI

스킬 본문의 doctor와 booth 명세 검사 명령을 실행한다.\
`passed: true`와 명세의 파일 수를 확인하고 원본 파일은 갱신하지 않는다.\
배포 생성 검사에는 별도 임시 fixture와 새 출력 폴더를 사용한다.\
`create --group booth`가 미선택 종류 없이 성공하고 `verify`가 변조를 검출하는지는 `tests/assets/test_releases.py`에서 확인한다.\
루트·하위 링크 이탈과 미마운트 거부는 `tests/assets/test_storage.py`로 재현한다.

## Gotchas

`paths.local.json`은 Git에서 제외한 개인 설정이다.\
설정하지 않은 PC에서 외부 디스크 정책을 자동 강제했다고 주장하지 않는다.\
출력이나 이전 배포를 임의로 덮어쓰지 않는다.
