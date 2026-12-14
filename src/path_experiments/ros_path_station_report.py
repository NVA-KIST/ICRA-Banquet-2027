"""Verify completed media and write an honest experiment delivery inventory."""
import argparse
import json
import os
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
p = argparse.ArgumentParser()
p.add_argument('--config', default=str(ROOT/'config/path/ros_path_station.json'))
a = p.parse_args()
config = json.loads(Path(a.config).read_text())
out = ROOT/config['output']
motion = json.loads((out/'motion_validation.json').read_text())
expected = len(range(1, motion['frames']+1, config['video_stride']))
fps = config['fps']/config['video_stride']
composite = bool(config.get('video_composite_files'))
views = ['overview_dalgona'] if composite else config.get('video_views',['overview', 'dalgona', 'zed_left', 'wrist'])
report = {'scope': config['scope'], 'expected_frames': expected, 'video_fps': fps,
          'expected_duration_s': expected/fps, 'videos': [], 'pending': []}
for engine in ['blender', 'isaacsim']:
    for view in views:
        file = ROOT/config['video_composite_files'][engine] if composite else out/engine/(view+'_animation.mp4')
        source = out/engine/'frames'/view
        present = sum((source/f'{i:05d}.png').exists() for i in range(expected))
        if composite:
            present = min(sum((out/engine/'frames'/v/f'{i:05d}.png').exists() for i in range(expected)) for v in ['overview','dalgona'])
        if not file.exists():
            report['pending'].append({'engine': engine, 'view': view, 'source_frames': present, 'needed_frames': expected})
            continue
        cap = cv2.VideoCapture(str(file))
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); actual_fps = cap.get(cv2.CAP_PROP_FPS)
        resolution = [int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))]
        assert count == expected and abs(actual_fps-fps) < 1e-5, (file, count, actual_fps)
        assert resolution == [config['video_width']*(2 if composite else 1),config['video_height']],(file,resolution)
        samples = []
        sheet = Image.new('RGB', (960, 570*3), 'white'); draw = ImageDraw.Draw(sheet)
        for row, index in enumerate([0, count//2, count-1]):
            cap.set(cv2.CAP_PROP_POS_FRAMES, index); ok, bgr = cap.read(); assert ok, (file, index)
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            assert float(rgb.std()) > 5 and 10 < float(rgb.mean()) < 240, (file, index)
            sample = Image.fromarray(rgb); sample.thumbnail((960, 540))
            sheet.paste(sample, (0, row*570+30))
            draw.text((12, row*570+8), f'{engine} / {view} / {index/actual_fps:.3f}s', fill='black')
            samples.append({'frame': index, 'mean_rgb': float(rgb.mean()), 'std_rgb': float(rgb.std())})
        cap.set(cv2.CAP_PROP_POS_FRAMES,0)
        decoded=0
        while True:
            ok,bgr=cap.read()
            if not ok:break
            decoded+=1
        cap.release()
        assert decoded==expected,(file,decoded)
        qa = out/engine/(view+'_video_validation.jpg'); sheet.save(qa)
        report['videos'].append({'file':os.path.relpath(file,out), 'frames':count, 'fps':actual_fps,
                                 'resolution':resolution,'decoded_frames':decoded,
                                 'duration_s':count/actual_fps, 'bytes':file.stat().st_size,'decoded_samples':samples,
                                 'contact_sheet':str(qa.relative_to(out))})
    app = out/engine/'app_screenshot.png'
    if app.exists():
        with Image.open(app) as im: im.verify()
    elif not composite:
        report['pending'].append({'engine':engine,'view':'app_screenshot'})
report['complete'] = not report['pending']
(out/'delivery_validation.json').write_text(json.dumps(report,indent=2)+'\n')
resume_file = ROOT/config['resume_status'] if config.get('resume_status') else out/'resume_status.json'
resume = json.loads(resume_file.read_text()) if resume_file.exists() else {}
user_stopped = resume.get('status') == 'video_work_stopped_by_user' and not report['videos']
status = '영상 작업 중단·삭제 (사용자 요청)' if user_stopped else ('완료' if report['complete'] else '일부 완료 — 아래 미완료 항목 참조')
lines = ['# 실측 경로 로봇 스테이션 결과', '', f'상태: **{status}**', '',
         '실측 우산 경로의 4구간 추종과 구간 사이 바늘 상승·손목 카메라 검사 자세 이동', '',
         '## 장면과 데이터', '',
         '- [station_path.blend](station_path.blend): Blender 장면·852프레임 관절 애니메이션',
         '- [isaacsim/station_path_isaac.usda](isaacsim/station_path_isaac.usda): Isaac Sim 통합 장면',
         '- isaacsim/station_path.usdc·textures/: USD 본체·필수 재질 의존 파일',
         '- isaacsim/station_path.cameras.json: 카메라 복원 정보',
         '- [path_world_m.csv](path_world_m.csv): 장면 좌표계의 표면 경로·바늘 목표 위치',
         '- [trajectory.csv](trajectory.csv): 프레임별 상태·바늘 목표·실제 위치·관절각',
         '- [registration.json](registration.json): 카메라 좌표의 실험용 장면 배치 변환',
         '- [motion_validation.json](motion_validation.json): 관절 운동·바늘 오차·검사 시야 검증',
         '- [delivery_validation.json](delivery_validation.json): 최종 영상 디코딩·길이·해상도 검증',
         '- [path/](path/): 실제 촬영본의 경로 추출·정제 결과', '',
         '## 저장된 영상', '', '| 파일 | 길이 | 해상도 / fps |', '|---|---:|---|']
if not report['videos']:lines.append('| 저장된 영상 없음 | — | — |')
for video in report['videos']:
    lines.append(f'| [{video["file"]}]({video["file"]}) | {video["duration_s"]:.1f}초 | {video["resolution"][0]}×{video["resolution"][1]} / {video["fps"]:g}fps |')
lines += ['', f'관절 애니메이션 {config["fps"]}fps·영상 {fps:g}fps·길이 {expected/fps:g}초', '',
          '- 왼쪽 로봇 전체와 오른쪽 우산 달고나·바늘 확대의 프레임 동기화',
          '- Blender EEVEE 종료 후 Isaac Sim RTX 순차 렌더링',
          '- Blender의 밝은 회색 배경 합성과 뒤 패널 재질 조정',
          '- Isaac Sim의 동일 패널 색상과 주변광 조정',
          '- 렌더 엔진·조명·톤 매핑에 따른 색감·명암 차이', '',
          '## 이미지와 로그', '',
          '- overview.png: 로봇 스테이션 전체 화면',
          '- dalgona_path.png·dalgona_work.png: 경로 상면·작업 확대 화면',
          '- zed_left.png·zed_right.png·zed_work.png: 고정 가상 카메라 화면',
          '- wrist_inspection.png·wrist_reinspection.png: 손목 가상 카메라 검사 화면',
          '- app_screenshot.png: 존재하는 경우 과거 앱 창 캡처',
          '- *_video_validation.jpg: 최종 MP4에서 디코딩한 시작·중간·끝 화면',
          '- Blender 개별 정지 이미지: 2026-12-02 결과, 밝은 배경의 최종 영상과 구분',
          '- [../log/](../log/): 촬영·재시도·GPU 장애·최종 렌더·정리 기록', '',
          '## 실험 범위와 제한', '',
          '- 실제 camera-to-robot 외부 보정값 부재, 달고나 중심·표면 방향 기준의 실험용 배치',
          '- 영상 중심선과 측정 표면 깊이의 결합, 홈 바닥 깊이의 독립 측정과 구분',
          '- 청록색 선은 경로 시각화, 물리적인 양각 홈과 구분',
          '- 6관절 기구학 애니메이션, 접촉력·파손·충돌 회피·자동 영상 판단 미구현',
          '- 측정 표면보다 0.8 mm 위의 바늘 목표 높이',
          '- 손목 D405 가상 광학 원점의 하우징 밖 6 mm 이동',
          '- 이상적인 ZED·D405 가상 카메라, 실제 센서 오차 미재현',
          f'- Blender 바늘 끝 목표 오차 최대 {motion["max_tcp_error_mm"]:.4f} mm', '',
          '## 미완료 항목', '']
if report['pending']:
    for item in report['pending']:
        detail = f' ({item["source_frames"]}/{expected} 프레임 저장)' if 'source_frames' in item else ''
        lines.append(f'- `{item["engine"]}/{item["view"]}`{detail}')
else:lines.append('없음')
lines += ['', '## 재실행', '', '프로젝트 루트 기준 명령', '', '```bash',
          '~/zedenv/bin/python scripts/simulation/run_ros_path_station.py finish --headless',
          '~/zedenv/bin/python src/path_experiments/ros_path_station_report.py', '```', '',
          '- finish: Blender·Isaac Sim 순차 실행, 존재하는 중간 프레임 재사용',
          '- 최종 MP4 검증 후 사용자 요청으로 기존 중간 PNG 프레임 삭제 완료',
          '- PNG 프레임 부재 시 영상 재합성 이전에 렌더링 필요',
          '- 누락 프레임이 있는 영상의 완성본 인코딩 금지', '']
(out/'README.md').write_text('\n'.join(lines))
print(json.dumps({'complete':report['complete'],'videos':len(report['videos']),'pending':report['pending']},indent=2))
