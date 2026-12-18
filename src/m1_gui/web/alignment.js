'use strict';
const renderAlignment = (() => {
  const byId = id => document.getElementById(id);
  const select = byId('panel-view'), panel = byId('alignment-panel'), canvas = byId('setup-map');
  const adopt = byId('set-reference'), reset = byId('reset-reference');
  const referenceKey = 'm1.setup.left.v05';
  let snapshot, saved;
  try { saved = JSON.parse(localStorage.getItem(referenceKey)); } catch { saved = null; }

  function paint() {
    if (panel.hidden || !snapshot) return;
    const {current, frame, sim, markers, source, path} = snapshot;
    const matching = saved && !sim && frame === 'robot_base' && saved.serial === snapshot.serial &&
      JSON.stringify(saved.config) === JSON.stringify(snapshot.config);
    const ref = matching ? saved.layout : labAlignment[frame];
    const base = frame === 'robot_base';
    byId('map-frame').textContent = frame + ' · XY (mm)';
    const signed = x => Math.abs(x) < .05 ? '0.0' : (x > 0 ? '+' : '') + x.toFixed(1);
    panel.querySelector('.observed-line').textContent = current ? '현재' : '현재 미검출';
    byId('pose-error').textContent = current ?
      '현재 − 기준   ' + ['X','Y','Z'].map((k,i)=>k+' '+signed(current.camera[i]-ref.camera[i])).join('   ') +
      ' mm   ·   하향각 '+signed(current.tilt-ref.tilt)+'°' : (markers < 4 ? '기준만 표시 · ZED 좌안에 보드 ID 0·1·2·3이 모두 보이도록 배치' : '기준만 표시 · 보드 자세 추정 대기');
    byId('pose-source').textContent = (matching ? '채택한 실물 기준' : 'Isaac Sim 설계 기준') +
      ' · '+source+' · 마커 '+markers+'/4'+(!base ? ' · 베이스 미등록' : '') +
      (current ? ' · 좌안 Z '+current.camera[2].toFixed(1)+' mm · 하향 '+current.tilt.toFixed(1)+'°' : '');
    adopt.hidden = !!sim;
    adopt.disabled = !(snapshot.frozen && base && current);
    adopt.title = '보드와 베이스를 등록한 실물 캡처에서 사용';
    reset.hidden = !matching;
    const w=canvas.clientWidth,h=canvas.clientHeight;
    if (!w || !h) return;
    const dpr=window.devicePixelRatio || 1;
    canvas.width=Math.round(w*dpr); canvas.height=Math.round(h*dpr);
    const ctx=canvas.getContext('2d'); ctx.scale(dpr,dpr);
    const anchors=[[0,0]];
    for (const pose of [ref,current].filter(Boolean))
      anchors.push(...pose.board,pose.camera,...[pose.target,pose.candy].filter(Boolean));
    const xs=anchors.map(p=>p[0]), ys=anchors.map(p=>p[1]);
    const xmin=Math.min(...xs),xmax=Math.max(...xs),ymin=Math.min(...ys),ymax=Math.max(...ys);
    const scale=Math.max(.01,Math.min((w-100)/Math.max(1,xmax-xmin),(h-48)/Math.max(1,ymax-ymin)));
    const xy=p=>[w/2-(p[0]-(xmin+xmax)/2)*scale,h/2+(p[1]-(ymin+ymax)/2)*scale];
    function line(points,close=false) {
      if(!points?.length)return;
      ctx.beginPath();
      points.forEach((p,i)=>i?ctx.lineTo(...xy(p)):ctx.moveTo(...xy(p)));
      if(close)ctx.closePath();
      ctx.stroke();
    }
    function mark(p,label,r=4) {
      if(!p)return;
      const [x,y]=xy(p);
      ctx.beginPath();ctx.arc(x,y,r,0,2*Math.PI);ctx.stroke();
      if(label)ctx.fillText(label,Math.min(x+7,w-ctx.measureText(label).width-2),y-6);
    }
    ctx.font='12px system-ui';ctx.fillStyle='#173e40';ctx.strokeStyle='#416467';
    line([[0,65],[0,0],[65,0]]);
    mark([0,0],base?'M1013 · Base':'Board origin');
    ctx.fillText('+X ←   +Y ↓',10,16);
    const ruler = 100 * scale;
    ctx.fillRect(10,h-6,ruler,1);
    ctx.fillText('100 mm',10,h-10);
    function layer(p,observed) {
      ctx.strokeStyle=ctx.fillStyle=observed?'#04594e':'#843856';
      ctx.setLineDash(observed?[]:[5,4]);ctx.lineWidth=observed?1.8:4;
      ctx.globalAlpha=.4;line(p.footprint,true);ctx.globalAlpha=1;
      line(p.board,true);
      if(observed || !current){
        const [x,y]=xy(p.board[0]);
        ctx.fillText('Board',x,y+14);
      }
      const end=p.target || p.camera.map((x,i)=>x+150*p.direction[i]);
      line([p.camera,end]);mark(p.target,'',3);
      const label=observed || !current;
      mark(p.camera,label?'ZED L':'',observed?4:7);
      mark(p.candy,label?'Dalgona':'',observed?3:6);
    }
    layer(ref,false);
    if(current){layer(current,true);ctx.strokeStyle='#924312';line(path);}
  }
  select.onchange=()=>{
    const show=select.value==='setup';
    panel.hidden=!show;
    panel.closest('.cloud').classList.toggle('show-setup',show);
    document.querySelector('.setup-actions').hidden=!show;
    paint();
  };
  adopt.onclick=()=>{
    if(adopt.disabled)return;
    const record={layout:snapshot.current,serial:snapshot.serial,config:snapshot.config,stamp:snapshot.stamp};
    try {localStorage.setItem(referenceKey,JSON.stringify(record));saved=record;paint();}
    catch {byId('pose-error').textContent='이 브라우저에서 기준 배치 저장 불가';}
  };
  reset.onclick=()=>{localStorage.removeItem(referenceKey);saved=null;paint();};
  new ResizeObserver(paint).observe(canvas);
  return state=>{snapshot=state;paint();};
})();
