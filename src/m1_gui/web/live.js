'use strict';
const $ = (id) => document.getElementById(id);
$('source-switch').onclick = () => location.assign('/lab');
const rgb = $('rgb'),
  cloud = $('cloud');
let image = new Image(), live = true, previewVersion = 0;
let frame = null,
  route = null,
  pixelPath = null,
  index = 0,
  busy = false,
  yaw = 0.42,
  pitch = 0.68,
  drag = null,
  settings = null;
async function api(name, body = {}) {
  const response = await fetch('/api/' + name, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.error || response.statusText);
  return result;
}
function status(text) {
  $('action-result').textContent = text;
}
function previewOnly() {
  return $('shape').value === 'circle' && !(frame?.registered && settings);
}
function controls() {
  for (const id of ['capture', 'setup', 'shape', 'offset'])
    $(id).disabled = busy;
  const preview = previewOnly();
  $('generate').textContent = preview ? '원형 홈 미리보기' : '경로 생성';
  $('generate').disabled = busy || (preview ? !frame?.candy :
    live || !frame?.registered || !settings || !$('offset').checkValidity());
  $('publish').disabled = busy || !route || route.sent;
  $('save').disabled = busy || !route;
}
async function task(fn) {
  if (busy) return;
  busy = true;
  controls();
  try {
    await fn();
  } catch (e) {
    status(e.message);
  } finally {
    busy = false;
    controls();
    draw();
  }
}
function path(c, points, col) {
  if (!points?.length) return;
  c.beginPath();
  points.forEach(([x, y], i) => (i ? c.lineTo(x, y) : c.moveTo(x, y)));
  c.strokeStyle = col;
  c.lineWidth = 2;
  c.stroke();
}
function dot(c, p) {
  if (p) {
    c.fillStyle = 'white';
    c.beginPath();
    c.arc(p[0], p[1], 4, 0, 7);
    c.fill();
  }
}
function draw() {
  renderAlignment({current:frame?.alignment, frame:frame?.alignment_frame || 'robot_base',
    markers:['0','1','2','3'].filter(id => frame?.markers && id in frame.markers).length,
    source:live ? 'ZED 실시간' : '실물 캡처', serial:frame?.serial, stamp:frame?.timestamp_ns,
    config:settings, frozen:!!frame?.id, path:route?.base});
  const c = rgb.getContext('2d');
  c.clearRect(0, 0, rgb.width, rgb.height);
  if (frame && image.complete && image.naturalWidth) {
    c.drawImage(image, 0, 0, rgb.width, rgb.height);
    if ($('tags').checked)
      Object.entries(frame.markers).forEach(([id, q]) => {
        path(c, [...q, q[0]], '#42ecbb');
        const labelWidth = 55, gap = 2;
        const xs = q.map(([x]) => x);
        const rightX = Math.max(...xs) + gap;
        const onLeft = id === '0' || id === '1' || rightX + labelWidth > rgb.width;
        const x = onLeft ? Math.max(0, Math.min(...xs) - labelWidth - gap) : rightX;
        const y = Math.max(0, q[0][1] - 27);
        c.fillStyle = '#c4c4c4';
        c.fillRect(x, y, labelWidth, 27);
        c.fillStyle = '#303030';
        c.font = '20px sans-serif';
        c.fillText('ID ' + id, x + 3, y + 22);
      });
    if (frame.candy) {
      const [x, y] = frame.candy.uv;
      c.strokeStyle = '#d40761';
      c.lineWidth = 3;
      c.beginPath();
      c.arc(x, y, 10, 0, 2 * Math.PI);
      c.stroke();
      c.fillStyle = '#d40761';
      c.font = 'bold 20px sans-serif';
      c.fillText('달고나 후보', x + 14, y);
    }
    const pixels = route?.uv ?? pixelPath;
    if (pixels && $('line').checked) {
      path(c, pixels, '#ff9c25');
      dot(c, pixels[index]);
    }
  }
  const w = (cloud.width = Math.max(1, cloud.clientWidth)),
    h = (cloud.height = Math.max(1, cloud.clientHeight)),
    v = cloud.getContext('2d');
  if (frame?.registered || frame?.camera_view) {
    const raw = frame.camera_view;
    const scale = raw
      ? (Math.min(w, h) * 0.83) / raw.span
      : Math.min(w / 350, h / 290);
    const proj = ([x, y, z]) => [
      w / 2 + scale * (x * Math.cos(yaw) - y * Math.sin(yaw)),
      h * 0.58 -
        scale *
          ((y * Math.cos(yaw) + x * Math.sin(yaw)) * Math.sin(pitch) +
            z * Math.cos(pitch)),
    ];
    for (const p of frame.cloud) {
      const q = raw
        ? [p[0] - raw.center[0], p[2] - raw.center[2], raw.center[1] - p[1]]
        : p;
      v.fillStyle = 'rgb(' + p.slice(3).join(',') + ')';
      v.fillRect(...proj(q), 2, 2);
    }
    if (frame.candy) {
      const [x, y, z] = frame.candy.camera_mm;
      const q = raw ? [x - raw.center[0], z - raw.center[2], raw.center[1] - y] : frame.candy.board_mm;
      if (q) dot(v, proj(q));
    }
    if (raw) {
      v.fillStyle = 'white';
      v.font = '14px sans-serif';
      v.fillText('카메라 기준 점군 · 보드 정합 대기', 14, 24);
    }
    if (route)
      for (const [pts, color] of [
        [route.surface, '#ab4705'],
        [route.hover, '#51ffdb'],
      ]) {
        const xy = pts.map(proj);
        path(v, xy, color);
        dot(v, xy[index]);
      }
  } else {
    v.fillStyle = '#b5c9c2';
    v.font = '15px sans-serif';
    v.fillText(
      frame ? '보드 미등록 · 마커 4개 확인 필요' : '실물 캡처 대기',
      20,
      35,
    );
  }
  $('point').textContent = route
    ? '#' +
      (index + 1) +
      '   ' +
      route.base[index].map((x) => x.toFixed(2)).join(' / ')
    : '—';
}
async function displayFrame(f, version) {
  const next = new Image();
  next.src = f.image;
  await next.decode();
  if (version !== previewVersion) return;
  image = next;
  frame = f;
  if (rgb.width !== f.width || rgb.height !== f.height) {
    rgb.width = f.width;
    rgb.height = f.height;
  }
  $('err').textContent = f.error === null ? '—' : f.error.toFixed(2) + ' px';
  const target = f.candy
    ? '달고나 후보 · 좌안 XYZ ' + f.candy.camera_mm.join(' / ') + ' mm'
    : '달고나 후보 미검출';
  status((live ? '실시간' : '캡처 고정') + ' · 보드 마커 ' +
    ['0','1','2','3'].filter(id => id in f.markers).length + '/4 · ' + target +
    (f.registered ? ' · 보드 정합 완료' : ' · 보드 정합 대기'));
  controls();
  draw();
}
async function refreshPreview() {
  const version = previewVersion;
  if (live && !busy && !document.hidden) {
    try {
      await displayFrame(await api('preview'), version);
    } catch (error) {
      if (version === previewVersion) {
        frame = null;
        controls();
        $('err').textContent = '—';
        status(error.message);
        draw();
      }
    }
  }
  setTimeout(refreshPreview, 250);
}
async function freezeFrame() {
  live = false;
  try {
    await displayFrame(await api('capture'), previewVersion);
    $('capture').textContent = '실시간 복귀';
  } catch (error) {
    live = true;
    throw error;
  }
}
$('capture').onclick = () => task(async () => {
  previewVersion++;
  route = null;
  pixelPath = null;
  frame = null;
  if (!live) {
    live = true;
    $('capture').textContent = '실물 캡처';
    status('실시간 프레임 수신 중');
    return;
  }
  await freezeFrame();
});
$('generate').onclick = () =>
  task(async () => {
    route = null;
    pixelPath = null;
    index = 0;
    if (previewOnly()) {
      if (live) {
        previewVersion++;
        await freezeFrame();
      }
      pixelPath = (await api('circle-preview', {capture_id: frame.id})).uv;
      $('line').checked = true;
      status('영상 기준 원형 홈 · ' + (pixelPath.length - 1) + '점 · 단위 px');
      return;
    }
    route = await api('generate', {
      capture_id: frame.id,
      shape: $('shape').value,
      offset_mm: $('offset').valueAsNumber,
    });
    status('');
  });
$('publish').onclick = () =>
  task(async () => {
    status('ROS 2 발행 중…');
    const r = await api('publish', {
      capture_id: frame.id,
      route_id: route.id,
    });
    route.sent = r.acknowledged;
    status(
      '발행 ' +
        r.count +
        '점 · 구독자 ' +
        r.subscribers +
        '개 · ' +
        (r.acknowledged ? 'DDS 수신 확인' : '수신 확인 없음'),
    );
  });
for (const id of ['offset', 'shape'])
  $(id).oninput = () => {
    route = null;
    pixelPath = null;
    controls();
    draw();
    status('설정 변경 · 경로 재생성 필요');
  };
for (const id of ['tags', 'line']) $(id).onchange = draw;
$('angles').onclick = (e) => {
  const a = e.target.dataset.angle;
  if (!a) return;
  [yaw, pitch] =
    a === 'top' ? [0, Math.PI / 2] : a === 'side' ? [0, 0] : [0.42, 0.68];
  $('angles')
    .querySelectorAll('button')
    .forEach((b) => b.classList.toggle('on', b === e.target));
  draw();
};
cloud.onpointerdown = (e) => {
  drag = [e.clientX, e.clientY];
  cloud.setPointerCapture(e.pointerId);
};
cloud.onpointermove = (e) => {
  if (!drag) return;
  yaw += (e.clientX - drag[0]) * 0.01;
  pitch = Math.max(-1.5, Math.min(1.57, pitch + (e.clientY - drag[1]) * 0.01));
  drag = [e.clientX, e.clientY];
  draw();
};
cloud.onpointerup = cloud.onpointercancel = () => (drag = null);
rgb.onclick = (e) => {
  if (!route) return;
  const b = rgb.getBoundingClientRect(),
    s = Math.min(b.width / rgb.width, b.height / rgb.height);
  const x = (e.clientX - b.left - (b.width - s * rgb.width) / 2) / s,
    y = (e.clientY - b.top - (b.height - s * rgb.height) / 2) / s;
  const ds = route.uv.map((p) => Math.hypot(p[0] - x, p[1] - y));
  index = ds.indexOf(Math.min(...ds));
  draw();
};
$('save').onclick = () => {
  const a = document.createElement('a');
  a.download = 'm1_' + frame.timestamp_ns + '_robot_base.csv';
  a.href = URL.createObjectURL(
    new Blob([
      [
        'index,x_mm,y_mm,z_mm',
        ...route.base.map((p, i) => [i, ...p].join(',')),
      ].join('\n'),
    ]),
  );
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
for (let i = 0; i < 3; i++) {
  const row = document.createElement('p');
  row.textContent = 'ID ' + i + '   ';
  for (const axis of ['X', 'Y', 'Z']) {
    const input = document.createElement('input');
    Object.assign(input, {
      type: 'number',
      step: 'any',
      required: true,
      placeholder: axis,
      id: 'm' + i + axis,
    });
    input.setAttribute('aria-label', 'ID ' + i + ' ' + axis);
    row.append(input);
  }
  $('coordinates').append(row);
}
$('setup').onclick = () => {
  for (let i = 0; i < 3; i++)
    ['X', 'Y', 'Z'].forEach(
      (a, j) => ($('m' + i + a).value = settings?.centres_mm[i][j] ?? ''),
    );
  $('height').value = settings?.surface_mm ?? '';
  $('configError').textContent = '';
  $('settings').showModal();
};
$('close').onclick = () => $('settings').close();
$('config').onsubmit = async (e) => {
  e.preventDefault();
  const cfg = {
    centres_mm: [0, 1, 2].map((i) =>
      ['X', 'Y', 'Z'].map((a) => $('m' + i + a).valueAsNumber),
    ),
    surface_mm: $('height').valueAsNumber,
  };
  try {
    const r = await api('settings', cfg);
    settings = cfg;
    if (frame && !live) {
      // A frozen frame belongs to the registration in effect when it was taken.
      frame = null;
      previewVersion++;
      live = true;
      $('capture').textContent = '실물 캡처';
      $('err').textContent = '—';
    }
    route = null;
    pixelPath = null;
    $('settings').close();
    status(
      '보정 저장 · 기준점 정합 RMS ' + r.registration_rms_mm.toFixed(2) + ' mm',
    );
    controls();
    draw();
  } catch (err) {
    $('configError').textContent = err.message;
  }
};
new ResizeObserver(draw).observe(cloud);
task(async () => {
  settings = (await api('status')).settings;
});
refreshPreview();
