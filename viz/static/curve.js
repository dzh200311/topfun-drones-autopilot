'use strict';
// 右下角：学习曲线、逐段对比。热图在 panels.js。
S.low = 'curve'; S.pin = -1; S.hitL = null;
const CU = {}, CP = {};
function setLow(t) {
  S.low = t;
  [...$('lowTabs').children].forEach(b => b.classList.toggle('on', b.dataset.t === t));
  $('cHeat').hidden = $('cKey').hidden = t !== 'heat'; $('cCurve').hidden = t !== 'curve'; $('cmp').hidden = $('refSeg').hidden = t !== 'cmp';
  $('why').hidden = t !== 'why'; $('sim').hidden = t !== 'sim';
  $('lowNote').textContent = $('lowNote').title = ''; slow = S.dirty = true;
}
$('lowTabs').onclick = e => { const b = e.target.closest('button'); if (b) setLow(b.dataset.t); };
function drawLow() { if (S.low === 'heat') { $('lowNote').textContent = '实飞 − 示范，秒'; drawKey(); drawHeat(); } else if (S.low === 'curve') drawCurve(); else if (S.low === 'why') drawWhy(); else if (S.low === 'sim') drawSim(); else drawCmp(); }

// ---------------- 学习曲线：上半圈时（只有飞完的圈），下半到了第几环
const reach = (l, N) => finished(l) ? N : Math.min(l.max, N);
function drawCurve() {
  const [g, w, h] = fit($('cCurve')), L = S.race.laps, N = Math.max(1, ringKeys(S.race.map).length - 1), par = S.race.par, x0 = 40, x1 = w - 10;
  CU.at = null; $('lowNote').textContent = '';
  if (!L.length) { txt(g, '没有飞行记录', x0, 20, C.d, 'left', '12px ' + UI); return; }
  const bw = (x1 - x0) / Math.max(L.length, 8), X = i => x0 + (i + .5) * bw, done = L.map((l, i) => [i, l]).filter(q => finished(q[1])), top = 15, bot = h - 14, mid = Math.round(done.length ? top + (bot - top) * .5 : top + 18), B = S.race.breaks || [], ix = n => L.findIndex(l => l.n === n);
  // 断点：先画线，压在数据下面
  let lx = -99;
  for (const [n, kind] of B) { const x = Math.round(x0 + ix(n) * bw) + .5; if (kind === 'prog') line(g, [[x, top], [x, bot]], '#2f383b'); }
  for (const [n, kind] of B) if (kind === 'map') {
    const x = Math.round(x0 + ix(n) * bw) + .5;
    g.setLineDash([3, 2]); line(g, [[x, top - 2], [x, bot]], C.t); g.setLineDash([]);
    const r = x > x1 - 44, u = r ? x - 45 : x + 3; if (u > lx) { txt(g, '地图大改', u, 7, C.t, 'left', '10px ' + UI); lx = u + 46; }
  }
  // 圈时
  if (done.length) {
    const v = done.map(q => q[1].off.time), lo = Math.min(par, ...v), hi = Math.max(par, [...v].sort((a, b) => a - b)[Math.floor((v.length - 1) * .9)]), pad = Math.max(2, (hi - lo) * .12), a = lo - pad, b = hi + pad, Y = t => clamp(mid - 8 - (t - a) / (b - a) * (mid - 8 - top), top, mid - 8);
    const st = [2, 5, 10, 20, 50, 100].find(q => (b - a) / q <= (mid - top) / 16) || 200;
    for (let t = Math.ceil(a / st) * st; t < b; t += st) { line(g, [[x0, Math.round(Y(t)) + .5], [x1, Math.round(Y(t)) + .5]], '#1e2426'); if (Math.abs(Y(t) - Y(par)) > 9) txt(g, t, x0 - 4, Y(t), C.d, 'right', '10px ' + NUM); }
    g.setLineDash([5, 3]); line(g, [[x0, Math.round(Y(par)) + .5], [x1, Math.round(Y(par)) + .5]], C.t); g.setLineDash([]); txt(g, par, x0 - 4, Y(par), C.w, 'right', '10px ' + NUM);
    let best = 1e9; const run = [];
    for (const [i, l] of done) { const t = l.off.time; if (t < best) { if (run.length) run.push([X(i), Y(best)]); best = t; run.push([X(i), Y(t)]); } }
    run.push([x1, Y(best)]); line(g, run, '#6b7679');
    for (const [i, l] of done) { const t = l.off.time, y = Y(t), r = clamp(bw * .4, 1.5, 3.5); g.fillStyle = S.lap && S.lap.n === l.n ? C.w : t < par ? C.ok : C.loss; if (t > b) { g.beginPath(); g.moveTo(X(i), top - 1); g.lineTo(X(i) - 4, top + 6); g.lineTo(X(i) + 4, top + 6); g.fill(); } else g.fillRect(X(i) - r, y - r, 2 * r, 2 * r); }
    txt(g, '圈时 s', 4, 7, C.d, 'left', '10px ' + UI);
  } else g.fillStyle = C.p, g.fillRect(x0 - 2, top - 2, 236, 13), txt(g, `还没飞完过一圈，没有圈时　标准 ${par} 秒`, x0, top + 4, C.d, 'left', '11px ' + UI);
  // 到环
  const y0 = bot, y1 = mid + 5, Z = v => y0 - clamp(v / N, 0, 1) * (y0 - y1);
  txt(g, '到环', 4, y1 + 14, C.d, 'left', '10px ' + UI);
  for (const v of [0, N]) txt(g, v, x0 - 4, Z(v) + (v ? 3 : -3), C.d, 'right', '10px ' + NUM);
  line(g, [[x0, y1 + .5], [x1, y1 + .5]], '#1e2426'); line(g, [[x0, y0 + .5], [x1, y0 + .5]], C.rule2);
  L.forEach((l, i) => { const v = reach(l, N); g.fillStyle = S.lap && S.lap.n === l.n ? C.w : finished(l) ? l.off.time < par ? C.ok : C.loss : '#536063'; g.fillRect(x0 + i * bw, Z(v), Math.max(1, bw - (bw > 3 ? 1 : 0)), Math.max(1, y0 - Z(v))); });
  // 两个断点之间的中位数，至少 3 圈才画
  const cut = [0, ...new Set(B.map(b => ix(b[0]))), L.length].sort((a, b) => a - b);
  for (let j = 0; j + 1 < cut.length; j++) { const q = L.slice(cut[j], cut[j + 1]); if (q.length < 3) continue; const y = Math.round(Z(median(q.map(l => reach(l, N))))) + .5; line(g, [[x0 + cut[j] * bw, y], [x0 + cut[j + 1] * bw - 1, y]], C.w, 1.4); }
  const s2 = [1, 2, 5, 10, 20, 50].find(q => q * bw > 26) || 100;
  L.forEach((l, i) => { if (l.n % s2 === 0) txt(g, l.n, X(i), h - 6, C.d, 'center', '10px ' + NUM); });
  txt(g, '圈', 4, h - 6, C.d, 'left', '10px ' + UI);
  if (L.length >= 10) { const m = q => Math.round(median(q.map(l => reach(l, N)))), a = m(L.slice(-5)), b = m(L.slice(-10, -5)); $('lowNote').textContent = `近 5 圈中位到 ${a} 环，之前 5 圈 ${b}`; $('lowNote').className = 'sub'; }
  $('lowNote').title = '白横线：两个断点之间各圈到环的中位数。竖线：程序重启。虚竖线：地图大改。点：飞完的圈时，灰折线是当时的最好成绩';
  CU.at = x => { const i = Math.floor((x - x0) / bw); return L[i]; };
}
$('cCurve').onmousemove = e => {
  const l = CU.at && CU.at(e.offsetX);
  if (!l) return tip();
  const b = (S.race.breaks || []).filter(q => q[0] === l.n).map(q => '\n' + q[2]).join('');
  tip(e, lapTip(l) + (fin(l.ms[0]) ? `\n每轮 中位 ${l.ms[0]}　95% ${l.ms[1]} 毫秒` : '') + b);
};
$('cCurve').onmouseleave = () => tip();
$('cCurve').onclick = e => { const l = CU.at && CU.at(e.offsetX); if (l) openLap(l.n, true); };

// ---------------- 逐段对比：这一圈减对照（示范，或最好的一圈）
function refLegs() {
  const m = S.lap && S.lap.meta, b = bestLap(), dm = () => ({name: '示范', legs: k => S.race.map.paths[k] ? S.race.map.paths[k][0] : NaN});
  if (S.ghost !== 'best') return dm();
  if (!b) return {...dm(), why: '还没有完赛圈，改和示范比'};
  if (isOld(b)) return {...dm(), why: `最好的第 ${b.n} 圈是旧地图飞的，改和示范比`};
  if (m && b.n === m.n) return {...dm(), why: '这就是最好的一圈，改和示范比'};
  return {name: `第 ${b.n} 圈`, legs: k => b.loss[k] == null ? NaN : b.legs[k]};
}
function drawCmp() {
  const [g, w, h] = fit($('cCmp')), m = S.lap && S.lap.meta, ks = ringKeys(S.race.map), note = $('lowNote'), say = s => { txt(g, s, 10, 16, C.d, 'left', '12px ' + UI); $('cmpList').innerHTML = ''; note.textContent = ''; CP.at = null; };
  [...$('refSeg').children].forEach(b => b.classList.toggle('on', (b.dataset.g === 'best') === (S.ghost === 'best')));
  if (!m) return say(S.lap && S.lap.live ? '飞完存盘后才能逐段比' : '选一圈飞行记录来比');
  if (isOld(m)) return say(`这一圈用的地图和现在差 ${m.fit} R，环号对不上，不能逐段比`);
  const ref = refLegs(), hit = {};
  if (S.hitL && S.hitL.n === m.n && S.hitL.hits) S.hitL.hits.forEach(q => hit[q[1]] = (hit[q[1]] || 0) + 1);
  const D = ks.filter(k => m.loss[k] != null).map(k => [k, m.legs[k] - ref.legs(k), m.legs[k], ref.legs(k)]).filter(q => fin(q[1]));
  if (!D.length) return say('这一圈没有飞完的段');
  const x0 = 34, x1 = w - 8, bw = (x1 - x0) / ks.length, top = 8, bot = h - 16, hi = clamp(Math.max(...D.map(q => q[1])), 1, 8), lo = clamp(Math.min(...D.map(q => q[1])), -3, -.3), Y = v => bot - (clamp(v, lo, hi) - lo) / (hi - lo) * (bot - top), X = k => x0 + ks.indexOf(k) * bw;
  const st = [.5, 1, 2, 5].find(q => (hi - lo) / q <= (bot - top) / 18) || 5;
  for (let v = Math.ceil(lo / st) * st; v <= hi; v += st) { line(g, [[x0, Math.round(Y(v)) + .5], [x1, Math.round(Y(v)) + .5]], Math.abs(v) < 1e-9 ? C.rule2 : '#1e2426'); txt(g, Math.abs(v) < 1e-9 ? '0' : sg(v, st < 1 ? 1 : 0), x0 - 4, Y(v), C.d, 'right', '10px ' + NUM); }
  for (const [k, d] of D) {
    if (k === S.pin) { g.fillStyle = '#2b3336'; g.fillRect(X(k), top, bw, bot - top); }
    g.fillStyle = css(lossC(d)); g.fillRect(X(k), Math.min(Y(0), Y(d)), Math.max(1, bw - 1), Math.max(1, Math.abs(Y(d) - Y(0))));
    if (hit[k]) { g.fillStyle = C.hit; g.fillRect(X(k), bot - 3, Math.max(2, bw - 1), 2); }
    if (d > hi) txt(g, sg(d), X(k), top + 5, C.w, 'left', '10px ' + NUM);
  }
  const s2 = [1, 2, 5, 10].find(q => q * bw > 19) || 20;
  ks.forEach(k => { if (k % s2 === 0) txt(g, k, X(k) + bw / 2, h - 7, k === S.pin ? C.w : C.d, 'center', '10px ' + NUM); });
  const sum = D.reduce((s, q) => s + q[1], 0), bad = [...D].sort((a, b) => b[1] - a[1]), pos = bad.reduce((s, q) => s + Math.max(0, q[1]), 0), five = bad.slice(0, 5).reduce((s, q) => s + Math.max(0, q[1]), 0);
  note.textContent = ref.why || (ref.name === '示范' ? '' : ref.name + '　') + `合计 ${sg(sum, 2)} s` + (pos > 1 && D.length > 10 && w > 380 ? `　亏得最多的 5 段占亏掉的 ${Math.round(100 * five / pos)}%` : ''); note.title = `能比的 ${D.length} 段合计`;
  $('cmpList').innerHTML = bad.map(([k, d, a, b]) => `<div class="cm${k === S.pin ? ' cur' : ''}" data-k="${k}"><span>${k}</span><span class="${d > .3 ? 'fin' : d < -.1 ? 'ok' : ''}">${sg(d, 2)}</span><span>${a.toFixed(2)}</span><span>${b.toFixed(2)}</span><span class="hit">${hit[k] ? '×' + hit[k] : ''}</span></div>`).join('');
  CP.at = x => { const k = ks[Math.floor((x - x0) / bw)]; return D.find(q => q[0] === k); }; CP.ref = ref; CP.hit = hit;
}
const cmpTip = q => `第 ${q[0]} 段（环 ${q[0] - 1}→${q[0]}）\n这一圈 ${q[2].toFixed(2)}　${CP.ref.name} ${q[3].toFixed(2)}　差 ${sg(q[1], 2)} 秒` + (CP.hit[q[0]] ? `\n疑似碰撞 ${CP.hit[q[0]]} 次（刚撞过之后误报多）` : '') + '\n点一下跳到这段';
function goSeg(k) { S.pin = k; seekRing(k); setPlay(false); V.focusLeg(k); slow = S.dirty = true; }
$('cCmp').onmousemove = e => { const q = CP.at && CP.at(e.offsetX); tip(e, q ? cmpTip(q) : ''); const k = q ? q[0] : -1; if (k !== S.hoverRing) { S.hoverRing = k; S.dirty = true; } };
$('cmp').onmouseleave = () => { tip(); if (S.hoverRing >= 0) { S.hoverRing = -1; S.dirty = true; } };
$('cCmp').onclick = e => { const q = CP.at && CP.at(e.offsetX); if (q) goSeg(q[0]); };
$('cmpList').onclick = e => { const d = e.target.closest('.cm'); if (d) goSeg(+d.dataset.k); };
$('cmpList').onmousemove = e => { const d = e.target.closest('.cm'), k = d ? +d.dataset.k : -1; if (k !== S.hoverRing) { S.hoverRing = k; S.dirty = true; } };
$('refSeg').onclick = async e => { const b = e.target.closest('button'); if (!b) return; S.ghost = b.dataset.g; await setGhost(); slow = stripDirty = S.dirty = true; };

async function loadHits() {                            // 这一圈疑似碰撞的时刻，选中以后才算
  const l = S.lap, m = l && l.meta, race = S.race.id;
  S.hitL = null;
  if (!m) return;
  try {
    const d = await (await get(`/api/contacts?id=${race}&n=${m.n}`)).json();
    if (S.lap !== l) return;
    S.hitL = {n: m.n, ...d}; stripDirty = slow = S.dirty = true;
  } catch { }
}
