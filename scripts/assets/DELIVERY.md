# 자산 받기와 첫 실행

## 배포 위치와 구성

자산은 [프로젝트-ICRA Demo의 배포 폴더](https://drive.google.com/drive/folders/1crliTmphpqia1yQKnjB6hBLpHpmNeXM8)에서 받는다.\
버전은 `banquet-assets-20261214-r1`이다.\
Google Drive 브라우저에서 파일을 다운로드하면 되며 Ubuntu 동기화 앱은 필요하지 않다.\
이 폴더는 팀이 지정한 공유 폴더이며 Google 조직형 Shared Drive와는 구분한다.

코드는 Git으로 전달하고 모델·텍스처·재질·폰트·보정 파일·출처는 자산 묶음으로 전달한다.\
배포에는 `assets/booth`, `assets/tools`, `assets/dalgona`, `assets/robots`, `assets/grippers`, `assets/cameras`가 포함된다.\
렌더 결과인 `outputs/`, 발표자료, 개인 경로 설정, SDK 설치본은 포함하지 않는다.\
`.blendN` 백업과 Python 캐시도 제외한다.\
이미지 확장자만 보고 파일을 제외하지 않으므로 모델 의존 텍스처와 출처 자료는 유지한다.

[배포 기록](../../config/assets/releases/banquet-assets-20261214-r1.json)에 다운로드 위치와 압축 파일 해시를 기록한다.\
[파일 명세](../../config/assets/releases/banquet-assets-20261214-r1.manifest.json)에는 모든 파일의 프로젝트 상대 경로·바이트 크기·SHA-256을 기록한다.\
같은 배포 버전의 파일을 덮어쓰지 않고 변경 시 `r2`처럼 새 배포 번호를 사용한다.\
booth의 `v03`은 모델 버전이며 배포 전체의 `r1`과 다른 번호다.

## 다운로드와 확인

배포 폴더의 분할 파일·`SHA256SUMS`·`PARTS.sha256`·`release-manifest.json`을 같은 다운로드 폴더에 저장한다.\
분할 파일은 이름순으로 합치며 일부만 받아서는 압축을 풀 수 없다.\
다음 명령은 다운로드 폴더에서 실행한다.

```bash
sha256sum -c PARTS.sha256
cat banquet-assets-20261214-r1.tar.gz.part-* > banquet-assets-20261214-r1.tar.gz
sha256sum -c SHA256SUMS
```

모든 항목이 `OK`여야 다음 단계로 진행한다.\
자신의 대용량 디스크에 새 폴더를 정하고 압축을 푼다.\
아래 경로는 예시이며 개인 PC의 실제 경로로 바꾼다.

```bash
export ASSET_RELEASE_ROOT="/your/large-disk/banquet-assets-20261214-r1"
mkdir "$ASSET_RELEASE_ROOT"
tar -xzf banquet-assets-20261214-r1.tar.gz -C "$ASSET_RELEASE_ROOT"
```

이후 프로젝트 루트로 이동하여 파일 단위로 검사한다.

```bash
python3 scripts/assets/release_assets.py verify \
  --root "$ASSET_RELEASE_ROOT" \
  --manifest config/assets/releases/banquet-assets-20261214-r1.manifest.json
```

`passed: true`를 확인한다.\
다운로드한 명세와 Git의 명세를 대조하려면 다음 명령도 실행한다.

```bash
cmp "$ASSET_RELEASE_ROOT/release-manifest.json" \
  config/assets/releases/banquet-assets-20261214-r1.manifest.json
```

## 새 참여자의 자산 배치

이 단계는 아직 자산을 연결하지 않은 새 체크아웃에서만 실행한다.\
현재 작업 중인 PC처럼 `paths.local.json`이나 자산 심볼릭 링크가 있으면 실행하지 않는다.\
기존 Git 자산 디렉터리는 `outputs/setup/assets-from-git`에 보존한다.\
booth는 프로젝트 안에 복사하고 나머지 다섯 그룹은 외부 디스크에 연결한다.

```bash
python3 - <<'PY'
import json
import os
from pathlib import Path
import shutil

root = Path.cwd()
release = Path(os.environ['ASSET_RELEASE_ROOT']).resolve()
local = root / 'config/assets/paths.local.json'
backup = root / 'outputs/setup/assets-from-git'
assets = root / 'assets'
if local.exists() or backup.exists() or assets.is_symlink():
    raise SystemExit('Existing setup found; leave it unchanged.')
if assets.exists() and any(p.is_symlink() for p in assets.iterdir()):
    raise SystemExit('Existing asset links found; leave them unchanged.')
import sys
sys.path.insert(0, str(root / 'src'))
from assets.releases import read_json, verify
manifest = read_json(root / 'config/assets/releases/banquet-assets-20261214-r1.manifest.json')
if not verify(release, manifest)['passed']:
    raise SystemExit('Asset verification failed; nothing installed.')
groups = json.loads((root / 'config/assets/storage.json').read_text())['external_groups']
backup.parent.mkdir(parents=True, exist_ok=True)
if assets.exists():
    assets.rename(backup)
assets.mkdir()
shutil.copytree(release / 'assets/booth', assets / 'booth')
for group in groups:
    (root / group['project_path']).symlink_to(release / 'assets' / group['relative_target'], target_is_directory=True)
local.write_text(json.dumps({'schema_version': 1, 'roots': {'external_assets': str(release / 'assets')}}, indent=2) + '\n')
print('Assets installed; original Git files retained in outputs/setup/assets-from-git.')
PY
python3 scripts/assets/check_assets.py
```

`check_assets.py`의 `PASS`를 확인한다.\
기존 작업 PC는 위 설치 과정 대신 아래 읽기 전용 검사만 실행한다.\
새 배포와 현재 작업 파일이 다르면 해시 불일치를 보고하며 파일을 자동 교체하지 않는다.

```bash
python3 scripts/assets/release_assets.py verify \
  --manifest config/assets/releases/banquet-assets-20261214-r1.manifest.json
```

## 최소 데모

[루트 README](../../README.md)의 Python 환경과 개인 실행 파일 경로 설정을 먼저 완료한다.\
Blender 또는 Isaac Sim을 한 번에 하나만 실행한다.\
기존 GUI·백그라운드 렌더를 종료한 다음 다른 프로그램을 시작한다.

원본을 보존하기 위해 부스 한 벌을 `outputs/demo/banquet-v03/scene`에 복사한다.\
기존 데모 폴더가 있으면 덮어쓰지 않고 중단한다.\
데모 복사본에는 약 300 MB의 추가 공간이 필요하다.

```bash
.venv/bin/python - <<'PY'
import json
from pathlib import Path
import shutil

root = Path.cwd()
demo = root / 'outputs/demo/banquet-v03'
if demo.exists():
    raise SystemExit('Demo already exists; reuse it or choose a new destination.')
shutil.copytree(root / 'assets/booth/banquet/v03', demo / 'scene')
config = json.loads((root / 'config/booth/banquet_booth_v03.json').read_text())
config['usd_dir'] = str((demo / 'scene').relative_to(root))
config['output_dir'] = str((demo / 'run').relative_to(root))
(demo / 'config.json').write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n')
PY
```

Blender에서는 다음 명령으로 복사본을 열고 타임라인을 재생한다.

```bash
BLENDER_BIN="$(PYTHONPATH=src .venv/bin/python -c 'from runtime_paths import resolve_executable; print(resolve_executable("blender"))')"
"$BLENDER_BIN" outputs/demo/banquet-v03/scene/banquet.blend
```

Blender를 종료한 다음 Isaac Sim에서 같은 부스를 연다.

```bash
ISAAC_PYTHON="$(PYTHONPATH=src .venv/bin/python -c 'from runtime_paths import resolve_executable; print(resolve_executable("isaac_python"))')"
"$ISAAC_PYTHON" --no-ros-env scripts/open_banquet_isaac.py \
  --config outputs/demo/banquet-v03/config.json --keep-open
```

예상 결과는 우산·별·원 작업대의 로봇 세 대와 체험 테이블·채점대가 있는 부스다.\
타임라인에서 로봇의 기록된 경로 동작을 재생한다.\
이 데모는 저장된 운동학 애니메이션이며 실제 버튼 입력·힘 제어·달고나 절삭을 구현한 데모가 아니다.\
Isaac 스크립트가 저장하는 USD 조명·카메라 설정과 실행 기록은 데모 복사본 아래에만 기록된다.\
렌더를 추가할 때 빈 배경은 `#B9BBBD`를 사용하며 모델 재질은 유지한다.

로컬 모델 설명에는 Isaac Sim `6.2.0-rc.14`의 기존 검증 기록이 있다.\
다른 SDK 버전과 GPU에서는 다시 확인해야 한다.\
SDK 설치와 GPU 실행은 호스트의 `uv sync`만으로 재현되지 않는다.

## 새 배포 만들기

현재 모델 작업을 마친 뒤 `config/assets/release.json`의 배포 번호를 갱신한다.\
공통 생성 명령은 원본을 읽고 새 출력 폴더에만 기록한다.

```bash
python3 scripts/assets/release_assets.py create \
  --output outputs/distribution/banquet-assets-20261214-r2
```

설정의 `release_id`도 출력 폴더와 같은 `r2`여야 한다.\
이미 존재하는 출력 폴더는 덮어쓰지 않는다.\
업로드 도구의 파일 크기 제한이 있으면 생성 폴더에서 다음과 같이 분할한다.

```bash
split -b 96M -d -a 3 banquet-assets-20261214-r2.tar.gz banquet-assets-20261214-r2.tar.gz.part-
sha256sum banquet-assets-20261214-r2.tar.gz.part-* > PARTS.sha256
```

새 명세를 검토하고 새 배포 폴더에 파일을 업로드한 후 다운로드 링크와 해시 기록을 함께 갱신한다.\
외부 모델·폰트·로고의 출처와 라이선스 파일은 자산과 함께 유지한다.
