'use strict';
// 飞过的通道、规划器的危险表：取数、横截面、整段摊平图。
S.tab = 'sec';
async function loadCor() {
  const race = S.race;
  try {
    const d = await (await get('/api/corridor?id=' + race.id)).json();
    if (S.race.id !== race.id) return;
    S.cor = d; V.corridor();
  } catch (e) { S.cor = null; V.corridor(); drawSec.err = e.message; }
  S.dirty = true;
}
function setTab(t) {
  S.tab = t;
  [...$('tabs').children].forEach(b => b.classList.toggle('on', b.dataset.t === t));
  $('cSec').hidden = t !== 'sec'; $('cCorr').hidden = $('corrHead').hidden = $('corr').hidden = t !== 'corr';
  $('corrNote').textContent = ''; slow = S.dirty = true;
}
$('tabs').onclick = e => { const b = e.target.closest('button'); if (b) setTab(b.dataset.t); };
const corTip = k => { const g = S.cor && S.cor.legs[k]; return !S.cor ? '' : !g || !g.laps ? '\n通道 无数据' : `\n通道样本 ${g.laps} 圈，其中 ${g.hitLaps} 圈碰过`; };

// 飞机相对第 k 段示范线的 [沿路, 偏右, 偏高]。存盘的圈用服务器按 tunnel.project 算好的；实时和示范在这里现算
const rails = {};
function rail(k) {
  if (rails.map !== S.race.map) { for (const q in rails) delete rails[q]; rails.map = S.race.map; }
  return rails[k] || (rails[k] = V.railOf(S.race.map, k));
}
function project(k, p) {
  const r = rail(k);
  let b = [1e9, 0, 0, 0];
  for (let i = 1; i < r.P.length; i++) {
    const a = r.P[i - 1], q = r.P[i], ux = q[0] - a[0], uy = q[1] - a[1], n2 = ux * ux + uy * uy + 1e-9, f = clamp(((p[0] - a[0]) * ux + (p[1] - a[1]) * uy) / n2, 0, 1);
    const ex = p[0] - a[0] - f * ux, ey = p[1] - a[1] - f * uy, d = Math.hypot(ex, ey);
    if (d < b[0]) b = [d, r.L[i - 1] + f * (r.L[i] - r.L[i - 1]), (-ex * uy + ey * ux) / Math.sqrt(n2), p[2] - a[2] - f * (q[2] - a[2])];
  }
  return b.slice(1);
}
function where() {
  const l = S.lap, P = pose(l, S.t), c = l.c, i = P.i;
  if (!S.race.map.rings[P.k] || l.old) return {k: P.k, o: null};
  return {k: P.k, o: l.demo || l.live ? project(P.k, [P.x, P.y, P.z]) : fin(c.cs[i]) ? [c.cs[i], c.cr[i], c.ch[i]] : null, P};
}
const SEC = {};
// 障碍物和第 k 段沿路 s 处横截面的交：[[左, 右, 底, 顶], ...]，绝对高度
function slice(B, k, s) {
  const r = rail(k), c = V.railAt(r, s), a = V.railAt(r, s - .9), b = V.railAt(r, s + .9), l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, n = [-(b[1] - a[1]) / l, (b[0] - a[0]) / l], out = [];
  for (const [x, y, z0, z1, rx, ry] of B) {
    if (Math.abs(x - c[0]) > 5 + rx || Math.abs(y - c[1]) > 5 + ry) continue;
    let lo = -5, hi = 5;
    for (const [d, q, h] of [[n[0], x - c[0], rx], [n[1], y - c[1], ry]]) { if (Math.abs(d) < 1e-6) { if (Math.abs(q) > h) hi = -9; } else { const u = (q - h) / d, v = (q + h) / d; lo = Math.max(lo, Math.min(u, v)); hi = Math.min(hi, Math.max(u, v)); } }
    if (hi - lo > .02) out.push([lo, hi, z0, z1]);
  }
  return out;
}
function hatch(g, x, y, w, h) { g.save(); g.beginPath(); g.rect(x, y, w, h); g.clip(); g.strokeStyle = '#4a5356'; g.lineWidth = 1; g.beginPath(); for (let i = -h; i < w; i += 6) { g.moveTo(x + i, y + h); g.lineTo(x + i + h, y); } g.stroke(); g.restore(); }
const cross = (g, x, y, e, c) => { line(g, [[x - e, y - e], [x + e, y + e]], c, 1.4); line(g, [[x - e, y + e], [x + e, y - e]], c, 1.4); };

function drawSec() {
  const [g, w, h] = fit($('cSec')), note = $('corrNote'), D = S.cor, t = (s, x, y, c = C.d, a = 'left') => txt(g, s, x, y, c, a, '11px ' + UI);
  SEC.at = null;
  if (!S.lap || !S.lap.len || !D) { t(drawSec.err ? '通道读不出来：' + drawSec.err : '正在算通道', 8, 14); note.textContent = ''; return; }
  const {k, o} = where(), L = D.legs[k];
  if (!L) { t(`第 ${k} 段没有示范线，没有通道`, 8, 14); note.textContent = ''; return; }
  const s = o ? clamp(o[0], 0, L.L) : 0, row = clamp(Math.round(s / (L.L || 1) * (L.n - 1)), 0, L.n - 1), hp = V.planH(L, s);
  note.textContent = `第 ${k} 段　沿路 ${o ? s.toFixed(1) : '—'} / ${L.L.toFixed(1)} R`;
  // 上：正对飞行方向看过去的截面。下：同一横轴的代价曲线
  const big = h > 250, x0 = 34, x1 = w - 8, u = (x1 - x0) / 10, X = r => (x0 + x1) / 2 + r * u, cap = 16, axis = 13, ch = big ? 56 : clamp(h * .27, 30, 44), mapH = big ? h * .34 : 0;
  const top = cap, bot = h - mapH - axis - ch - 4, mid = (top + bot) / 2, uz = Math.min(u, (bot - top) / 3.4), Z = z => mid - z * uz, near = L.S.filter(q => o && Math.abs(q[0] - s) <= 1.2), hits = near.filter(q => q[3]);
  const nLaps = new Set(near.map(q => q[4])).size;
  if (!L.laps) t(`无数据：这一段没有可用的飞行样本`, 8, 8, C.loss);
  else if (!o) t(S.lap.old ? '旧地图飞的圈，算不出偏移' : '这一刻算不出偏移', 8, 8, C.loss);
  else if (!near.length) t(`此处无数据（全段有 ${L.laps} 圈）`, 8, 8, C.loss);
  else t(`前后 1.2 R：${nLaps} 圈 ${near.length} 个样本，碰 ${hits.length}${L.laps < 5 ? '　样本少' : ''}`, 8, 8, C.t);
  if (o) txt(g, `机 ${sg(o[1])} / ${sg(o[2])}`, w - 8, 8, C.w, 'right');
  for (const r of [-4, -2, 0, 2, 4]) line(g, [[Math.round(X(r)) + .5, top], [Math.round(X(r)) + .5, bot]], r ? '#1f2527' : C.rule2);
  for (const z of [-1, 0, 1]) { line(g, [[x0, Math.round(Z(z)) + .5], [x1, Math.round(Z(z)) + .5]], z ? '#1f2527' : C.rule2); txt(g, z ? sg(z, 0) : '0', x0 - 4, Z(z), C.d, 'right', '10px ' + NUM); }
  g.save(); g.beginPath(); g.rect(x0, top, x1 - x0, bot - top); g.clip();
  g.setLineDash([5, 4]); line(g, [[x0, Z(hp)], [x1, Z(hp)]], C.tgt, 1); g.setLineDash([]);
  const walls = S.walls && S.race.obst ? S.race.obst.boxes : null;
  if (walls) { const z = V.railAt(rail(k), s)[2]; for (const [a, e, z0, z1] of slice(walls, k, s)) { g.fillStyle = '#343c3e'; g.fillRect(X(a), Z(z1 - z), X(e) - X(a), (z1 - z0) * uz); g.strokeStyle = '#96a0a3'; g.lineWidth = 1; g.strokeRect(X(a), Z(z1 - z), X(e) - X(a), (z1 - z0) * uz); } }
  for (const q of near) if (!q[3]) { g.fillStyle = '#6fbf90'; g.fillRect(X(q[1]) - 1.5, Z(q[2]) - 1.5, 3, 3); }
  for (const q of hits) cross(g, X(q[1]), Z(q[2]), 4, C.hit);
  line(g, [[X(0) - 6, Z(0)], [X(0) + 6, Z(0)]], '#a4adaf', 2); line(g, [[X(0), Z(0) - 6], [X(0), Z(0) + 6]], '#a4adaf', 2);
  if (o) { const x = X(clamp(o[1], -5, 5)), y = Z(clamp(o[2], -1.7, 1.7)); line(g, [[x - 9, y], [x + 9, y]], C.w, 2); line(g, [[x, y], [x, y - 6]], C.w, 2); g.strokeStyle = C.w; g.lineWidth = 1.4; g.strokeRect(x - 3, y - 3, 6, 6); }
  g.restore();
  // 代价曲线：没样本的横向位置打斜线
  const y0 = bot + ch + 2, y1 = bot + 6, Y = v => y0 - v / D.top * (y0 - y1), n = D.nr, cell = j => { const q = (row * n + j) * 3; return [L.raw[q] / 250 * D.top, L.raw[q + 1], L.raw[q + 2]]; };
  line(g, [[0, bot + .5], [w, bot + .5]], C.rule);
  if (!L.raw) return;
  for (let j = 0; j < n; j++) {
    const [v, a, b] = cell(j), r = (j - (n - 1) / 2) * D.dr, xa = Math.max(x0, X(r - D.dr / 2)), wd = Math.min(x1, X(r + D.dr / 2)) - xa;
    if (a || b) { g.fillStyle = css(riskC(v)); g.fillRect(xa, Math.min(Y(v), y0 - 2), wd + .4, Math.max(2, y0 - Y(v))); }
  }
  for (let j = 0; j < n;) { const e0 = cell(j); if (e0[1] || e0[2]) { j++; continue; } let e = j; while (e < n && !cell(e)[1] && !cell(e)[2]) e++; const xa = Math.max(x0, X((j - n / 2) * D.dr)), xb = Math.min(x1, X((e - n / 2) * D.dr)); hatch(g, xa, y1 - 2, xb - xa, y0 - y1 + 2); if (xb - xa > 46) { g.fillStyle = C.p; g.fillRect((xa + xb) / 2 - 19, y1 + 1, 38, 13); t('无数据', (xa + xb) / 2, y1 + 8, C.d, 'center'); } j = e; }
  line(g, Array.from({length: n}, (_, j) => [clamp(X((j - (n - 1) / 2) * D.dr), x0, x1), Y(cell(j)[0])]), C.t, 1);
  txt(g, String(D.top), x0 - 4, y1 + 1, C.d, 'right', '10px ' + NUM); txt(g, '0', x0 - 4, y0 - 3, C.d, 'right', '10px ' + NUM); if (ch > 38) t('代价', 3, (y0 + y1) / 2);
  if (o) line(g, [[X(clamp(o[1], -5, 5)), bot], [X(clamp(o[1], -5, 5)), y0]], C.w, 1);
  line(g, [[x0, y0 + .5], [x1, y0 + .5]], C.rule2);
  for (const r of I18N.en ? [-2, 0, 2] : [-4, -2, 0, 2, 4]) txt(g, r ? sg(r, 0) : '0', X(r), y0 + 7, C.d, 'center', '10px ' + NUM);
  t('左', x0, y0 + 7); t('右 R', x1, y0 + 7, C.d, 'right');
  SEC.at = {x0, x1, X, n, cell, D, y: y0 + 8, L, k};
  if (!big) return;
  // 整段摊平：横轴沿路，纵轴偏左偏右
  const a = y0 + axis + 20, b = h - 14, W = q => x0 + q / (L.L || 1) * (x1 - x0), Q = r => (a + b) / 2 + r / 5 * (b - a) / 2, dx = (x1 - x0) / L.n, dy = (b - a) / n;
  line(g, [[0, y0 + axis + 1.5], [w, y0 + axis + 1.5]], C.rule); t(`整段摊平　代价表 ${L.n}×${n}　样本 ${L.laps} 圈，碰过 ${L.hitLaps} 圈${L.own ? '　照自己飞通的线' : ''}`, 8, y0 + axis + 11);
  hatch(g, x0, a, x1 - x0, b - a);
  for (let i = 0; i < L.n; i++) for (let j = 0; j < n; j++) { const q = (i * n + j) * 3; if (L.raw[q + 1] || L.raw[q + 2]) { g.fillStyle = css(riskC(L.raw[q] / 250 * D.top)); g.fillRect(x0 + i * dx, a + j * dy, dx + .5, dy + .5); } }
  g.setLineDash([4, 3]); line(g, [[x0, Q(0)], [x1, Q(0)]], '#a4adaf', 1); g.setLineDash([]);
  if (walls) {                                         // 计划高度上下 0.4 R 内碰得到的障碍物
    if (SEC.wk !== k || SEC.wo !== walls || SEC.wc !== D) { Object.assign(SEC, {wk: k, wo: walls, wc: D, w: []}); for (let i = 0; i < L.n; i++) { const q = L.L * i / (L.n - 1), z = V.railAt(rail(k), q)[2] + V.planH(L, q); SEC.w.push(slice(walls, k, q).filter(e => e[2] < z + .4 && e[3] > z - .4)); } }
    g.fillStyle = 'rgba(165,176,179,.8)';
    SEC.w.forEach((v, i) => v.forEach(e => g.fillRect(x0 + i * dx, Q(e[0]), dx + .4, Q(e[1]) - Q(e[0]))));
  }
  if (L.plan.length) line(g, L.plan.map(q => [W(q[0] * L.L), Q(q[1])]), C.tgt, 1);
  for (const q of L.S) if (q[3]) cross(g, W(q[0]), Q(clamp(q[1], -5, 5)), 3, C.hit);
  const c = S.lap.c, tr = [];
  if (!S.lap.demo && !S.lap.live && !S.lap.old) for (let i = 0; i < S.lap.len; i++) if (c.k[i] === k && fin(c.cs[i]) && Math.abs(c.cr[i]) < 5) tr.push([W(c.cs[i]), Q(c.cr[i])]);
  if (tr.length > 1) line(g, tr, C.spd, 1.4);
  if (o) { line(g, [[W(s), a], [W(s), b]], C.w, 1); g.fillStyle = C.w; g.fillRect(W(s) - 2.5, Q(clamp(o[1], -5, 5)) - 2.5, 5, 5); }
  t('左', x0 - 6, a + 6, C.d, 'right'); t('右', x0 - 6, b - 6, C.d, 'right');
  for (const q of [0, .5, 1]) txt(g, (L.L * q).toFixed(0) + (q === 1 ? ' R' : ''), W(L.L * q), h - 6, C.d, ['left', 'center', 'right'][q * 2], '10px ' + NUM);
}
$('cSec').onmousemove = e => {
  const q = SEC.at;
  if (!q || e.offsetX < q.x0 || e.offsetX > q.x1 || e.offsetY > q.y) return tip();
  const j = clamp(Math.round((e.offsetX - q.X(0)) / (q.X(1) - q.X(0)) / q.D.dr + (q.n - 1) / 2), 0, q.n - 1), [v, a, b] = q.cell(j);
  tip(e, `偏右 ${sg((j - (q.n - 1) / 2) * q.D.dr)} R\n规划代价 ${v.toFixed(3)} 秒/R\n` + (a || b ? `${a} 圈从这里干净过去${b ? `，碰过 ${b} 次` : ''}` : '无数据，代价只按离示范线远近估'));
};
$('cSec').onmouseleave = () => tip();

