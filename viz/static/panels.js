'use strict';
// 除立体图以外的面板。慢面板（表、热图、订正）换数据时画一次；快面板（机头视角、读数、曲线游标）随时刻重画。

// ---------------- 42 场
let wallMode = 0;
function drawWall() {
  const ix = S.index, by = {};
  ix.races.forEach(r => (by[r.site] = by[r.site] || []).push(r));
  const cell = r => {
    const p = r.prog, ok = p && p.par !== false, best = p ? p.best : r.flownBest;
    const cls = ok ? 'ok' : best ? 'fin' : r.laps ? 'try' : '';
    const s = wallMode === 1 ? (r.laps ? r.laps + ' 圈' : '·') : wallMode === 2 ? (r.laps ? Math.round(r.busy / 60) + ' 分' : '·') :
      best ? best.toFixed(1) + '/' + r.par : r.laps ? r.laps + ' 圈' : '–/' + r.par;
    const cur = S.race && S.race.id === r.id, fly = S.live ? S.live.site === r.id : r.last && ix.now - r.last < 240 && ix.newest.race === r.id;
    return `<td class="${cls}${cur ? ' cur' : ''}${fly ? ' fly' : ''}" data-id="${r.id}">${s}</td>`;
  };
  $('wall').innerHTML = Object.values(by).map(q => `<tr><td>${esc(q[0].cn)}</td>${q.map(cell).join('')}</tr>`).join('');
  const ok = ix.races.filter(r => r.prog && r.prog.par !== false).length, fi = ix.races.filter(r => r.prog && r.prog.par === false).length;
  const laps = ix.races.reduce((s, r) => s + r.laps, 0), mins = ix.races.reduce((s, r) => s + r.busy, 0) / 60;
  $('wallSum').textContent = wallMode === 1 ? `共 ${laps} 圈` : wallMode === 2 ? `共 ${Math.round(mins)} 分` : `达标 ${ok} 飞完 ${fi}`;
}
$('wallMode').onclick = e => { const b = e.target.closest('button'); if (!b) return; wallMode = +b.dataset.m; [...$('wallMode').children].forEach(q => q.classList.toggle('on', q === b)); drawWall(); };
$('wall').onclick = e => { const d = e.target.closest('td[data-id]'); if (d) openRace(d.dataset.id, true); };
$('wall').onmousemove = e => {
  const d = e.target.closest('td[data-id]');
  if (!d) return tip();
  tip(e, raceTip(S.index.races.find(q => q.id === d.dataset.id)));
};
function raceTip(r) {
  const p = r.prog;
  return `${r.cn} 第 ${r.idx} 场　${r.name}\n标准 ${r.par} 秒　${r.rings} 环\n` + (p ? `${p.par === false ? '飞完未达标' : '达标'}　最好 ${p.best} 秒　${p.when}\n` : r.flownBest ? `未通过　完赛最好 ${r.flownBest} 秒\n` : '') +
    (r.laps ? `${r.laps} 圈，在飞 ${(r.busy / 60).toFixed(1)} 分　末圈 ${hm(r.last)}` : '没飞过');
}
$('wall').onmouseleave = () => tip();

// ---------------- 各圈到达位置
function drawHist() {
  const [g, w, h] = fit($('cHist')), L = S.race.laps, N = ringKeys(S.race.map).length - 1, x0 = 24, x1 = w - 6, y0 = h - 6, y1 = 6;
  const Y = v => y0 - (y0 - y1) * clamp(v / Math.max(1, N), 0, 1);
  for (const v of [0, .5, 1]) { line(g, [[x0, Y(N * v) + .5], [x1, Y(N * v) + .5]], C.rule); txt(g, Math.round(N * v), x0 - 4, Y(N * v), C.d, 'right', '10px ' + NUM); }
  drawHist.map = null;
  if (!L.length) { txt(g, '没飞过', x0 + 8, h / 2, C.d); $('histNote').textContent = ''; return; }
  const bw = (x1 - x0) / L.length;
  L.forEach((l, i) => {
    const c = finished(l) ? (l.off.time < S.race.par ? C.ok : C.loss) : isOld(l) ? '#3a4346' : '#6b7679';
    g.fillStyle = S.lap && S.lap.n === l.n ? C.w : c;
    g.fillRect(x0 + i * bw, Y(l.max), Math.max(1, bw - (bw > 4 ? 1 : 0)), y0 - Y(l.max) + 1);
  });
  drawHist.map = x => L[clamp(Math.floor((x - x0) / bw), 0, L.length - 1)];
  const f = L.filter(finished).length;
  $('histNote').textContent = `纵轴 环号　完赛 ${f}/${L.length}`;
}
$('cHist').onmousemove = e => { const l = drawHist.map && drawHist.map(e.offsetX); tip(e, l ? lapTip(l) : ''); };
$('cHist').onmouseleave = () => tip();
$('cHist').onclick = e => { const l = drawHist.map && drawHist.map(e.offsetX); if (l) openLap(l.n, true); };

function lapTip(l) {
  const o = l.off;
  return `第 ${l.n} 圈　${hm(l.at, 1)}\n到环 ${l.end}${l.max > l.end ? `（最远 ${l.max}）` : ''}　记录末次计时 ${fx(l.timer, 2)} 秒\n` +
    (o ? `${o.res}${o.time ? `　${o.time} 秒，差标准 ${sg(o.time - S.race.par, 3)}` : ''}\n${/超时/.test(o.res) ? `超过时限，没飞完就重开了\n` : ''}出处 ${o.file}` : '这一圈的结果没有记下来') +
    (isOld(l) ? `\n当时的地图和现在差 ${l.fit} R，不算损失，位置不对齐` : '');
}

function drawLaps() {
  const N = Math.max(1, ringKeys(S.race.map).length - 1);
  $('laps').innerHTML = S.race.laps.length ? [...S.race.laps].reverse().map(l => {
    const [s, c] = result(l);
    return `<div class="lap${S.lap && S.lap.n === l.n ? ' cur' : ''}" data-n="${l.n}" style="background-size:${clamp(l.max / N, 0, 1) * 100}% 100%"><span>${l.n}</span><span class="dim">${hm(l.at)}</span><span>${l.end}/${N}</span><span>${l.off && l.off.time ? l.off.time.toFixed(2) : fx(l.timer, 1)}</span><span class="${c}">${s}</span></div>`;
  }).join('') : '<div class="none">没有飞行记录。右边画的是录像里量出来的地图。</div>';
  const c = $('laps').querySelector('.cur');
  if (c) { const a = $('laps'), t = c.offsetTop - a.offsetTop; if (t < a.scrollTop || t > a.scrollTop + a.clientHeight - 18) a.scrollTop = t - a.clientHeight / 2; }
}
$('laps').onclick = e => { const d = e.target.closest('.lap'); if (d) openLap(+d.dataset.n, true); };
$('laps').onmousemove = e => { const d = e.target.closest('.lap'); tip(e, d ? lapTip(S.race.laps.find(l => l.n === +d.dataset.n)) : ''); };
$('laps').onmouseleave = () => tip();

// ---------------- 日志
function drawLog(ev) {
  const el = $('log');
  if (!ev.length) { el.innerHTML = '<div class="none" style="text-indent:0;padding-left:6px">没有文字日志。启动时用 --logs 指定文件夹。</div>'; $('logFile').textContent = ''; return; }
  el.innerHTML = ev.map(([t, s]) => {
    const dbg = t === null, c = dbg ? 'dbg' : /通过/.test(s) ? 'ok' : /^\[/.test(s) ? 'hd' : '';
    return `<div class="${c}"${dbg ? ` title="${esc(s)}"` : ''}><i>${t ? hm(t, 1) : ''}</i>${esc(s)}</div>`;
  }).join('');
  $('logFile').textContent = ev[ev.length - 1][2];
  logEnd();
}
let logStick = true;
$('log').addEventListener('wheel', () => setTimeout(() => { const el = $('log'); logStick = el.scrollTop + el.clientHeight > el.scrollHeight - 24; }, 200));
$('log').addEventListener('pointerup', () => { const el = $('log'); logStick = el.scrollTop + el.clientHeight > el.scrollHeight - 24; });
const logEnd = () => { if (logStick) $('log').scrollTop = 1e7; };

// ---------------- 地图订正
function drawCorr() {
  const [g, w, h] = fit($('cCorr')), q = S.race.corr, x0 = 34, x1 = w - 6, m = h / 2, ks = ringKeys(S.race.map), bent = {};
  (S.race.bent || []).forEach(b => bent[b[1]] = (bent[b[1]] || 0) + b[2]);
  drawCorr.map = null;
  if (!q) {
    txt(g, '没飞过，没有可比的', x0, m, C.d, 'left', '12px ' + UI); if (S.tab === 'corr') $('corrNote').textContent = ''; $('corr').innerHTML = ''; return;
  }
  const top = Math.max(30, ...q.legs.map(l => Math.abs(l[1]))), lim = [30, 45, 90, 180].find(v => v >= top), bw = (x1 - x0) / ks.length, k0 = ks[0];
  for (const v of [-lim, 0, lim]) { const y = m - v / lim * (m - 6); line(g, [[x0, Math.round(y) + .5], [x1, Math.round(y) + .5]], v ? C.rule : C.rule2); txt(g, v + '°', x0 - 3, y, C.d, 'right', '10px ' + NUM); }
  for (const [k, d] of q.legs) { const y = -d / lim * (m - 6); g.fillStyle = Math.abs(d) >= 20 || k in bent ? C.loss : '#7d888b'; g.fillRect(x0 + (k - k0) * bw, m + Math.min(0, y), Math.max(1, bw - 1), Math.max(1, Math.abs(y))); }
  drawCorr.map = x => q.legs.find(l => l[0] === k0 + Math.floor((x - x0) / bw));
  if (S.tab === 'corr') $('corrNote').textContent = `起跑朝向 ${fx(q.psi0[0], 0)}→${fx(q.psi0[1], 0)}°　整体转 ${sg(q.rot, 1)}°`;
  const hits = {};
  S.race.hits.forEach(x => hits[x[0]] = (hits[x[0]] || 0) + 1 + x[4]);
  $('corr').innerHTML = [...q.legs].sort((a, b) => Math.max(Math.abs(b[1]), Math.abs(bent[b[0]] || 0)) - Math.max(Math.abs(a[1]), Math.abs(bent[a[0]] || 0))).map(([k, d, r, z, n]) =>
    `<div class="cr" data-k="${k}"><span>${k}</span><span class="${Math.abs(d) >= 20 ? 'big' : ''}">${sg(d)}</span><span class="big">${k in bent ? sg(bent[k], 0) : ''}</span><span>${sg((r - 1) * 100, 0)}</span><span>${sg(z)}</span><span>${n ?? '—'}</span><span class="hit">${hits[k] ? '×' + hits[k] : ''}</span></div>`).join('');
}
const corrTip = l => `第 ${l[0]} 段（环 ${l[0] - 1}→${l[0]}）\n方向比录像原图偏 ${sg(l[1])}°（已扣整体转角）\n段长 ${sg((l[2] - 1) * 100, 1)}%　高差 ${sg(l[3], 2)} R\n环 ${l[0]} 位置样本 ${l[4] ?? '—'}`;
$('cCorr').onmousemove = e => { const l = drawCorr.map && drawCorr.map(e.offsetX); tip(e, l ? corrTip(l) : ''); };
$('cCorr').onmouseleave = $('corr').onmouseleave = () => { tip(); if (S.hoverRing >= 0) { S.hoverRing = -1; S.dirty = true; } };
$('cCorr').onclick = e => { const l = drawCorr.map && drawCorr.map(e.offsetX); if (l) V.focus(l[0]); };
$('corr').onclick = e => { const d = e.target.closest('.cr'); if (d) V.focus(+d.dataset.k); };
$('corr').onmousemove = e => { const d = e.target.closest('.cr'), k = d ? +d.dataset.k : -1; if (k !== S.hoverRing) { S.hoverRing = k; S.dirty = true; } };

function ringTip(k) {
  const m = S.race.map, R = m.rings[k], L = lossOf(), hi = S.race.hits.filter(h => h[0] === k).length, tn = S.race.tunes[k], q = S.race.corr && S.race.corr.legs.find(l => l[0] === k);
  return `环 ${k}　北 ${fx(R[0])} 东 ${fx(R[1])} 高 ${fx(R[2])}\n示范 ${m.paths[k] ? m.paths[k][0].toFixed(2) + ' 秒' : '—'}` + (L && L[k] != null ? `　本圈 ${sg(L[k], 2)} 秒` : '') +
    (hi ? `\n撞点 ${hi} 处` : '') + (tn ? `\n油门上限 ${tn.scale.toFixed(2)}　偏右 ${fx(tn.ox, 2)}　偏高 ${fx(tn.oy, 2)}` : '') + (q ? `\n方向比原图 ${sg(q[1])}°` : '') + corTip(k);
}

// ---------------- 逐段损失热图
const HM = {top: 0};
function drawHeat() {
  const [g, w, h] = fit($('cHeat')), ks = ringKeys(S.race.map), all = [...S.race.laps].reverse(), x0 = 32, x1 = w - 50, bh = w > 620 ? 40 : 30, y0 = bh + 16, rh = w > 620 ? 13 : 11, rows = Math.max(1, Math.floor((h - y0 - 2) / rh)), cw = (x1 - x0) / Math.max(1, ks.length);
  HM.top = clamp(HM.top, 0, Math.max(0, all.length - rows));
  Object.assign(HM, {x0, cw, y0, rh, ks, all, rows, bh});
  if (!ks.length) return;
  // 上面一排：能算的圈里每段损失的中位数
  const good = all.filter(l => !isOld(l)), med = ks.map(k => { const v = good.map(l => l.loss[k]).filter(x => x != null).sort((a, b) => a - b); return v.length ? v[v.length >> 1] : null; });
  HM.med = med;
  const mx = Math.max(1, ...med.map(v => Math.min(6, v || 0))), base = bh - 3, Y = v => base - clamp(v, -.3 * mx, mx) / mx * (base - 10);
  line(g, [[x0, base + .5], [x1, base + .5]], C.rule2);
  txt(g, '中位', x0 - 4, base - 5, C.d, 'right', '10px ' + UI); txt(g, fx(mx) + 's', x0 - 4, 8, C.d, 'right', '10px ' + NUM);
  med.forEach((v, i) => { if (v == null) return; g.fillStyle = v > .1 ? C.loss : v < -.1 ? C.ok : '#5a6467'; const a = Y(0), b = Y(v); g.fillRect(x0 + i * cw, Math.min(a, b), Math.max(1, cw - 1), Math.max(1, Math.abs(a - b))); });
  const st = cw > 16 ? 1 : cw > 8 ? 2 : 5;
  ks.forEach((k, i) => { if (k % st === 0) txt(g, k, x0 + (i + .5) * cw, bh + 7, S.lap && S.lap.len && S.lap.c.k[S.i] === k ? C.tgt : C.d, 'center', '10px ' + NUM); });
  txt(g, '计时', x1 + 46, bh + 7, C.d, 'right', '10px ' + UI);
  if (!all.length) { txt(g, '没有飞行记录', x0 + 6, y0 + 14, C.d, 'left', '12px ' + UI); return; }
  for (let r = 0; r < rows && r + HM.top < all.length; r++) {
    const l = all[r + HM.top], y = y0 + r * rh, cur = S.lap && S.lap.n === l.n, old = isOld(l);
    txt(g, l.n, x0 - 5, y + rh / 2, cur ? C.w : C.d, 'right', '10px ' + NUM);
    ks.forEach((k, i) => {
      const v = l.loss[k];
      if (old || v == null) { if (k <= l.end) { g.fillStyle = '#1d2224'; g.fillRect(x0 + i * cw, y + rh / 2, Math.max(1, cw - 1), 1); } return; }
      g.fillStyle = css(lossC(v)); g.fillRect(x0 + i * cw, y, Math.max(1, cw - (cw > 4 ? 1 : 0)), rh - 1);
    });
    const t = l.off && l.off.time;
    txt(g, t ? t.toFixed(2) : fx(l.timer, 1), x1 + 46, y + rh / 2, t ? t < S.race.par ? C.ok : C.loss : cur ? C.w : C.d, 'right', '10px ' + NUM);
    if (cur) { g.strokeStyle = C.w; g.lineWidth = 1; g.strokeRect(x0 - .5, y - .5, x1 - x0, rh); }
  }
  if (all.length > rows) { const H2 = rows * rh; g.fillStyle = C.rule2; g.fillRect(w - 2, y0 + H2 * HM.top / all.length, 2, Math.max(8, H2 * rows / all.length)); }
}
function heatAt(e) { const i = Math.floor((e.offsetX - HM.x0) / HM.cw), r = Math.floor((e.offsetY - HM.y0) / HM.rh); return [HM.ks[i], e.offsetY < HM.y0 ? null : HM.all[r + HM.top], i]; }
$('cHeat').onmousemove = e => {
  if (!HM.ks) return;
  const [k, l, i] = heatAt(e);
  if (k === undefined) return tip(e, l ? lapTip(l) : '');
  if (S.hoverRing !== k) { S.hoverRing = k; S.dirty = true; }
  const demo = S.race.map.paths[k] ? S.race.map.paths[k][0] : NaN;
  tip(e, !l ? `第 ${k} 段　示范 ${fx(demo, 2)} 秒\n各圈损失中位数 ${sg(HM.med[i], 2)} 秒` :
    `第 ${l.n} 圈 第 ${k} 段\n` + (isOld(l) ? `当时的地图和现在差 ${l.fit} R，不能逐段比` : l.loss[k] == null ? k > l.end ? '没飞到' : '这一段没飞完' : `实飞 ${l.legs[k].toFixed(2)}　示范 ${fx(demo, 2)}　损失 ${sg(l.loss[k], 2)} 秒`));
};
$('cHeat').onmouseleave = () => { tip(); if (S.hoverRing >= 0) { S.hoverRing = -1; S.dirty = true; } };
$('cHeat').onclick = async e => { const [k, l] = heatAt(e); if (l) await openLap(l.n, true); if (k !== undefined) seekRing(k); };
$('cHeat').addEventListener('wheel', e => { e.preventDefault(); HM.top += Math.sign(e.deltaY) * 3; drawHeat(); }, {passive: false});
function drawKey() {
  const [g, w] = fit($('cKey')), a = 26, b = w - 26;
  for (let x = a; x < b; x++) { g.fillStyle = css(lossC(-1 + 4 * (x - a) / (b - a))); g.fillRect(x, 2, 1, 8); }
  txt(g, '−1', a - 4, 6, C.d, 'right', '10px ' + NUM); txt(g, '+3', b + 4, 6, C.d, 'left', '10px ' + NUM);
}

// ---------------- 曲线：静态部分画进缓存，游标每帧盖上去
const ST = {cache: document.createElement('canvas')};
function buildStrip() {
  const cv = $('cStrip'), r = cv.getBoundingClientRect(), d = devicePixelRatio || 1, k = ST.cache;
  k.width = Math.max(1, Math.round(r.width * d)); k.height = Math.max(1, Math.round(r.height * d));
  const g = k.getContext('2d'), w = r.width, h = r.height, lap = S.lap;
  g.setTransform(d, 0, 0, d, 0, 0);
  Object.assign(ST, {w, h, x0: 82, x1: w - 8, ok: false});
  if (!lap || lap.len < 2) { txt(g, '没有记录', 70, h / 2, C.d, 'left', '12px ' + UI); return; }
  const c = lap.c, n = lap.len, t0 = 0, t1 = Math.max(tEnd(lap), lap.demo ? 0 : 5), X = t => ST.x0 + (t - t0) / (t1 - t0) * (ST.x1 - ST.x0);
  Object.assign(ST, {t0, t1, X, ok: true});
  const keyH = lap.demo ? 0 : 4 * 10 + 4, axis = 13, rule = 13, room = h - axis - rule - keyH, ms = room > 150 && !lap.demo && !lap.live, part = ms ? [.25, .23, .21, .15, .16] : [.3, .27, .25, .18];
  // 换环刻度
  let last = -1, lx = -99, y = rule;
  for (let i = 0; i < n; i++) if (c.k[i] !== last) {
    const x = Math.round(X(c.T[i])) + .5;
    line(g, [[x, rule], [x, h - axis]], '#22282a');
    if (x - lx > 17 && x < ST.x1 - 8) { txt(g, c.k[i], x + 2, 6, C.d, 'left', '10px ' + NUM); lx = x; }
    last = c.k[i];
  }
  txt(g, '目标环', 4, 6, C.d, 'left', '11px ' + UI);
  // 一条轨道：series = [[取值, 颜色, 粗细]]
  const track = (hh, name, unit, series, lo, hi, brk) => {
    const a = y + 3, b = y + hh - 3, Y = v => b - (v - lo) / (hi - lo || 1) * (b - a);
    line(g, [[0, Math.round(y) + .5], [w, Math.round(y) + .5]], C.rule);
    txt(g, name, 4, y + 9, C.t, 'left', '11px ' + UI); if (hh > 24) txt(g, unit, 4, y + 21, C.d, 'left', '10px ' + NUM);
    if (brk) txt(g, '±180', ST.x0 - 4, (a + b) / 2, C.d, 'right', '10px ' + NUM); else txt(g, fx(hi, Math.abs(hi) < 10 && hi % 1 ? 1 : 0), ST.x0 - 4, a + 3, C.d, 'right', '10px ' + NUM), txt(g, fx(lo, Math.abs(lo) < 10 && lo % 1 ? 1 : 0), ST.x0 - 4, b - 2, C.d, 'right', '10px ' + NUM);
    if (lo < 0 && hi > 0 && !brk) line(g, [[ST.x0, Math.round(Y(0)) + .5], [ST.x1, Math.round(Y(0)) + .5]], C.rule2);
    for (const [f, col, wd, L] of series) {
      const l = L || lap, T = l.c.T;
      g.strokeStyle = col; g.lineWidth = wd || 1.2; g.beginPath();
      let pen = false, pv = 0;
      for (let i = 0; i < l.len; i++) { const v = f(l.c, i); if (!fin(v)) { pen = false; continue; } if (T[i] > t1) break; if (brk && pen && Math.abs(v - pv) > 180) pen = false; const px = X(T[i]), py = clamp(Y(v), a - 1, b + 1); pen ? g.lineTo(px, py) : g.moveTo(px, py); pen = true; pv = v; }
      g.stroke();
    }
    y += hh;
  };
  const hiq = f => { const q = []; for (let i = 0; i < n; i++) { const v = f(c, i); if (fin(v)) q.push(v); } q.sort((a, b) => a - b); return q.length ? q[Math.floor((q.length - 1) * .985)] : 0; };
  const ext = (...fs) => { let a = 1e9, b = -1e9; for (const f of fs) for (let i = 0; i < n; i++) { const v = f(c, i); if (fin(v)) { if (v < a) a = v; if (v > b) b = v; } } return a > b ? [0, 1] : [a, b]; };
  const gh = S.ghostLap && S.ghostLap !== lap ? S.ghostLap : null, grey = '#717c7f', v = (q, i) => Math.hypot(q.vx[i], q.vy[i]);
  const D = ext(q => 0, (q, i) => q.D[i]), noD = lap.demo || lap.old || lap.live;
  if (noD) { line(g, [[0, y + .5], [w, y + .5]], C.rule); txt(g, '累计损失', 4, y + 9, C.t, 'left', '11px ' + UI); txt(g, lap.demo ? '示范本身就是基准' : lap.live ? '飞完存盘后才算' : '当时的地图和现在对不上，算不了', ST.x0 + 6, y + room * part[0] / 2, C.d, 'left', '11px ' + UI); y += room * part[0]; }
  else track(room * part[0], '累计损失', '秒', [[(q, i) => q.D[i], C.loss, 1.6]], Math.min(0, Math.floor(D[0])), Math.max(1, Math.ceil(D[1])));
  track(room * part[1], '速度', 'R/s', [...(gh ? [[v, grey, 1, gh]] : []), [v, C.spd, 1.2]], 0, Math.max(12, Math.ceil(hiq(v) / 4) * 4));
  const z = ext((q, i) => q.z[i], (q, i) => q.tz[i]);
  track(room * part[2], '高度', 'R', [...(gh ? [[(q, i) => q.z[i], grey, 1, gh]] : []), [(q, i) => q.tz[i], C.tgt, 1], [(q, i) => q.zl[i], C.ok, 1.2], [(q, i) => q.z[i], C.w, 1.2]], Math.floor(z[0]), Math.ceil(z[1]));
  track(room * part[3], '航向', '度', [[(q, i) => wrap(deg(q.psi[i])), C.w, 1]], -180, 180, true);
  if (ms) {
    const a = y; track(room * part[4], '每轮', '毫秒', [[(q, i) => q.loop[i], '#8d989b', 1]], 0, 100);
    const q = Math.round(a + room * part[4] - 3 - SLOW / 100 * (room * part[4] - 6)) + .5; g.setLineDash([3, 3]); line(g, [[ST.x0, q], [ST.x1, q]], C.loss); g.setLineDash([]);
  }
  if (S.hitL && S.hitL.n === lap.n && S.hitL.hits) for (const [t] of S.hitL.hits) { const x = X(t); g.fillStyle = C.hit; g.fillRect(x - 1, rule - 1, 2, 5); }
  if (keyH) {
    line(g, [[0, Math.round(y) + .5], [w, Math.round(y) + .5]], C.rule);
    ['kf', 'ky', 'ks', 'kc'].forEach((q, j) => {
      const yy = y + 3 + j * 10, a = c[q];
      if (j === 0) txt(g, '操纵', 4, y + 9, C.t, 'left', '11px ' + UI);
      txt(g, ['进/退', '右/左转', '右/左移', '升/降'][j], ST.x0 - 4, yy + 4, C.d, 'right', '9px ' + UI);
      for (let i = 0; i < n;) { let e = i + 1; while (e < n && a[e] === a[i]) e++; if (a[i]) { g.fillStyle = a[i] > 0 ? '#aeb6b8' : '#6a7578'; const xa = X(c.T[i]), hh = Math.max(.6, 4 * Math.min(1, Math.abs(a[i]))); g.fillRect(xa, a[i] > 0 ? yy + 4 - hh : yy + 4, Math.max(.7, X(c.T[Math.min(e, n - 1)]) - xa), hh); } i = e; }
    });
    y += keyH;
  }
  line(g, [[0, h - axis + .5], [w, h - axis + .5]], C.rule2);
  const st = [1, 2, 5, 10, 20, 30, 60].find(q => q / (t1 - t0) * (ST.x1 - ST.x0) > 44) || 120;
  for (let t = 0; t <= t1; t += st) { const x = Math.round(X(t)) + .5; line(g, [[x, h - axis], [x, h - axis + 4]], C.d); if (x < ST.x1 - 22) txt(g, t, x + 3, h - 5, C.d, 'left', '10px ' + NUM); }
  txt(g, '计时 s', 4, h - 5, C.d, 'left', '10px ' + UI);
  if (!lap.demo && X(S.race.par) < ST.x1) { const x = Math.round(X(S.race.par)) + .5; g.setLineDash([4, 3]); line(g, [[x, rule], [x, h - axis]], C.t); g.setLineDash([]); txt(g, '标准', x - 3, rule + 7, C.t, 'right', '11px ' + UI); }
  $('stripNote').textContent = `${S.hitL && S.hitL.n === lap.n && S.hitL.hits ? `红短线 疑似碰撞 ${S.hitL.hits.length}　` : ''}${gh ? '灰线 ' + (gh.demo ? '示范' : '第 ' + gh.n + ' 圈') + '　' : ''}黄线 目标环高度　绿线 升降在跟的高度　操纵条越厚推得越多`;
}
function drawStrip() {
  const cv = $('cStrip'), [g, w, h] = fit(cv);
  g.drawImage(ST.cache, 0, 0, w, h);
  if (!ST.ok) return;
  if (S.pin >= 0 && S.lap.len) { const k = S.lap.c.k, T = S.lap.c.T; let a = -1, b = -1; for (let i = 0; i < S.lap.len; i++) if (k[i] === S.pin) { if (a < 0) a = i; b = i; } if (a >= 0) { g.fillStyle = 'rgba(241,244,244,.09)'; g.fillRect(ST.X(T[a]), 13, Math.max(2, ST.X(T[b]) - ST.X(T[a])), h - 26); } }
  const x = ST.X(clamp(S.t, ST.t0, ST.t1));
  line(g, [[x, 13], [x, h - 13]], C.w, 1);
  g.fillStyle = C.w; g.beginPath(); g.moveTo(x - 4, h - 1); g.lineTo(x + 4, h - 1); g.lineTo(x, h - 9); g.fill();
}
const stripT = e => ST.t0 + clamp((e.offsetX - ST.x0) / (ST.x1 - ST.x0), 0, 1) * (ST.t1 - ST.t0);
let scrub = false;
$('cStrip').addEventListener('pointerdown', e => { if (!ST.ok) return; scrub = true; e.target.setPointerCapture(e.pointerId); seek(stripT(e)); });
$('cStrip').addEventListener('pointermove', e => {
  if (!ST.ok || !S.lap) return;
  if (scrub) { tip(); return seek(stripT(e)); }
  const t = stripT(e), i = at(S.lap, t), c = S.lap.c;
  tip(e, e.offsetX < ST.x0 ? '' : `${t.toFixed(2)} 秒　目标环 ${c.k[i]}\n速度 ${fx(Math.hypot(c.vx[i], c.vy[i]))} R/s　高 ${fx(c.z[i])} R\n航向 ${fx((deg(c.psi[i]) % 360 + 360) % 360, 0)}°` + (fin(c.D[i]) && !S.lap.demo ? `　累计损失 ${sg(c.D[i], 2)} 秒` : ''));
});
$('cStrip').addEventListener('pointerup', () => scrub = false);
$('cStrip').addEventListener('pointerleave', () => tip());

// ---------------- 机头视角
function drawHud() {
  const [g, w, h] = fit($('cHud')), lap = S.lap, hz = h * HORIZON;
  g.fillStyle = '#15191b'; g.fillRect(0, 0, w, hz); g.fillStyle = '#0e1011'; g.fillRect(0, hz, w, h - hz);
  if (!lap || !lap.len) { txt(g, '没有记录', 10, h / 2, C.d, 'left', '12px ' + UI); return; }
  const c = lap.c, P = pose(lap, S.t), i = P.i, map = S.race.map, cs = Math.cos(P.psi), sn = Math.sin(P.psi), F = FOCAL * h;
  const body = p => { const a = p[0] - P.x, b = p[1] - P.y; return [cs * a + sn * b, -sn * a + cs * b, p[2] - P.z]; };
  const scr = b => [w / 2 + F * b[1] / b[0], hz - F * b[2] / b[0]];
  g.save(); g.beginPath(); g.rect(0, 18, w, h - 18 - 17); g.clip();
  // 地平线和按方位每 10° 一根的短竖线
  line(g, [[0, Math.round(hz) + .5], [w, Math.round(hz) + .5]], '#4a5457');
  const H0 = deg(P.psi);
  for (let a = Math.ceil((H0 - 60) / 10) * 10; a <= H0 + 60; a += 10) { const x = w / 2 + F * Math.tan((a - H0) * Math.PI / 180); if (x > 0 && x < w) line(g, [[x, hz - 2], [x, hz + 3]], '#4a5457'); }
  if (map && !lap.old) {
    // 前方示范线
    g.setLineDash([4, 3]);
    for (let k = P.k; k < P.k + 3; k++) {
      let run = [];
      for (const p of legPoints(map, k)) { const b = body(p); if (b[0] > .7) run.push(scr(b)); else { if (run.length > 1) line(g, run, '#7b8689'); run = []; } }
      if (run.length > 1) line(g, run, k === P.k ? '#a4adaf' : '#596467');
    }
    g.setLineDash([]);
    for (let k = P.k + 4; k >= P.k; k--) {
      const R = map.rings[k];
      if (!R) continue;
      const b = body(R);
      if (b[0] < .5) continue;
      const [x, y] = scr(b), r = F / Math.hypot(...b);
      if (x < -r || x > w + r || r > w) continue;
      g.strokeStyle = k === P.k ? C.tgt : '#6d787b'; g.lineWidth = k === P.k ? 1.8 : 1; g.beginPath(); g.arc(x, y, Math.max(2, r), 0, 7); g.stroke();
      if (k <= P.k + 2 || r > 6) txt(g, k, x + Math.max(3, r * .72) + 2, y - Math.max(3, r * .72) - 3, k === P.k ? C.tgt : '#869093', 'left', '10px ' + NUM);
    }
  }
  if (fin(c.sx[i])) { const x = c.sx[i] * w, y = c.sy[i] * h, r = c.sr[i] * h; g.strokeStyle = C.w; g.lineWidth = 1.4; g.beginPath(); g.arc(x, y, r, 0, 7); g.stroke(); line(g, [[x - 4, y], [x + 4, y]], C.w); line(g, [[x, y - 4], [x, y + 4]], C.w); }
  g.restore();
  const rx = w / 2, ry = RETICLE * h;
  line(g, [[rx - 10, ry], [rx - 4, ry]], C.t); line(g, [[rx + 4, ry], [rx + 10, ry]], C.t); line(g, [[rx, ry + 4], [rx, ry + 8]], C.t);
  // 方位带
  g.fillStyle = C.p; g.fillRect(0, 0, w, 18); line(g, [[0, 18.5], [w, 18.5]], C.rule2);
  const pp = w / 120;
  for (let a = Math.ceil((H0 - 60) / 5) * 5; a <= H0 + 60; a += 5) {
    const x = w / 2 + (a - H0) * pp, q = ((a % 360) + 360) % 360;
    line(g, [[x, q % 15 ? 15 : 13], [x, 18]], C.d);
    if (q % 30 === 0 && Math.abs(x - w / 2) > 27 && x > 10 && x < w - 10) txt(g, {0: '北', 90: '东', 180: '南', 270: '西'}[q] || q, x, 7, C.t, 'center', '10px ' + NUM);
  }
  const mark = (d, col, full) => { if (!fin(d)) return; const x = clamp(w / 2 + d * pp, 4, w - 4); g.beginPath(); g.moveTo(x, 18); g.lineTo(x - 4, 25); g.lineTo(x + 4, 25); g.closePath(); if (full) { g.fillStyle = col; g.fill(); } else { g.strokeStyle = col; g.lineWidth = 1; g.stroke(); } };
  if (map && map.rings[P.k] && !lap.old) { const b = body(map.rings[P.k]); mark(wrap(deg(Math.atan2(b[1], b[0]))), C.tgt, true); }
  mark(c.comp[i], C.w, false);
  g.fillStyle = C.w; g.fillRect(w / 2 - 15, 0, 30, 13); txt(g, String(Math.round((H0 % 360 + 360) % 360) % 360).padStart(3, '0'), w / 2, 7, '#000', 'center');
  // 左速度带，右高度带
  const tape = (x, wd, v, per, st, col, side, bug) => {
    const a = 28, b = h - 33, m = (a + b) / 2;
    g.fillStyle = 'rgba(12,14,15,.78)'; g.fillRect(x, a, wd, b - a); line(g, [[side ? x + .5 : x + wd - .5, a], [side ? x + .5 : x + wd - .5, b]], C.rule2);
    g.save(); g.beginPath(); g.rect(x - 8, a, wd + 16, b - a); g.clip();
    if (fin(v)) for (let q = Math.floor((v - (b - m) / per) / st) * st; q <= v + (m - a) / per; q += st) { const y = m - (q - v) * per; if (side && 0) continue; line(g, side ? [[x, y], [x + 4, y]] : [[x + wd - 4, y], [x + wd, y]], C.d); if (Math.abs(y - m) > 9) txt(g, q, side ? x + 7 : x + wd - 7, y, C.d, side ? 'left' : 'right', '10px ' + NUM); }
    if (fin(bug)) { const y = clamp(m - (bug - v) * per, a + 2, b - 2); g.fillStyle = C.tgt; g.beginPath(); g.moveTo(x, y); g.lineTo(x - 7, y - 4); g.lineTo(x - 7, y + 4); g.fill(); }
    g.restore();
    g.fillStyle = '#000'; g.fillRect(x, m - 7, wd, 14); g.strokeStyle = col; g.lineWidth = 1; g.strokeRect(x + .5, m - 6.5, wd - 1, 13); txt(g, fx(v), side ? x + 6 : x + wd - 5, m + .5, col, side ? 'left' : 'right');
  };
  tape(0, 36, P.v, 7, 2, C.spd, 0); tape(w - 38, 38, P.z, 9, 2, C.w, 1, c.tz[i]);
  txt(g, 'R/s', 5, h - 25, C.d, 'left', '10px ' + NUM); txt(g, '高 R', w - 5, h - 25, C.d, 'right', '10px ' + UI);
  // 按键灯
  const K = [['前', c.kf[i]], ['后', -c.kf[i]], ['左移', -c.ks[i]], ['右移', c.ks[i]], ['左转', -c.ky[i]], ['右转', c.ky[i]], ['升', c.kc[i]], ['降', -c.kc[i]]], kw = w / 8;
  K.forEach(([s, v], j) => { const on = v > .02, full = v > .98; g.fillStyle = C.p; g.fillRect(j * kw, h - 17, kw, 17); if (on) { const q = 17 * Math.min(1, v); g.fillStyle = full ? C.t : '#56707a'; g.fillRect(j * kw, h - q, kw, q); } if (on && !full) s = s + ' ' + Math.round(v * 100); line(g, [[Math.round(j * kw) + .5, h - 17], [Math.round(j * kw) + .5, h]], C.rule2); txt(g, s, (j + .5) * kw, h - 8, full ? '#000' : on ? C.w : lap.demo ? '#434c4f' : C.d, 'center', '11px ' + UI); });
  line(g, [[0, h - 17.5], [w, h - 17.5]], C.rule2);
  const note = lap.demo ? '示范：没有按键和识别数据' : lap.old ? '旧圈：不画地图里的环' : fin(c.sx[i]) ? (c.acc[i] ? '识别到环 已采用' : '识别到环 未采用') : '没看到环';
  txt(g, note, 42, h - 25, C.d, 'left', '11px ' + UI);
}

// ---------------- 读数
const RD = [['目标环', 'k'], ['计时', 'timer'], ['离标准', 'left'], ['本段已飞', 'leg'], ['本段示范', 'demo'], ['累计损失', 'D'], ['水平速', 'v'], ['升降速', 'vz'], ['航向', 'psi'],
            ['高度', 'z'], ['高差', 'dz'], ['离航线高', 'dl'], ['操纵', 'mode'], ['方位差', 'brg'], ['地图距', 'dist'], ['看环距', 'see'], ['预计到', 'tgo'], ['画面动', 'mot'], ['画面滞后', 'age'], ['每轮处理', 'loop']];
$('read').innerHTML = RD.map(([n, k]) => `<div><label>${n}</label><b id="r_${k}">—</b></div>`).join('');
const RT = {left: '标准时间减去当前计时，秒', leg: '在这一段里已经花的时间，秒', demo: '录像里人飞这一段的时间，秒', D: '到现在为止比示范多花的时间，秒', brg: '目标环相对机头的方位，度，右为正。来自估计位置和地图', dist: '估计位置到目标环，R', see: '由看到的环大小换算的距离 0.768/r，R', tgo: '规划器给出的到环时间，秒', mot: '画面运动量，记录原值', age: '处理这一轮时，画面已经是多久以前的，毫秒', loop: '和上一轮隔了多久，毫秒。超过 40 算慢', dz: '目标环高度减去当前高度，R', dl: '当前高度减去升降正在跟的航线高度，R。正数是飞高了', mode: '连续：四个轴能推任意力度；全推：每个轴只有推满和松开', timer: '游戏里的计时，秒'};
for (const k in RT) $('r_' + k).parentElement.title = RT[k];
const rset = (k, s, cls = '') => { const e = $('r_' + k); if (e.s !== s) e.textContent = e.s = s; const q = s === '—' ? 'na' : cls; if (e.className !== q) e.className = q; };
function drawRead() {
  const lap = S.lap, map = S.race && S.race.map;
  if (!lap || !lap.len) { RD.forEach(([, k]) => rset(k, '—')); return; }
  const P = pose(lap, S.t), i = P.i, c = lap.c, k = P.k, dm = map && map.paths[k] ? map.paths[k][0] : NaN, N = ringKeys(map).length - 1;
  let a = i;
  while (a > 0 && c.k[a - 1] === k) a--;
  const leg = S.t - (a ? c.T[a] : 0), ex = c.tx[i] - P.x, ey = c.ty[i] - P.y;
  rset('k', `${k}/${N}`); rset('timer', fx(c.timer[i], 2)); rset('left', fx(S.race.par - S.t, 1), S.race.par < S.t ? 'loss' : '');
  rset('leg', fx(leg, 2), leg > dm + .3 ? 'loss' : ''); rset('demo', fx(dm, 2)); rset('D', lap.demo ? '—' : sg(c.D[i], 2), c.D[i] > .5 ? 'loss' : c.D[i] < 0 ? 'ok' : '');
  rset('v', fx(P.v)); rset('vz', sg(c.vz[i])); rset('psi', fx((deg(P.psi) % 360 + 360) % 360, 0) + '°');
  if (lap.analog === undefined && !lap.demo) { lap.analog = false; for (const q of ['kf', 'ks', 'ky', 'kc']) for (let j = 0; j < lap.len; j++) { const a = Math.abs(c[q][j]); if (a > .02 && a < .98) { lap.analog = true; break; } } }
  const dl = P.z - c.zl[i]; rset('dl', sg(dl), Math.abs(dl) > .5 ? 'loss' : ''); rset('mode', lap.demo ? '—' : lap.analog ? '连续' : '全推');
  rset('z', fx(P.z)); rset('dz', sg(c.tz[i] - P.z)); rset('brg', sg(wrap(deg(Math.atan2(ey, ex)) - deg(P.psi)), 0) + (fin(ex) ? '°' : ''));
  rset('dist', fx(Math.hypot(ex, ey, c.tz[i] - P.z))); rset('see', fin(c.sr[i]) ? fx(FOCAL / c.sr[i]) : '—'); rset('tgo', fx(c.tgo[i], 2));
  rset('mot', fx(c.motion[i])); for (const q of ['age', 'loop']) rset(q, fin(c[q][i]) ? fx(c[q][i], 0) + 'ms' : '—', c[q][i] > SLOW ? 'loss' : '');
  $('tNow').textContent = `${S.t.toFixed(2)} / ${tEnd(lap).toFixed(2)} s`;
}
