'use strict';
// 选场、选圈、播放、轮询、快捷键。没有东西在动时不重画。
let slow = true, stripDirty = true, seq = 0, lastRev = '', camTimer = 0, liveMs = 1500;

function hash() { history.replaceState(null, '', `#${S.page !== 'race' ? `page=${S.page}&` : ''}race=${S.race.id}&lap=${S.lap ? S.lap.n : ''}&cam=${S.cam}`); }
const title = r => `${r.cn} ${r.idx}　${r.name}`;

async function loadRace(id) {
  const r = await (await get('/api/race?id=' + id)).json();
  r.sig = JSON.stringify(r.map && r.map.rings).length + ':' + Object.values(r.map ? r.map.rings : {}).flat().reduce((s, x, i) => (s * 31 + x * 100 * (i + 1)) % 1e9, 7).toFixed(0);
  return r;
}
async function openRace(id, user) {
  if (user && S.index.newest && id !== S.index.newest.race) setFollow(false);
  if (!S.race || S.race.id !== id) S.pin = -1;
  const q = ++seq;
  try {
    const r = await loadRace(id);
    if (q !== seq) return;
    const same = S.race && S.race.id === id;
    S.race = r; S.demoLap = r.map ? demoLap(r.map) : null; S.hoverRing = -1; HM.top = 0;
    V.build(); V.obstacles(); if (!same) { S.cor = null; V.corridor(); }
    loadCor();
    if (!same) { S.cam = S.cam; V.home(); }
    $('selRace').value = id;
    fillLaps();
    await openLap(r.laps.length ? r.laps[r.laps.length - 1].n : 'demo');
  } catch (e) { msg('读不到这一场：' + e.message); }
}
function fillLaps() {
  $('selLap').innerHTML = [...S.race.laps].reverse().map(l => `<option value="${l.n}">圈 ${l.n}　${hm(l.at)}</option>`).join('') + '<option value="demo">示范（录像）</option>';
}
async function openLap(n, user) {
  if (user && S.race.laps.length && n !== S.race.laps[S.race.laps.length - 1].n) setFollow(false);
  const race = S.race, meta = race.laps.find(l => l.n === n);
  let lap = S.demoLap;
  if (n !== 'demo' && meta) {
    try { lap = await fetchLap(race.id, meta); } catch (e) { msg(`第 ${n} 圈读不出来：${e.message}`); return; }
    if (S.race !== race) return;
  }
  setLap(lap);
  msg(lap && lap.old ? `第 ${n} 圈飞的时候地图和现在差 ${meta.fit} R，轨迹按当时的坐标原样画，和环对不上` : lap ? '' : '没有数据');
}
async function setLap(lap) {
  const race = S.race;
  S.lap = lap; S.t = tBeg(lap); S.hitL = null;
  $('selLap').value = lap ? lap.n : 'demo';
  await setGhost();
  if (S.race !== race || S.lap !== lap) return;
  refresh(); hash();
  loadPast(); loadHits();
}
async function setGhost() {
  const b = bestLap();
  S.ghostLap = null;
  try { S.ghostLap = S.ghost === 'demo' ? S.demoLap : S.ghost === 'best' && b ? await fetchLap(S.race.id, b) : null; } catch { }
  $('bGhost').textContent = '对照 ' + (S.ghost === 'demo' ? '示范' : S.ghost === 'best' ? (b ? '圈' + b.n : '无完赛圈') : '无');
}
async function loadPast() {                            // 最近几圈的淡轨迹，一圈一圈取
  const race = S.race, me = loadPast.id = (loadPast.id || 0) + 1, L = race.laps.filter(l => !isOld(l) && !(S.lap && l.n === S.lap.n)).slice(-S.hist || race.laps.length), out = [];
  if (!S.hist) { V.trails([]); S.dirty = true; return; }
  for (const l of L) {
    try { out.push(await fetchLap(race.id, l)); } catch { }
    if (S.race !== race || loadPast.id !== me) return;
  }
  V.trails(out); S.dirty = true;
}
function refresh() { V.current(); slow = stripDirty = S.dirty = true; labels(); }

function labels() {
  const r = S.race, l = S.lap, m = l && l.meta;
  $('viewTitle').textContent = !l ? '' : l.live ? '正在飞' : l.demo ? '示范线（录像里量出来的）' : `第 ${l.n} 圈` + (m.off ? `　${m.off.res}` : '');
  const o = m && m.off;
  $('topRes').textContent = l && l.live ? `标准 ${r.par}` : l && l.demo ? `示范 ${tEnd(l).toFixed(1)}　标准 ${r.par}` : m ? (o && o.time ? `${o.time.toFixed(3)}　标准 ${r.par}　${sg(o.time - r.par, 3)}` : `到环 ${m.end}　计时 ${fx(m.timer, 2)}　标准 ${r.par}`) : `标准 ${r.par}`;
  const n = $('src');
  const lr = S.live && S.index.races.find(q => q.id === S.live.site);
  n.className = 'src' + (S.live ? ' live' : '');
  n.textContent = (S.live && l && l.live ? '实时' : l && l.demo ? '示范' : '回放') + (lr ? l && l.live ? '' : `　正在飞 ${lr.cn} ${lr.idx}` : '');
  healthBar();
  $('bZone').textContent = '通道 ' + {near: '近段', all: '全程', off: '关'}[S.zone]; $('bZone').classList.toggle('on', S.zone !== 'off');
  $('bWall').textContent = r.obst ? '障碍' : '障碍 未还原'; $('bWall').disabled = !r.obst; $('bWall').classList.toggle('on', !!r.obst && S.walls);
  $('bHist').textContent = S.hist ? `近 ${S.hist} 圈` : '近 0 圈';
  $('bZ').textContent = '高 ×' + S.zx; $('bOrig').classList.toggle('on', S.orig); $('bRot').classList.toggle('on', S.rot); $('bRot').disabled = S.cam !== 'orbit'; $('bOrig').disabled = !r.learned;
  $('bFollow').classList.toggle('on', S.follow); $('bCam').classList.toggle('on', S.camOn);
  [...$('camMode').children].forEach(b => b.classList.toggle('on', b.dataset.c === S.cam));
  [...$('spd').children].forEach(b => b.classList.toggle('on', +b.dataset.s === S.speed));
  $('bPlay').textContent = S.play ? '暂停' : '播放';
}
// 顶栏右边：真机多久没更新、最近存盘那一圈的快慢、整机占用
function healthBar() {
  const m = S.index && S.index.newest && S.index.newest.ms, a = S.liveAge, on = !!S.live;
  const age = on ? `<b>真机 在飞</b>` : `<b class="${a == null || a > 120 ? 'fin' : ''}">真机 ${a == null ? '没有实时数据' : ago(a) + '没更新'}</b>`;
  const s = age + (m && fin(m[0]) ? `<b class="${m[0] > SLOW ? 'slow' : ''}">每轮 ${Math.round(m[0])} / ${Math.round(m[1])} ms</b><b class="${m[3] > SLOW ? 'slow' : ''} x">滞后 ${Math.round(m[3])} ms</b>` : '') + (fin(S.cpu) ? `<b class="${S.cpu >= 90 ? 'fin' : ''} x">处理器 ${S.cpu}%</b>` : '');
  if (healthBar.s !== s) { healthBar.s = $('hp').innerHTML = s; $('hp').title = '每轮：最近存盘那一圈的中位 / 95%，超过 40 变红。滞后：画面到手时已经过了多久（中位）。处理器：整机占用。\n' + (S.liveWhy || ''); }
}
const msg = s => { $('viewMsg').textContent = msg.s = s; };
function setFollow(v) { S.follow = v; $('bFollow').classList.toggle('on', v); if (v && S.index && S.index.newest) { lastRev = ''; } }
function setCam(c) { if (S.cam === c) return V.home(); S.cam = c; if (c !== 'orbit') S.rot = false; if (c !== 'chase') V.home(); S.dirty = true; labels(); hash(); }
function seek(t) { if (!S.lap || S.lap.live) return; S.t = clamp(t, tBeg(S.lap), tEnd(S.lap)); S.dirty = true; }
function seekRing(k) { if (!S.lap) return; for (let i = 0; i < S.lap.len; i++) if (S.lap.c.k[i] === k) return seek(S.lap.c.T[i] + 1e-3); msg(`这一圈没飞到环 ${k}`); setTimeout(() => msg.s.startsWith('这一圈没飞到') && msg(''), 2500); }
function setPlay(v) { S.play = v; if (v && S.lap && S.t >= tEnd(S.lap) - .02) S.t = tBeg(S.lap); labels(); S.dirty = true; }
function stepLap(d) { const L = S.race.laps, i = S.lap && !S.lap.demo ? L.findIndex(l => l.n === S.lap.n) : L.length, j = clamp(i + d, 0, L.length - 1); if (L[j]) openLap(L[j].n, true); }
function stepRace(d) { const R = S.index.races, i = R.findIndex(r => r.id === S.race.id); openRace(R[(i + d + R.length) % R.length].id, true); }
function toggleCam(v = !S.camOn) { S.camOn = v; $('camImg').hidden = !v; $('camMsg').hidden = true; $('hudTitle').textContent = v ? '实机画面' : '机头视角（按记录重画）'; $('cHud').style.visibility = v ? 'hidden' : ''; labels(); if (v) camPull(); }
async function camPull() {
  clearTimeout(camTimer);
  if (!S.camOn || document.hidden) return;
  try {
    const b = await (await get('/api/cam.jpg')).blob(), u = URL.createObjectURL(b), im = $('camImg');
    im.onload = () => URL.revokeObjectURL(u); im.src = u; $('camMsg').hidden = true;
    camTimer = setTimeout(camPull, 60);
  } catch (e) { $('camMsg').hidden = false; $('camMsg').textContent = '抓不到画面：' + e.message; camTimer = setTimeout(camPull, 4000); }
}

// ---------------- 轮询
async function poll() {
  if (document.hidden && S.index) return;
  try {
    const ix = await (await get('/api/index')).json(), first = !S.index;
    S.index = ix;
    if (first) $('selRace').innerHTML = [...new Set(ix.races.map(r => r.cn))].map(cn => `<optgroup label="${esc(cn)}">` + ix.races.filter(r => r.cn === cn).map(r => `<option value="${r.id}">${esc(title(r))}</option>`).join('') + '</optgroup>').join('');
    if (S.race) drawWall();
    healthBar();
    if (S.page === 'over' && ix.rev !== lastRev) ovAt = 0;
    drawLog(await (await get('/api/events')).json());
    if (!first && S.race && ix.rev !== lastRev && !S.live) {
      const nw = ix.newest;
      if (S.follow && nw && (nw.race !== S.race.id || !S.race.laps.some(l => l.n === nw.lap))) { await openRace(nw.race); setPlay(true); }
      else {                                           // 数据变了，但不打断正在看的这一圈
        const r = await loadRace(S.race.id);
        if (r.id === S.race.id) {
          const moved = r.sig !== S.race.sig, n = S.lap && S.lap.n, t = S.t;
          S.race = r; S.demoLap = r.map ? demoLap(r.map) : null; fillLaps(); if (moved) V.build(); V.obstacles(); loadCor();
          const m = r.laps.find(l => l.n === n);
          S.lap = m ? await fetchLap(r.id, m) : S.demoLap; S.t = t; $('selLap').value = S.lap ? S.lap.n : 'demo';
          await setGhost(); refresh(); if (moved) loadPast();
        }
      }
    }
    lastRev = ix.rev;
    if (msg.s && msg.s.startsWith('服务')) msg('');
  } catch (e) { msg('服务没有回应：' + e.message); }
  $('clock').textContent = hm(Date.now() / 1000, 1);
}
let liveBuf = null;
async function pollLive() {
  let next = 1500;
  try {
    if (!document.hidden) {
      const q = await (await get('/api/live')).json();
      S.liveAge = q.age; S.cpu = q.cpu;
      if (q.ok && q.d && S.index && S.index.races.some(r => r.id === q.d.site)) { S.liveWhy = ''; if (S.page !== 'race') { const s = !S.live || S.live.site !== q.d.site; S.live = q.d; next = 1000; if (s) drawOver(); healthBar(); } else { next = 40; await pushLive(q.d); } }
      else { S.liveWhy = q.why || 'live.json 里没有认得的场次'; healthBar(); if (S.live) { S.live = liveBuf = null; labels(); lastRev = 'x'; if (S.page === 'over') ovAt = 0; if (S.lap && S.lap.live) { await openRace(S.race.id); setPlay(true); } } }
    }
  } catch { }
  setTimeout(pollLive, next);
}
async function pushLive(d) {
  const start = !S.live;
  S.live = d;
  if (start) labels();
  if (!S.follow || !S.race) return;
  if (S.race.id !== d.site) { await openRace(d.site); setFollow(true); }
  const tm = fin(d.timer) ? d.timer : liveBuf && liveBuf.len ? tEnd(liveBuf) + .1 : 0;
  if (!liveBuf || liveBuf.site !== d.site || liveBuf.len && tm < tEnd(liveBuf) - 1) {
    const c = {};
    for (const q of COLS) c[q] = new Float32Array(6000).fill(NaN);
    liveBuf = mkLap('live', c, 0); liveBuf.live = true; liveBuf.site = d.site; S.play = false;
  }
  const c = liveBuf.c, i = liveBuf.len;
  if (i >= 6000 || i && tm <= c.T[i - 1]) return;
  const R = S.race.map && S.race.map.rings[d.ring], o = R && fin(d.tx) ? [R[0] - d.tx, R[1] - d.ty, R[2] - (d.tz ?? R[2])] : [0, 0, 0], k = d.keys || [], s = d.seen || [], v = x => x ?? NaN;
  const row = {T: tm, timer: v(d.timer), x: d.x + o[0], y: d.y + o[1], z: d.z + o[2], psi: d.psi, vx: v(d.vx), vy: v(d.vy), vz: v(d.vz), k: d.ring, tx: d.tx + o[0], ty: d.ty + o[1], tz: v(d.tz) + o[2], kf: v(k[0]), ks: v(k[1]), ky: v(k[2]), kc: v(k[3]), sx: v(s[0]), sy: v(s[1]), sr: v(s[2]), comp: v(d.compass), acc: NaN, zl: v(d.zl) + o[2]};
  liveBuf.analog = d.analog;
  for (const q in row) c[q][i] = row[q];
  liveBuf.len++;
  if (S.lap !== liveBuf) {
    S.lap = liveBuf; msg('');
    if (!$('selLap').querySelector('[value=live]')) $('selLap').insertAdjacentHTML('afterbegin', '<option value="live">实时</option>');
    $('selLap').value = 'live'; loadPast(); slow = true;
  }
  if (Math.abs(S.t - tm) > .8) S.t = tm;
  V.current(); S.dirty = true; labels();
  if (Date.now() - stripAt > 500) { stripDirty = true; stripAt = Date.now(); }      // 曲线底图重画一次要好几毫秒，半秒一次就够
}

// ---------------- 画
let prev = 0, lastK = -1, stripAt = 0;
function tick(now) {
  requestAnimationFrame(tick);
  if (now - prev < (S.live ? 32 : 15)) return;         // 真机在飞时只画 30 帧，平时 60，显卡留给串流
  const dt = Math.min(.1, (now - prev) / 1000);
  prev = now;
  if (!S.race || S.page !== 'race') return;
  if (S.play && S.lap && !S.lap.live) { S.t += dt * S.speed; if (S.t >= tEnd(S.lap)) { S.t = tEnd(S.lap); S.play = false; labels(); } S.dirty = true; }
  if (S.lap && S.lap.live && S.lap.len > 1) {         // 比最新一帧晚 0.15 秒，中间插值
    const e = tEnd(S.lap);
    if (S.t < e) { S.t = Math.min(e, S.t + dt * clamp(1 + (e - .15 - S.t) * 3, .2, 4)); S.dirty = true; }
  }
  if (S.rot) S.dirty = true;
  if (!S.dirty && !slow && !stripDirty) return;
  S.i = S.lap && S.lap.len ? at(S.lap, S.t) : 0;
  const k = S.lap && S.lap.len ? S.lap.c.k[S.i] : -1;
  if (stripDirty) buildStrip();
  if (slow) { drawWall(); drawHist(); drawLaps(); if (S.tab === 'corr') drawCorr(); logEnd(); }
  if (slow || k !== lastK && S.low === 'heat') drawLow();
  lastK = k; slow = stripDirty = S.dirty = false;
  V.frame(); drawHud(); drawRead(); drawStrip(); if (S.tab === 'sec') drawSec();
}
new ResizeObserver(() => { slow = stripDirty = S.dirty = true; if (S.page === 'over' && OV) drawLine(); }).observe(document.body);

// ---------------- 按钮和按键
$('selRace').onchange = e => { openRace(e.target.value, true); e.target.blur(); };
$('selLap').onchange = e => { const v = e.target.value; if (v !== 'live') openLap(v === 'demo' ? v : +v, true); e.target.blur(); };
$('bPrevRace').onclick = () => stepRace(-1); $('bNextRace').onclick = () => stepRace(1);
$('bPrevLap').onclick = () => stepLap(-1); $('bNextLap').onclick = () => stepLap(1);
$('bFollow').onclick = () => { setFollow(!S.follow); if (S.follow) poll(); };
const help = () => $('help').hidden = !$('help').hidden;
$('bHelp').onclick = $('help').onclick = help;
$('camMode').onclick = e => { const b = e.target.closest('button'); if (b) setCam(b.dataset.c); };
$('spd').onclick = e => { const b = e.target.closest('button'); if (b) { S.speed = +b.dataset.s; labels(); } };
$('bPlay').onclick = () => setPlay(!S.play);
$('bCam').onclick = () => toggleCam();
const act = {
  h() { S.hist = [0, 5, 10, 20][([0, 5, 10, 20].indexOf(S.hist) + 1) % 4]; labels(); loadPast(); },
  async g() { S.ghost = {demo: 'best', best: 'none', none: 'demo'}[S.ghost]; await setGhost(); slow = stripDirty = S.dirty = true; },
  o() { if (S.race.learned) { S.orig = !S.orig; S.dirty = true; labels(); } },
  z() { S.zx = {1: 2, 2: 4, 4: 1}[S.zx]; S.dirty = true; labels(); },
  t() { S.zone = {near: 'all', all: 'off', off: 'near'}[S.zone]; S.dirty = true; labels(); },
  b() { if (S.race.obst) { S.walls = !S.walls; S.dirty = true; labels(); } },
  x() { setTab(S.tab === 'sec' ? 'corr' : 'sec'); },
  l() { const T = ['curve', 'cmp', 'heat', 'why', 'sim']; setLow(T[(T.indexOf(S.low) + 1) % T.length]); },
  r() { if (S.cam === 'orbit') { S.rot = !S.rot; labels(); } },
};
$('bHist').onclick = act.h; $('bGhost').onclick = act.g; $('bOrig').onclick = act.o; $('bZ').onclick = act.z; $('bRot').onclick = act.r; $('bZone').onclick = act.t; $('bWall').onclick = act.b;
const SP = [.25, 1, 2, 4, 10];
addEventListener('keydown', e => {
  if (e.ctrlKey || e.metaKey || e.altKey || !S.race || e.target.tagName === 'SELECT') return;
  if (e.key === '0') { setPage(S.page === 'over' ? 'race' : 'over'); return e.preventDefault(); }
  if (S.page !== 'race') return;
  const k = e.key.toLowerCase(), d = e.shiftKey ? .1 : 1, ring = S.lap && S.lap.len ? S.lap.c.k[S.i] : 0;
  const f = {' ': () => setPlay(!S.play), arrowleft: () => seek(S.t - d), arrowright: () => seek(S.t + d), ',': () => seekRing(ring - 1), '.': () => seekRing(ring + 1), '[': () => stepLap(-1), ']': () => stepLap(1),
    pageup: () => stepRace(-1), pagedown: () => stepRace(1), 1: () => setCam('orbit'), 2: () => setCam('chase'), 3: () => setCam('plan'), 4: () => setCam('side'), f: () => $('bFollow').click(), c: () => toggleCam(),
    home: () => V.home(), '?': help, '/': help, escape: () => { $('help').hidden = true; S.pin = -1; slow = S.dirty = true; }, '-': () => { S.speed = SP[Math.max(0, SP.indexOf(S.speed) - 1)]; labels(); }, '=': () => { S.speed = SP[Math.min(4, SP.indexOf(S.speed) + 1)]; labels(); }, ...act}[k];
  if (f) { e.preventDefault(); if (e.target.tagName === 'BUTTON') e.target.blur(); f(); }
});
addEventListener('hashchange', () => location.reload());
document.addEventListener('visibilitychange', () => { if (!document.hidden) { poll(); if (S.camOn) camPull(); S.dirty = true; loadOver(); loadPlan(); } });

setTab('sec'); setLow('curve');
(async () => {
  await poll();
  if (!S.index) return setTimeout(() => location.reload(), 3000);
  const q = new URLSearchParams(location.hash.slice(1)), nw = S.index.newest, id = S.index.races.some(r => r.id === q.get('race')) ? q.get('race') : nw ? nw.race : S.index.races[0].id;
  if (q.get('cam') && ['orbit', 'chase', 'plan', 'side'].includes(q.get('cam'))) S.cam = q.get('cam');
  await openRace(id);
  const n = q.get('lap');
  if (S.race && n && (n === 'demo' || S.race.laps.some(l => l.n === +n))) await openLap(n === 'demo' ? n : +n, true);
  if (nw && S.race && (S.race.id !== nw.race || S.lap && S.lap.n !== nw.lap)) setFollow(false);
  if (q.get('t')) { S.play = false; seek(+q.get('t')); labels(); } else setPlay(true);
  if (['curve', 'cmp', 'heat', 'why', 'sim'].includes(q.get('low'))) setLow(q.get('low'));
  if (q.get('page') === 'over') setPage(q.get('page'));
  requestAnimationFrame(tick);
  setInterval(poll, 4000);
  pollLive();
})();
