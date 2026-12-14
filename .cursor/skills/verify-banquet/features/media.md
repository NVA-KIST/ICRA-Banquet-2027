# Presentation media

## Sub-features

지정 영상 교체, 1.5배속 GIF, 일괄 변환 실패 시 PPT·MP4·GIF 원본 유지.

## How to get to it (user POV)

`scripts/presentation/sync_media.py --help`에서 실행 옵션을 확인한다.

## Driving it with CLI

`.venv/bin/python -m unittest discover -s tests/presentation -v`로 실제 FFmpeg와 임시 PPT fixture를 사용한다.\
첫 변환·뒤 변환 실패 및 명시적 교체 파일 누락 시 모든 파일 해시가 유지되는지 확인한다.\
기존 사용자 발표자료에 이 검사를 실행하지 않는다.

## Gotchas

이 검사는 변환 실패 이전의 게시 방지를 증명한다.\
전원 장애 중 여러 파일의 완전한 원자적 갱신을 보장하지 않는다.\
누락된 명시적 영상은 오류이며 예전 내장 영상으로 성공 처리하면 안 된다.
