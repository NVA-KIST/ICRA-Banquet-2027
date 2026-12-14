# 자산 받기와 첫 실행

## 배포 위치와 구성

자산 배포 버전은 `banquet-assets-20261214-r2`다.\
[팀 배포 폴더](https://drive.google.com/drive/folders/1WLBk-sNTbL7vqr6G_fYynZ1LRv8MS5ow)에서 필요한 종류만 받는다.\
Google Drive 브라우저 다운로드를 사용하며 Ubuntu 동기화 앱은 필요하지 않다.

| 종류 | 포함 내용 | 선택 기준 |
| --- | --- | --- |
| booth | 부스·작업대·채점대·통합 모델·의존 텍스처 | 완성된 부스 최소 데모 |
| tools | 바늘·손목 카메라 결합 툴·고정대 | 툴 수정·부스 재제작 |
| dalgona | 정상·파손 달고나 모델 | 달고나 자산 작업 |
| robots | 로봇 모델·참고 자료 | 로봇 자산 작업 |
| grippers | RG2 등 그리퍼 모델·출처 | 엔드이펙터 작업 |
| cameras | 카메라 모델·출처 | 카메라 자산 작업 |

각 종류는 독립된 압축 파일과 파일별 SHA-256 명세를 가진다.\
`booth`·`tools`·`dalgona`는 업로드 도구 제한 때문에 해당 종류 안에서만 96 MiB 단위로 분할했다.\
예를 들어 `booth`만 사용할 때는 다른 종류의 파일을 받을 필요가 없다.\
통합 모델 열기와 모델 재제작은 다르며 재제작에는 설정에서 참조하는 입력 종류도 필요하다.

렌더 결과인 `outputs/`, 발표자료, 개인 설정, SDK 설치본은 자산 배포에 포함하지 않는다.\
모델·필수 텍스처·재질·폰트·보정값·출처는 함께 전달한다.\
자동 백업과 Python 캐시는 정규 실행 묶음에서 제외한다.\
현재 폴더 전체를 보존하는 `local-backups.tar.gz`에는 제외된 4개 파일을 별도로 보관하며 최소 데모에 필요하지 않다.\
`LOCAL-BACKUPS.sha256`으로 이 보관 묶음을 검사할 수 있다.\
Git에는 자산 대신 종류별 명세와 다운로드 기록만 보관한다.\
배포 번호를 바꾸지 않고 같은 파일을 덮어쓰지 않는다.

## 다운로드와 확인

선택한 종류 폴더의 모든 파일을 D 등 대용량 디스크의 다운로드 폴더에 저장한다.\
아래는 `booth` 예시이며 종류 이름을 바꾸면 같은 절차를 사용할 수 있다.

```bash
# 다운로드한 booth 폴더에서 실행
sha256sum -c PARTS.sha256
cat banquet-assets-20261214-r2-booth.tar.gz.part-* > banquet-assets-20261214-r2-booth.tar.gz
sha256sum -c SHA256SUMS
```

분할하지 않은 `cameras`·`robots`·`grippers`는 합치지 않고 `sha256sum -c SHA256SUMS`만 실행한다.\
모든 항목이 `OK`여야 진행한다.\
대용량 디스크의 비어 있는 배포 폴더에 압축을 푼다.\
아래 경로는 개인 PC의 실제 경로로 바꾼다.

```bash
export ASSET_RELEASE_ROOT="/your/large-disk/banquet-assets-20261214-r2"
mkdir -p "$ASSET_RELEASE_ROOT"
tar --keep-old-files -xzf banquet-assets-20261214-r2-booth.tar.gz -C "$ASSET_RELEASE_ROOT"
```

다른 종류도 같은 배포 폴더에 풀 수 있다.\
각 압축은 `assets/<종류>`와 종류별 고유 명세 경로만 포함한다.\
이미 같은 종류를 수정 중이라면 덮어쓰지 말고 별도의 배포 폴더를 사용한다.

프로젝트 루트에서 선택한 종류만 파일 단위로 검사한다.

```bash
python3 scripts/assets/release_assets.py verify \
  --root "$ASSET_RELEASE_ROOT" \
  --manifest config/assets/releases/banquet-assets-20261214-r2/booth/booth.manifest.json
```

`passed: true`를 확인한다.\
다른 종류는 명세 경로의 두 `booth`를 해당 종류로 바꾼다.\
`check_assets.py`는 전체 개발 구성을 검사하므로 일부 종류만 받은 PC에서는 미설치 자산을 보고할 수 있다.

## 새 참여자의 자산 배치

현재 작업 PC는 이 설치 단계를 반복하지 않는다.\
새 체크아웃은 `assets` 전체를 대용량 디스크의 `assets`에 연결한다.\
새 종류를 추가해도 같은 디스크에 생성되며 프로젝트에 모델 복사본을 만들지 않는다.\
기존 체크아웃의 파일은 `outputs/setup/assets-from-git`에 보존한다.\
이미 개인 설정이나 링크가 있으면 아래 명령은 중단한다.

```bash
python3 - <<'PY'
import json
import os
from pathlib import Path

root = Path.cwd()
release = Path(os.environ['ASSET_RELEASE_ROOT']).resolve(strict=True)
external = release / 'assets'
assets = root / 'assets'
local = root / 'config/assets/paths.local.json'
backup = root / 'outputs/setup/assets-from-git'
if local.exists() or backup.exists() or assets.is_symlink():
    raise SystemExit('Existing setup found; leave it unchanged.')
if not external.is_dir() or external.stat().st_dev == root.stat().st_dev:
    raise SystemExit('Mount a separate asset disk before installation.')
if assets.exists() and any(p.is_symlink() for p in assets.iterdir()):
    raise SystemExit('Existing asset links found; leave them unchanged.')
backup.parent.mkdir(parents=True, exist_ok=True)
if assets.exists():
    assets.rename(backup)
assets.symlink_to(external, target_is_directory=True)
local.parent.mkdir(parents=True, exist_ok=True)
local.write_text(json.dumps({
    'schema_version': 1,
    'roots': {'external_assets': str(external)},
    'enforce_asset_root': True,
    'require_external_filesystem': True,
}, indent=2) + '\n')
print('External assets connected; original checkout files preserved.')
PY
```

공통 제작·자산 쓰기 명령은 루트 링크와 외부 파일시스템을 확인한다.\
드라이브가 없거나 연결이 바뀌면 로컬 경로에 대신 저장하지 않고 중단한다.\
Blender GUI에서 직접 저장할 때도 프로젝트의 `assets/...` 경로를 사용한다.\
GUI의 임의 Save As 경로까지 강제하는 OS 수준 제한은 아니다.\
렌더 이미지·동영상·실행 기록은 `outputs/`에 저장한다.

## 최소 데모

`booth` 묶음과 [루트 README](../../README.md)의 Python·개인 실행 파일 설정을 준비한다.\
원본 보존을 위해 부스 복사본도 외부 디스크의 `demo/banquet-v03`에 만든다.\
렌더와 실행 기록만 프로젝트 `outputs/demo/banquet-v03`에 기록한다.\
기존 데모가 있으면 덮어쓰지 않고 중단한다.

```bash
.venv/bin/python - <<'PY'
import json
import shutil
from pathlib import Path

root = Path.cwd()
external = (root / 'assets').resolve(strict=True)
scene = external.parent / 'demo/banquet-v03/scene'
output = root / 'outputs/demo/banquet-v03'
if scene.exists() or output.exists():
    raise SystemExit('Demo already exists; reuse it or choose a new destination.')
shutil.copytree(root / 'assets/booth/banquet/v03', scene)
output.mkdir(parents=True)
config = json.loads((root / 'config/booth/banquet_booth_v03.json').read_text())
config['usd_dir'] = str(scene)
config['output_dir'] = str(output / 'run')
(output / 'config.json').write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n')
print(scene)
PY
```

Blender에서 복사본을 열고 타임라인을 재생한다.

```bash
BLENDER_BIN="$(PYTHONPATH=src .venv/bin/python -c 'from runtime_paths import resolve_executable; print(resolve_executable("blender"))')"
DEMO_SCENE="$(.venv/bin/python -c 'import json; print(json.load(open("outputs/demo/banquet-v03/config.json"))["usd_dir"])')"
"$BLENDER_BIN" "$DEMO_SCENE/banquet.blend"
```

Blender GUI와 백그라운드 렌더가 모두 종료된 뒤 Isaac Sim을 실행한다.

```bash
ISAAC_PYTHON="$(PYTHONPATH=src .venv/bin/python -c 'from runtime_paths import resolve_executable; print(resolve_executable("isaac_python"))')"
"$ISAAC_PYTHON" --no-ros-env scripts/simulation/open_banquet_isaac.py \
  --config outputs/demo/banquet-v03/config.json --keep-open
```

예상 장면은 로봇 세 대·우산·별·원 작업대·참가자 테이블·채점대다.\
저장된 운동학 애니메이션을 재생하며 실제 힘 제어·절삭 데모는 아니다.\
USD 조명·카메라 갱신은 외부 디스크의 데모 복사본에 적용된다.\
빈 렌더 배경은 `#B9BBBD`를 사용하고 모델 재질은 유지한다.\
Blender와 Isaac은 동시에 실행하지 않는다.\
기존 모델에는 Isaac Sim `6.2.0-rc.14` 검증 기록이 있으나 다른 SDK·GPU는 별도 확인이 필요하다.

## 새 배포 만들기

작업을 마친 뒤 `config/assets/release.json`의 배포 번호를 갱신한다.\
다음은 아직 없는 다음 버전 `r3`를 만드는 예시다.

```bash
python3 scripts/assets/release_assets.py create \
  --output outputs/distribution/banquet-assets-20261214-r3
```

설정의 `release_id`도 출력 폴더와 맞춘다.\
`--group booth --group tools`처럼 필요한 종류만 지정할 수도 있다.\
기존 출력은 덮어쓰지 않으며 모델 원본을 변경하지 않는다.\
카탈로그·종류별 명세·SHA-256을 함께 배포하고 공유 드라이브의 파일 해시를 확인한다.\
배포 제공 상태가 바뀌면 다운로드 안내와 배포 기록도 함께 갱신한다.
