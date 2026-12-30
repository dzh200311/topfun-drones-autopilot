'use strict';
// 总览：14×3 的格子、按最近速度推算、处理快慢、时间轴。数字都来自飞行记录、progress.json 和真机文字日志，没有的就不写。
S.page = 'race';
let OV = null, ovAt = 0, ovBusy = false, ovH = 6;
const TL = {hit: null};
const dur = h => !fin(h) ? '—' : h < 1 ? Math.round(h * 60) + ' 分' : h < 48 ? (h < 9.95 ? h.toFixed(1) : Math.round(h)) + ' 小时' : (h / 24).toFixed(1) + ' 天';
const ago = s => !fin(s) ? '—' : s < 90 ? Math.round(s) + ' 秒' : s < 5400 ? Math.round(s / 60) + ' 分' : s < 172800 ? (s / 3600).toFixed(1) + ' 小时' : Math.round(s / 86400) + ' 天';
const median = v => { const q = v.filter(fin).sort((a, b) => a - b); return q.length ? q.length % 2 ? q[q.length >> 1] : (q[q.length / 2 - 1] + q[q.length / 2]) / 2 : NaN; };

function setPage(p) {
  if (S.page === p) return;
  S.page = p; document.body.classList.toggle('over', p === 'over');
  [...$('page').children].forEach(b => b.classList.toggle('on', b.dataset.p === p));
  tip(); hash();
  if (p === 'over') { $('ovNote').textContent = OV ? '' : '正在读'; if (OV) drawOver(); loadOver(); }
  else { slow = stripDirty = S.dirty = true; }
}
async function loadOver() {
  if (ovBusy || S.page !== 'over' || document.hidden) return;
  ovBusy = true;
  try { OV = await (await get('/api/overview')).json(); ovAt = Date.now(); drawOver(); } catch (e) { $('ovNote').textContent = '总览读不出来：' + e.message; }
  ovBusy = false;
}
// 一秒看一次要不要重取：刚启动还在读旧记录时勤一点，平时 20 秒
setInterval(() => { if (S.page === 'over' && Date.now() - ovAt > (OV && OV.ready < OV.tot ? 2500 : 20000)) loadOver(); }, 1000);

const stateOf = r => {                                 // [短字, 颜色类]
  const p = r.prog;
  if (p) return p.par === false ? ['只飞完', 'fin'] : ['达标', 'ok'];
  if (r.flownBest) return ['没过', 'try'];
  return r.laps ? ['没飞完过', 'try'] : ['没飞过', 'non'];
};
const flying = r => !!(S.live && S.live.site === r.id);

function spark(v, N) {                                 // 每圈最远到第几环；飞完的圈上色。最多画最近 60 圈
  if (!v || !v.length) return '';
  const q = v.slice(-60), w = 100 / Math.max(q.length, 24), g = {a: '', b: '', c: ''};
  q.forEach(([m, t], i) => { const h = Math.max(1, clamp(m / N, 0, 1) * 30); g[t == null ? 'a' : t < spark.par ? 'c' : 'b'] += `M${(i * w).toFixed(2)} ${(30 - h).toFixed(1)}h${(w * .78).toFixed(2)}V30h${(-w * .78).toFixed(2)}z`; });
  return `<svg viewBox="0 0 100 30" preserveAspectRatio="none"><path d="${g.a}" fill="#5a6568"/><path d="${g.b}" fill="${C.loss}"/><path d="${g.c}" fill="${C.ok}"/></svg>`;
}

function drawOver() {
  if (!OV) return;
  drawBoard(); drawPace(); drawHealth(); drawLine();
}
function drawBoard() {
  const by = {};
  OV.races.forEach(r => (by[r.site] = by[r.site] || []).push(r));
  $('board').innerHTML = Object.values(by).map(q => `<tr><th>${esc(q[0].cn)}<i>${q.filter(r => r.done).length}/3</i></th>` + q.map(r => {
    const [s, c] = stateOf(r), best = r.prog ? r.prog.best : r.flownBest, fly = flying(r), N = Math.max(1, r.rings - 1), v = OV.cells[r.id], far = v && v.length ? Math.max(...v.map(x => x[0])) : null;
    spark.par = r.par;
    return `<td class="${c}${fly ? ' fly' : ''}" data-id="${r.id}"><div class="l1"><b>${r.idx}</b><span>${esc(r.name)}</span><em>${fly ? '正在飞' : s}</em></div>` +
      `<div class="l2">${best ? `<b>${best.toFixed(2)}</b><i>${sg(best - r.par, 2)}</i>` : `<b class="na">标准 ${r.par}</b>` + (far != null ? `<i class="q" title="最远到第几环">最远 ${Math.min(far, N)}/${N}</i>` : '')}<u>${r.laps ? `${r.laps} 圈 ${Math.round(r.busy / 60)} 分` : ''}</u></div>${v && v.length ? `<div class="sp">${spark(v, N)}</div>` : ''}</td>`;
  }).join('') + '</tr>').join('');
  const R = OV.races, ok = R.filter(r => r.prog && r.prog.par !== false).length, fi = R.filter(r => r.prog && r.prog.par === false).length, tr = R.filter(r => !r.prog && r.laps).length;
  $('ovSum').innerHTML = `<b class="ok">达标 ${ok}</b><b class="fin">只飞完 ${fi}</b><b>飞过没过 ${tr}</b><b class="na">没飞过 ${42 - ok - fi - tr}</b>`;
  $('ovNote').textContent = OV.ready < OV.tot ? `正在读飞行记录 ${OV.ready}/${OV.tot}` : `共 ${R.reduce((s, r) => s + r.laps, 0)} 圈，在飞 ${(R.reduce((s, r) => s + r.busy, 0) / 3600).toFixed(1)} 小时`;
}
$('board').onclick = async e => { const d = e.target.closest('td[data-id]'); if (d) { setPage('race'); await openRace(d.dataset.id, true); } };
$('board').onmousemove = e => { const d = e.target.closest('td[data-id]'); tip(e, d && OV ? raceTip(OV.races.find(r => r.id === d.dataset.id)) : ''); };
$('board').onmouseleave = () => tip();

function drawPace() {
  const wait = OV.ready < OV.tot, done = 42 - OV.left;
  $('pace').innerHTML = '<tr><th>窗口</th><th title="窗口里过了几场">过了</th><th title="窗口里飞了几圈">圈数</th><th title="真正在飞的时间占窗口的比例">在飞</th><th title="剩下的场数 ÷ 窗口里每小时过的场数">还要</th></tr>' + OV.pace.map(p => {
    const e = p.eta;
    return `<tr><td>${p.h ? `最近 ${p.h} 小时` : `全程 ${dur(p.span)}`}</td><td>${p.n} 场</td><td>${wait ? '…' : p.laps}</td><td>${wait ? '…' : p.span ? Math.round(100 * p.fly / p.span) + '%' : '0%'}</td>` +
      (e ? `<td><b>${dur(e[1])}</b><i>${dur(e[0])}～${dur(e[2])}</i></td>` : `<td class="na">${wait ? '还在读' : OV.left ? '样本不够' : '跑完了'}</td>`) + '</tr>';
  }).join('');
  const ps = OV.races.filter(r => r.done && r.laps), m = ps.length >= 3 ? `已过的 ${ps.length} 场，每场中位 ${Math.round(median(ps.map(r => r.laps)))} 圈、在飞 ${Math.round(median(ps.map(r => r.busy / 60)))} 分。` : '';
  $('paceNote').textContent = `过了 ${done} 场，剩 ${OV.left} 场（第 3 场飞完就算过）。还要 = 剩下场数 ÷ 窗口里每小时过的场数；窗口按真实时间算，换地点、停机、改程序都在内。小字是 80% 区间，只算次数少带来的误差，没算后面的场更难或更容易。窗口里过不到 3 场的不推。${m}`;
}

function drawHealth() {
  const L = OV.line.filter(q => fin(q[8])), rows = [], put = (n, v) => rows.push(`<tr><td>${n}</td>` + v.map(([x, bad]) => `<td${bad ? ` class="${bad}"` : ''}>${fin(x) ? Math.round(x) : '—'}</td>`).join('') + '</tr>');
  const add = (n, q) => put(n, [[median(q.map(x => x[8])), median(q.map(x => x[8])) > OV.slow ? 'hit' : ''], [median(q.map(x => x[9])), median(q.map(x => x[9])) > OV.slow ? 'fin' : ''], [median(q.map(x => x[10])), median(q.map(x => x[10])) > OV.slow ? 'hit' : '']]);
  if (L.length) { const l = L[L.length - 1], r = OV.races[l[0]]; add(`最近一圈　${r.cn} ${r.idx} 圈 ${l[1]}`, [l]); }
  if (L.length >= 10) add('最近 10 圈中位', L.slice(-10));
  if (L.length >= 60) add('再往前 50 圈中位', L.slice(-60, -10));
  $('health').innerHTML = rows.length ? '<tr><th>毫秒</th><th title="两轮处理之间隔多久（记录第 1 列的差分），一圈的中位数">每轮中位</th><th title="一圈里最慢的 5% 从多少起">每轮 95%</th><th title="画面到手时已经过了多久，一圈的中位数">画面滞后</th></tr>' + rows.join('') : '<tr><td class="na">还没有可以统计的圈</td></tr>';
  const slowN = L.slice(-60).filter(q => q[8] > OV.slow).length;
  $('healthNote').textContent = L.length ? `中位超过 ${OV.slow} 毫秒算慢（红）；最近 ${Math.min(60, L.length)} 圈里有 ${slowN} 圈。真机不把每轮耗时写进 live.json，所以只能等一圈存盘后才知道。` : '';
}

// ---------------- 时间轴
function drawLine() {
  const [g, w, h] = fit($('cLine')), x0 = 62, x1 = w - 8, now = OV.now, t0 = now - ovH * 3600, X = t => x0 + (t - t0) / (now - t0) * (x1 - x0), L = OV.line.filter(q => q[3] > t0);
  const a0 = 17, axis = 15, msH = clamp((h - 40) * .36, 40, 90), a1 = h - axis - msH - 10, m0 = a1 + 8, m1 = h - axis - 2, MS = 90, Y = v => m1 - clamp(v / MS, 0, 1) * (m1 - m0);
  TL.hit = null;
  txt(g, '场次', 6, 8, C.d, 'left', '11px ' + UI); txt(g, '最远到环', 6, a0 + 8, C.d, 'left', '11px ' + UI); txt(g, '每轮毫秒', 6, m0 + 6, C.d, 'left', '11px ' + UI);
  line(g, [[0, a0 - .5], [w, a0 - .5]], C.rule); line(g, [[x0, a1 + .5], [x1, a1 + .5]], C.rule2); line(g, [[x0, m1 + .5], [x1, m1 + .5]], C.rule2);
  // 钟点
  const st = [600, 900, 1800, 3600, 7200, 10800].find(q => q / 3600 / ovH * (x1 - x0) > 46) || 14400, off = new Date(now * 1000).getTimezoneOffset() * 60;
  for (let t = Math.ceil((t0 - off) / st) * st + off; t < now; t += st) { const x = Math.round(X(t)) + .5; line(g, [[x, a0], [x, m1]], '#1c2123'); if (x < w - 18) txt(g, hm(t), x, h - 7, C.d, 'center', '10px ' + NUM); }
  const y40 = Math.round(Y(OV.slow)) + .5;
  g.setLineDash([4, 3]); line(g, [[x0, y40], [x1, y40]], C.d); g.setLineDash([]); txt(g, OV.slow, x0 - 4, y40, C.d, 'right', '10px ' + NUM);
  txt(g, '0', x0 - 4, m1 - 3, C.d, 'right', '10px ' + NUM);
  // 程序重启
  for (const [t] of OV.runs) if (t > t0) { const x = Math.round(X(t)) + .5; line(g, [[x, a1 + 1], [x, a1 + 6]], C.t); }
  // 场次分段
  let i = 0;
  while (i < L.length) {
    let e = i;
    while (e + 1 < L.length && L[e + 1][0] === L[i][0]) e++;
    const r = OV.races[L[i][0]], xa = Math.max(x0, X(L[i][2])), xb = X(L[e][3]), s = `${r.cn} ${r.idx}`, won = OV.passed.some(q => q[1] === r.id && q[0] > L[i][2] - 60 && q[0] < L[e][3] + 120), room = (e + 1 < L.length ? X(L[e + 1][2]) : x1) - xa;
    g.fillStyle = won ? (r.prog && r.prog.par === false ? C.loss : C.ok) : C.rule2; g.fillRect(xa, a0 - 3, Math.max(2, xb - xa), 2);
    g.font = '11px ' + UI;
    const tw = g.measureText(s).width; if (tw + 4 < room) txt(g, s, xa, 7, won ? C.w : C.t, 'left', '11px ' + UI); else if (room > 12) txt(g, r.idx, xa, 7, won ? C.w : C.t, 'left', '10px ' + NUM);
    i = e + 1;
  }
  for (const q of L) {
    const xa = Math.max(x0, X(q[2])), ww = Math.max(1, X(q[3]) - xa - (X(q[3]) - xa > 4 ? 1 : 0)), H = (a1 - a0 - 6) * clamp(q[4] / q[5], .02, 1), par = OV.races[q[0]].par;
    g.fillStyle = q[6] ? q[6] < par ? C.ok : C.loss : '#5a6568'; g.fillRect(xa, a1 - H, ww, H);
    if (/坠毁|卡住/.test(q[7] || '')) { g.fillStyle = C.hit; g.fillRect(xa, a1 - H - 2, ww, 2); }
    if (fin(q[8])) {
      g.fillStyle = '#4a5457'; g.fillRect(xa, Y(q[9]), ww, Math.max(1, Y(q[8]) - Y(q[9])));
      g.fillStyle = q[8] > OV.slow ? C.hit : C.spd; g.fillRect(xa, Y(q[8]) - 1, ww, 2);
    }
  }
  if (!L.length) txt(g, `最近 ${ovH} 小时没有飞行记录`, x0 + 8, (a0 + a1) / 2, C.d, 'left', '12px ' + UI);
  TL.hit = x => { const t = t0 + (x - x0) / (x1 - x0) * (now - t0); return L.find(q => q[2] <= t && t <= q[3] + 1); };
  TL.run = x => OV.runs.find(q => Math.abs(X(q[0]) - x) < 3);
}
$('cLine').onmousemove = e => {
  const q = TL.hit && TL.hit(e.offsetX), u = TL.run && TL.run(e.offsetX);
  if (!q) return tip(e, u ? `${hm(u[0], 1)} 程序启动　${u[1]}` : '');
  const r = OV.races[q[0]];
  tip(e, `${r.cn} ${r.idx}　第 ${q[1]} 圈　${hm(q[2])}～${hm(q[3])}\n最远 ${q[4]}/${q[5]} 环　${q[7] || '无文字记录'}${q[6] ? `　${q[6]} 秒（${sg(q[6] - r.par, 2)}）` : ''}` + (fin(q[8]) ? `\n每轮 中位 ${q[8]}　95% ${q[9]} 毫秒　画面滞后 ${q[10]} 毫秒` : ''));
};
$('cLine').onmouseleave = () => tip();
$('cLine').onclick = async e => { const q = TL.hit && TL.hit(e.offsetX); if (!q) return; setPage('race'); setFollow(false); await openRace(OV.races[q[0]].id, true); await openLap(q[1], true); };
$('ovH').onclick = e => { const b = e.target.closest('button'); if (!b) return; ovH = +b.dataset.h; [...$('ovH').children].forEach(q => q.classList.toggle('on', q === b)); if (OV) drawLine(); };
$('page').onclick = e => { const b = e.target.closest('button'); if (b) setPage(b.dataset.p); };
