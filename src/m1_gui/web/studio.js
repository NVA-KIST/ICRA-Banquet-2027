const labServer = location.pathname === '/lab' && ['http:', 'https:'].includes(location.protocol);
let publishing = false;
const sourceSwitch = document.getElementById('source-switch');
sourceSwitch.disabled = !labServer;
sourceSwitch.onclick = () => location.assign('/');
if (!labServer) sourceSwitch.title = '실물 캡처 전환은 서버에서 사용 가능';
const el = (id) => document.getElementById(id),
  image = new Image(),
  rgb = el('rgb'),
  ctx = rgb.getContext('2d'),
  view = el('cloud');
let route = [],
  selected = 0,
  pixels,
  bridge,
  yaw = 0.42,
  pitch = 0.68,
  dragging;
const project = (x, y) => {
  const h = sample.H,
    k = h[2][0] * x + h[2][1] * y + h[2][2];
  return h.slice(0, 2).map((r) => (r[0] * x + r[1] * y + r[2]) / k);
};
function trace(c, pts, color) {
  if (!pts.length) return;
  c.beginPath();
  pts.forEach(([x, y], i) => (i ? c.lineTo(x, y) : c.moveTo(x, y)));
  c.strokeStyle = color;
  c.lineWidth = 2.5;
  c.stroke();
}
function rgbView() {
  if (!pixels) return;
  ctx.drawImage(image, 0, 0);
  if (el('tags').checked)
    Object.entries(sample.markers).forEach(([id, p]) => {
      trace(ctx, [...p, p[0]], '#6af5cb');
      const labelWidth = 47, gap = 2;
      const xs = p.map(([x]) => x);
      const rightX = Math.max(...xs) + gap;
      const onLeft = id === '0' || id === '1' || rightX + labelWidth > rgb.width;
      const x = onLeft ? Math.max(0, Math.min(...xs) - labelWidth - gap) : rightX;
      const y = Math.max(0, p[0][1] - 23);
      ctx.fillStyle = '#c4c4c4';
      ctx.fillRect(x, y, labelWidth, 23);
      ctx.fillStyle = '#303030';
      ctx.font = '16px sans-serif';
      ctx.fillText('ID ' + id, x + 4, y + 17);
    });
  if (route.length && el('line').checked) {
    const pts = route.map((p) => project(...p));
    trace(ctx, [...pts, pts[0]], '#ab4705');
    const [x, y] = pts[selected];
    ctx.beginPath();
    ctx.arc(x, y, 5, 0, 7);
    ctx.fillStyle = 'white';
    ctx.fill();
    ctx.stroke();
  }
}
function points() {
  return route.map(([x, y]) => [
    sample.origin[0] + x,
    sample.origin[1] + y,
    sample.origin[2] + el('offset').valueAsNumber,
  ]);
}
function draw() {
  rgbView();
  const simPose = {...labAlignment.capture, candy:null};
  if (route.length) {
    simPose.candy = [0, 1].map(axis => sample.origin[axis] +
      route.reduce((sum,p) => sum+p[axis],0)/route.length);
  }
  renderAlignment({current:simPose, frame:"robot_base", markers:4,
    source:"Isaac Sim 저장 캡처 · 마커 PnP", path:points(), sim:true});
  const w = (view.width = Math.max(1, view.clientWidth)),
    h = (view.height = Math.max(1, view.clientHeight)),
    c = view.getContext('2d');
  const scale = Math.min(w / 305, h / 230),
    pos = (x, y, z) => [
      w / 2 + (x * Math.cos(yaw) - y * Math.sin(yaw)) * scale,
      h * 0.53 -
        ((y * Math.cos(yaw) + x * Math.sin(yaw)) * Math.sin(pitch) +
          z * Math.cos(pitch)) *
          scale,
    ];
  for (const [x, y, z, r, g, b] of sample.cloud) {
    c.fillStyle = 'rgb(' + r + ',' + g + ',' + b + ')';
    c.fillRect(...pos(x, y, z), 2, 2);
  }
  for (const [z, color] of [
    [0, '#ab4705'],
    [el('offset').valueAsNumber, '#51ffdb'],
  ]) {
    if (!route.length || !Number.isFinite(z)) continue;
    const pts = route.map(([x, y]) => pos(x, y, z));
    trace(c, [...pts, pts[0]], color);
    const [x, y] = pts[selected];
    c.fillStyle = 'white';
    c.fillRect(x - 3, y - 3, 6, 6);
  }
  const valid =
    route.length > 0 &&
    el('offset').validity.valid &&
    Number.isFinite(el('offset').valueAsNumber);
  el('point').textContent = valid
    ? '#' +
      (selected + 1) +
      '   ' +
      points()
        [selected].map((v) => v.toFixed(1))
        .join(' / ')
    : '—';
  el('save').disabled = !valid;
  el('publish').disabled = !valid || publishing || (!bridge && !labServer);
  for (const id of ['capture', 'generate', 'offset'])
    el(id).disabled = publishing;
}
function reset() {
  ctx.drawImage(image, 0, 0);
  pixels = ctx.getImageData(0, 0, rgb.width, rgb.height).data;
  route = [];
  selected = 0;
  el('err').textContent = sample.error.toFixed(2) + ' px';
  el('action-result').textContent = '';
  draw();
}
image.onload = reset;
image.src = captureURL;
el('capture').onclick = reset;
el('generate').onclick = () => {
  if (!pixels) return;
  // Search for the dark groove in a radial band around the registered circular die.
  const level = (a, r) => {
    let [x, y] = project(r * Math.cos(a), r * Math.sin(a)).map(Math.round);
    let i = 4 * (y * rgb.width + x);
    return pixels[i] * 0.299 + pixels[i + 1] * 0.587 + pixels[i + 2] * 0.114;
  };
  const radii = Array.from({ length: 120 }, (_, i) => {
    const a = (i * Math.PI) / 60;
    let best = -Infinity,
      radius = 26.45;
    for (let r = 23; r <= 30; r += 0.2) {
      const score = (level(a, r - 2) + level(a, r + 2)) / 2 - level(a, r);
      if (score > best) {
        best = score;
        radius = r;
      }
    }
    return radius;
  });
  route = radii.map((_, i) => {
    const r = [-2, -1, 0, 1, 2]
      .map((k) => radii[(i + k + 120) % 120])
      .sort((a, b) => a - b)[2];
    return [r * Math.cos((i * Math.PI) / 60), r * Math.sin((i * Math.PI) / 60)];
  });
  selected = 0;
  el('action-result').textContent = '';
  draw();
};
rgb.onclick = (e) => {
  if (!route.length) return;
  let b = rgb.getBoundingClientRect(),
    s = Math.min(b.width / rgb.width, b.height / rgb.height),
    x = (e.clientX - b.left - (b.width - rgb.width * s) / 2) / s,
    y = (e.clientY - b.top - (b.height - rgb.height * s) / 2) / s;
  let ds = route.map((p) => {
    let [u, v] = project(...p);
    return Math.hypot(u - x, v - y);
  });
  selected = ds.indexOf(Math.min(...ds));
  draw();
};
el('angles').onclick = (e) => {
  const a = e.target.dataset.angle;
  if (!a) return;
  [yaw, pitch] =
    a === 'top' ? [0, Math.PI / 2] : a === 'side' ? [0, 0] : [0.42, 0.68];
  el('angles')
    .querySelectorAll('button')
    .forEach((b) => b.classList.toggle('on', b === e.target));
  draw();
};
view.onpointerdown = (e) => {
  dragging = [e.clientX, e.clientY];
  view.setPointerCapture(e.pointerId);
};
view.onpointermove = (e) => {
  if (!dragging) return;
  yaw += (e.clientX - dragging[0]) * 0.01;
  pitch = Math.max(
    -0.8,
    Math.min(1.57, pitch + (e.clientY - dragging[1]) * 0.01),
  );
  dragging = [e.clientX, e.clientY];
  document
    .querySelectorAll('#angles .on')
    .forEach((b) => b.classList.remove('on'));
  draw();
};
view.onpointerup = view.onpointercancel = () => (dragging = null);
for (const id of ['offset', 'line', 'tags']) el(id).oninput = draw;
el('save').onclick = () => {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(
    new Blob([
      [
        'frame,index,x_mm,y_mm,z_mm',
        ...points().map(
          (p, i) =>
            'robot_base,' + i + ',' + p.map((v) => v.toFixed(3)).join(','),
        ),
      ].join('\n'),
    ]),
  );
  a.download = 'm1_circle_robot_base.csv';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
if (window.qt) {
  let sc = document.createElement('script');
  sc.src = 'qrc:///qtwebchannel/qwebchannel.js';
  sc.onload = () =>
    new QWebChannel(qt.webChannelTransport, (ch) => {
      bridge = ch.objects.ros;
      draw();
    });
  document.head.appendChild(sc);
}
if (labServer) el('publish').title = '/m1/preview/waypoints · robot_base';
el('publish').onclick = async () => {
  if (el('publish').disabled) return;
  const reviewed = points();
  if (bridge) {
    bridge.publishPath(
      JSON.stringify(reviewed),
      (msg) => (el('action-result').textContent = msg),
    );
    return;
  }
  publishing = true;
  draw();
  el('action-result').textContent = '시뮬레이션 경로 발행 중…';
  try {
    const response = await fetch('/api/lab/publish', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ points_mm: reviewed }),
    });
    const receipt = await response.json();
    if (!response.ok) throw Error(receipt.error || '서버 응답 오류');
    el('action-result').textContent =
      '발행 ' +
      receipt.count +
      '점 · 구독자 ' +
      receipt.subscribers +
      '개 · ' +
      (receipt.acknowledged ? 'DDS 수신 확인' : '수신 확인 없음');
  } catch (error) {
    el('action-result').textContent = '발행 결과 확인 실패 · ' + error.message;
  } finally {
    publishing = false;
    draw();
  }
};
new ResizeObserver(draw).observe(view);
