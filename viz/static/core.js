'use strict';
// 状态、取数、公用函数。单位：长度 R（圆环外半径），时间秒，角度弧度（x 朝北，y 朝东，z 朝上，航向顺时针）。
const $ = id => document.getElementById(id);
const C = {bg: '#0c0e0f', p: '#121516', rule: '#2b3133', rule2: '#40484b', t: '#c6cccd', d: '#869093', w: '#f1f4f4',
           loss: '#ff8a1f', ok: '#5fae7e', hit: '#ff4236', tgt: '#dfe83a', spd: '#58b4d6'};
const NUM = 'Consolas, "Microsoft YaHei UI", monospace', UI = 'Bahnschrift, "Microsoft YaHei UI", sans-serif';
const FOCAL = .768, ASPECT = 16 / 9, HORIZON = .49, RETICLE = .46, VMAX = 16;      // 镜头参数同 topfun/control.py

const COLS = ['T', 'timer', 'x', 'y', 'z', 'psi', 'vx', 'vy', 'vz', 'k', 'tx', 'ty', 'tz', 'kf', 'ks', 'ky', 'kc', 'sx', 'sy', 'sr', 'comp', 'acc', 'tgo', 'motion', 'D', 'age', 'cs', 'cr', 'ch', 'loop', 'zl'];
const SLOW = 40;                                       // 每轮处理超过这么多毫秒算慢，同 server.py
const S = {index: null, race: null, lap: null, t: 0, i: 0, play: false, speed: 1, follow: true, cam: 'orbit', hist: 5, ghost: 'demo',
           orig: false, zone: 'near', walls: true, cor: null, zx: 1, rot: false, live: null, liveWhy: '', camOn: false, trails: new Map(), dirty: true, hoverRing: -1};

const clamp = (x, a, b) => x < a ? a : x > b ? b : x;
const lerp = (a, b, f) => a + (b - a) * f;
const deg = a => a * 180 / Math.PI;
const wrap = d => ((d + 180) % 360 + 360) % 360 - 180;            // 度，-180..180
const fin = Number.isFinite;
const RISK = [[0, 52, 112, 84], [.06, 82, 92, 78], [.2, 150, 58, 44], [.5, 255, 66, 54]], riskC = v => ramp(RISK, v);      // 规划器代价，秒/R
const fx = (x, n = 1) => fin(x) ? (Object.is(+x.toFixed(n), -0) ? 0 : x).toFixed(n) : '—';
const sg = (x, n = 1) => fin(x) ? (x >= 0 ? '+' : '−') + Math.abs(x).toFixed(n) : '—';
const hm = (t, s) => { const d = new Date(t * 1000), p = x => String(x).padStart(2, '0'); return p(d.getHours()) + ':' + p(d.getMinutes()) + (s ? ':' + p(d.getSeconds()) : ''); };
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

// 颜色：速度一条蓝灰→白，损失一条灰→橙，比示范快是绿
function ramp(stops, x) {
  for (let i = 1; i < stops.length; i++) if (x <= stops[i][0]) {
    const a = stops[i - 1], b = stops[i], f = clamp((x - a[0]) / (b[0] - a[0]), 0, 1);
    return [lerp(a[1], b[1], f), lerp(a[2], b[2], f), lerp(a[3], b[3], f)];
  }
  return stops[stops.length - 1].slice(1);
}
const SPD = [[0, 58, 74, 84], [6, 44, 118, 150], [11, 88, 180, 214], [16, 236, 248, 252]];
const LOSS = [[-1, 95, 174, 126], [-.15, 52, 84, 66], [.1, 47, 53, 55], [.5, 96, 62, 32], [1.5, 184, 98, 26], [3, 255, 138, 31]];
const spdC = v => ramp(SPD, v), lossC = v => ramp(LOSS, v);
const css = c => `rgb(${c[0] | 0},${c[1] | 0},${c[2] | 0})`;

function fit(cv) {                                     // 按实际像素设画布，返回 CSS 尺寸下的 2D 环境
  const r = cv.getBoundingClientRect(), d = devicePixelRatio || 1, w = Math.round(r.width * d), h = Math.round(r.height * d);
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  const g = cv.getContext('2d');
  g.setTransform(d, 0, 0, d, 0, 0);
  g.clearRect(0, 0, r.width, r.height);
  return [g, r.width, r.height];
}
function line(g, pts, col, w = 1) { g.strokeStyle = col; g.lineWidth = w; g.beginPath(); pts.forEach((p, i) => i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1])); g.stroke(); }
function txt(g, s, x, y, col = C.t, al = 'left', font = '11px ' + NUM) { g.font = font; g.fillStyle = col; g.textAlign = al; g.textBaseline = 'middle'; g.fillText(s, x, y); }
function tip(e, s) {
  const t = $('tip');
  if (!s) { t.hidden = true; return; }
  t.textContent = I18N.t(s); t.hidden = false;
  const w = t.offsetWidth, h = t.offsetHeight;
  t.style.left = Math.min(e.clientX + 14, innerWidth - w - 4) + 'px';
  t.style.top = (e.clientY + 16 + h > innerHeight ? e.clientY - h - 8 : e.clientY + 16) + 'px';
}

async function get(u) {
  const r = await fetch(u);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.status);
  return r;
}

// ---------------- 一圈：c 里每列一个 Float32Array
function mkLap(n, cols, len) { return {n, c: cols, len}; }
async function fetchLap(race, meta) {
  const key = race + '/' + meta.n;
  const old = S.trails.get(key);
  if (old && old.rows === meta.rows && old.sig === S.race.sig) return old;
  const r = await get(`/api/lap?id=${race}&n=${meta.n}`), names = r.headers.get('X-Cols').split(','), a = new Float32Array(await r.arrayBuffer());
  const m = names.length, len = a.length / m, c = {};
  names.forEach((q, j) => { const v = c[q] = new Float32Array(len); for (let i = 0; i < len; i++) v[i] = a[i * m + j]; });
  const lap = mkLap(meta.n, c, len);
  lap.rows = meta.rows; lap.old = r.headers.get('X-Old') === '1'; lap.sig = S.race.sig; lap.meta = meta;
  S.trails.set(key, lap);
  if (S.trails.size > 60) S.trails.delete(S.trails.keys().next().value);
  return lap;
}

// 示范线上的点 [[x,y,z],...]，含两端
function legPoints(map, k) {
  const b = map.rings[k], a = k ? map.rings[k - 1] : [0, 0, 0];
  if (!a || !b) return [];
  const w = map.paths[k] ? map.paths[k][1] : [];
  return [a, ...w.map(p => [0, 1, 2].map(i => a[i] + p[0] * (b[i] - a[i]) + p[i + 1])), b];
}
const ringKeys = map => map ? Object.keys(map.rings).map(Number).sort((a, b) => a - b) : [];

// 示范当成一圈来放：每段的点按时间均匀分布，速度、航向由相邻点算出。没有按键和识别数据。
function demoLap(map) {
  const P = [];
  let t = 0;
  for (const k of ringKeys(map)) {
    if (!map.paths[k]) continue;
    const q = legPoints(map, k), T = map.paths[k][0];
    q.forEach((p, i) => { if (i || !P.length) P.push([t + T * i / (q.length - 1), ...p, k]); });
    t += T;
  }
  if (P.length < 3) return null;
  const n = P.length, c = {};
  for (const q of COLS) c[q] = new Float32Array(n).fill(NaN);
  P.forEach((p, i) => {
    const a = P[Math.max(0, i - 2)], b = P[Math.min(n - 1, i + 2)], dt = b[0] - a[0] || 1e-3, R = map.rings[p[4]];
    c.T[i] = c.timer[i] = p[0]; c.x[i] = p[1]; c.y[i] = p[2]; c.z[i] = p[3]; c.k[i] = p[4];
    c.vx[i] = (b[1] - a[1]) / dt; c.vy[i] = (b[2] - a[2]) / dt; c.vz[i] = (b[3] - a[3]) / dt; c.psi[i] = Math.atan2(c.vy[i], c.vx[i]);
    c.tx[i] = R[0]; c.ty[i] = R[1]; c.tz[i] = R[2]; c.D[i] = 0;
  });
  const lap = mkLap('demo', c, n);
  lap.demo = true;
  return lap;
}

function at(lap, t) {                                  // 最后一个 T <= t 的行
  let a = 0, b = lap.len - 1;
  const T = lap.c.T;
  while (a < b) { const m = (a + b + 1) >> 1; if (T[m] <= t) a = m; else b = m - 1; }
  return a;
}
// t 时刻的位姿；换环时的跳变不插值
function pose(lap, t) {
  const i = at(lap, t), c = lap.c, j = Math.min(i + 1, lap.len - 1), dt = c.T[j] - c.T[i];
  let f = dt > 0 ? clamp((t - c.T[i]) / dt, 0, 1) : 0;
  if (c.k[i] !== c.k[j] || dt > .5) f = 0;
  let dp = c.psi[j] - c.psi[i];
  dp = Math.atan2(Math.sin(dp), Math.cos(dp));
  return {i, x: lerp(c.x[i], c.x[j], f), y: lerp(c.y[i], c.y[j], f), z: lerp(c.z[i], c.z[j], f), psi: c.psi[i] + dp * f, k: c.k[i], v: Math.hypot(c.vx[i], c.vy[i])};
}
const tEnd = lap => lap && lap.len ? lap.c.T[lap.len - 1] : 0;
const tBeg = lap => lap && lap.len ? lap.c.T[0] : 0;
const finished = l => !!(l.off && l.off.time);
const isOld = l => (l.fit ?? 0) > 3;
function result(l) {                                   // [短字, 颜色类]
  if (!l.off) return ['没记下', 'dim'];
  if (l.off.time) return [l.off.time < S.race.par ? '达标' : '飞完', l.off.time < S.race.par ? 'ok' : 'fin'];
  const r = l.off.res;
  return r.startsWith('赶不上') ? ['赶不上', ''] : [r.slice(0, 4), /坠毁|卡住/.test(r) ? 'hit' : ''];
}
const bestLap = () => S.race ? S.race.laps.filter(finished).sort((a, b) => a.off.time - b.off.time)[0] : null;
const lossOf = () => S.lap && S.lap.meta && !isOld(S.lap.meta) ? S.lap.meta.loss : null;
