'use strict';
// 右下角另外两页：失败归类、模拟对比。归类在服务器的后台进程里逐圈算，这里每隔几秒取一次。
const WC = {line: ['线选错', C.hit], start: ['上一段带偏', C.loss], lat: ['没跟住·左右', C.tgt], alt: ['没跟住·高度', C.spd], none: ['没撞', '#5a6467']};
const WC_SHORT = {line: '线选错', start: '带偏', lat: '偏左右', alt: '偏高度', none: '没撞'};
const WC_LONG = {line: '在线上撞（线选错）', start: '开段就偏（上一段带偏）', lat: '中途偏·左右（没跟住线）', alt: '中途偏·高度（没跟住线）', none: '没撞'};
const WY = {key: '', txt: '', d: null, sim: null, err: '', busy: false, at: null};

const whyLap = () => S.lap && S.lap.meta ? S.lap.meta.n : S.race && S.race.laps.length ? S.race.laps[S.race.laps.length - 1].n : -1;

async function whyPull() {
  if (WY.busy || document.hidden || S.page === 'over' || !S.race || S.low !== 'why' && S.low !== 'sim') return;
  const id = S.race.id, n = whyLap(), tab = S.low;
  WY.busy = true;
  try {
    const a = await (await get(`/api/why?id=${id}&n=${n}`)).text(), b = tab === 'sim' ? await (await get('/api/sim?id=' + id)).text() : '';
    const moved = a + b !== WY.txt || WY.key !== id + tab || WY.err;
    Object.assign(WY, {key: id + tab, txt: a + b, d: {id, ...JSON.parse(a)}, sim: b ? JSON.parse(b) : null, err: ''});
    if (moved) drawLow();
  } catch (e) {
    Object.assign(WY, {key: id + tab, txt: '', d: null, sim: null, err: e.message === '没有这份数据' ? '服务还是旧版本，重启 viz/server.py 之后才有' : '取不到：' + e.message});
    drawLow();
  }
  WY.busy = false;
}
setInterval(whyPull, 2500);

function quant(v, q) { const a = [...v].sort((x, y) => x - y), i = (a.length - 1) * q, j = Math.floor(i); return lerp(a[j], a[Math.min(a.length - 1, j + 1)], i - j); }
// 每段的基准：手上这些圈里这一段用时的 25% 分位。亏的秒 = 用时 − 基准
function whySums() {
  const laps = WY.d.laps.filter(l => l.segs), by = {};
  laps.forEach(l => l.segs.forEach(e => { if (e.T != null) (by[e.k] = by[e.k] || []).push(e.T); }));
  const base = {};
  for (const k in by) base[k] = quant(by[k], .25);
  const rows = laps.map(l => {
    const sum = {}, num = {};
    for (const c in WC) sum[c] = num[c] = 0;
    l.segs.forEach(e => { e.loss = e.T != null ? e.T - base[e.k] : null; num[e.c]++; sum[e.c] += e.loss || 0; });
    return {...l, sum, num};
  });
  return rows.sort((a, b) => a.n - b.n);
}

const whyReady = () => WY.d && S.race && WY.d.id === S.race.id;
const whyWait = () => WY.d.err ? '有的圈算不了：' + WY.d.err : WY.d.wait ? `后台在算，还差 ${WY.d.wait} 圈` : '';

function drawWhy() {
  const [g, w, h] = fit($('cWhy')), note = $('lowNote'), list = $('whyList'), n = whyLap();
  const say = s => { txt(g, s, 8, 14, C.d, 'left', '12px ' + UI); list.innerHTML = ''; note.textContent = ''; WY.at = null; };
  if (!S.race.laps.length) return say('没有飞行记录');
  if (WY.key !== S.race.id + 'why') whyPull();
  if (WY.err) return say(WY.err);
  if (!whyReady()) return say('读取中');
  const all = whySums(), recent = all.filter(l => WY.d.window.includes(l.n)), cur = all.find(l => l.n === n), raw = WY.d.laps.find(l => l.n === n);
  if (WY.d.laps.every(l => l.n !== n) && WY.d.window.indexOf(n) < 0) whyPull();
  note.textContent = [cur ? `圈 ${n} ${cur.snap ? '快照 ' + cur.snap : '无快照，按当前档案'}` : '', whyWait()].filter(Boolean).join('　');
  note.title = note.textContent + '\n快照：飞这一圈之前最后保存的那份档案（data/keep）';
  if (!all.length) return say(whyWait() || '最近几圈都算不了');
  // 上面：各类的本圈和近几圈平均
  const c5 = w - 6, c4 = c5 - 42, c3 = c4 - 38, c2 = c3 - 38, hd = '10px ' + UI;
  txt(g, '本圈次', c2, 8, C.d, 'right', hd); txt(g, '亏 s', c3, 8, C.d, 'right', hd); txt(g, `近${recent.length} 次`, c4, 8, C.d, 'right', hd); txt(g, '亏/圈', c5, 8, C.d, 'right', hd);
  Object.entries(WC).forEach(([c, [name, col]], i) => {
    const y = 20 + i * 12;
    g.fillStyle = col; g.fillRect(6, y - 4, 8, 8);
    txt(g, name, 18, y, C.t, 'left', '11px ' + UI);
    if (cur) { txt(g, cur.num[c], c2, y, cur.num[c] ? C.w : C.d, 'right', '10px ' + NUM); txt(g, sg(cur.sum[c]), c3, y, C.w, 'right', '10px ' + NUM); }
    else txt(g, '—', c2, y, C.d, 'right', '10px ' + NUM);
    if (recent.length) { txt(g, (recent.reduce((s, l) => s + l.num[c], 0) / recent.length).toFixed(1), c4, y, C.d, 'right', '10px ' + NUM); txt(g, sg(recent.reduce((s, l) => s + l.sum[c], 0) / recent.length), c5, y, C.t, 'right', '10px ' + NUM); }
  });
  // 下面：每圈一根柱，按类堆亏掉的秒
  const x0 = 30, x1 = w - 6, top = 86, bot = h - 14;
  WY.at = null;
  if (bot - top > 16 && recent.length) {
    const up = l => Object.keys(WC).reduce((s, c) => s + Math.max(0, l.sum[c]), 0), mx = Math.max(1, ...recent.map(up)), Y = v => bot - v / mx * (bot - top);
    line(g, [[x0, bot + .5], [x1, bot + .5]], C.rule2); line(g, [[x0, top + .5], [x1, top + .5]], '#1e2426');
    txt(g, mx.toFixed(0) + 's', x0 - 3, top, C.d, 'right', '10px ' + NUM); txt(g, '0', x0 - 3, bot - 2, C.d, 'right', '10px ' + NUM);
    const ns = WY.d.window, bw = (x1 - x0) / Math.max(ns.length, 8);
    ns.forEach((m, i) => {
      const x = x0 + i * bw, l = recent.find(q => q.n === m), mid = x + bw / 2;
      let a = 0;
      if (l) for (const c in WC) { const v = Math.max(0, l.sum[c]); if (v) { g.fillStyle = WC[c][1]; g.fillRect(x + 1, Y(a + v), Math.max(1, bw - 3), Math.max(.5, Y(a) - Y(a + v))); a += v; } }
      else txt(g, '…', mid, bot - 6, C.d, 'center', '10px ' + NUM);
      if (m === n) { g.strokeStyle = C.w; g.lineWidth = 1; g.strokeRect(x + .5, top - 2.5, Math.max(2, bw - 2), bot - top + 3); }
      if (bw > 20 || m % 2 === 0) txt(g, m, mid, h - 6, m === n ? C.w : C.d, 'center', '10px ' + NUM);
    });
    WY.at = (x, y) => y > top - 6 ? recent.find(q => q.n === ns[Math.floor((x - x0) / bw)]) : null;
  }
  // 右边：这一圈每段
  if (!cur) { list.innerHTML = `<div class="none">${esc(raw && raw.skip ? raw.skip : '这一圈还没算好')}</div>`; return; }
  const segs = [...cur.segs].sort((a, b) => (a.c === 'none') - (b.c === 'none') || (b.loss ?? 1e9) - (a.loss ?? 1e9));
  list.innerHTML = segs.map(e => `<div class="wy${e.k === S.pin ? ' cur' : ''}${e.c === 'none' ? ' na' : ''}" data-k="${e.k}"><span>${e.k}</span><span style="color:${e.c === 'none' ? 'inherit' : WC[e.c][1]}">${WC_SHORT[e.c]}</span><span>${e.loss == null ? '未完' : sg(e.loss)}</span><span>${e.c === 'none' ? '' : sg(e.dr)}</span><span>${e.c === 'none' ? '' : sg(e.dh)}</span></div>`).join('');
  WY.cur = cur;
}
const whySeg = e => `第 ${e.k} 段　${WC_LONG[e.c]}` + (e.c === 'none' ? '' : `\n第一次撞在进段 ${e.s} / ${e.L} R，这段共撞 ${e.nh} 次\n离选的线 左右 ${sg(e.dr, 2)}　高 ${sg(e.dh, 2)} R`) +
  (e.loss == null ? '\n这一段没飞完，不计秒数' : `\n用时 ${e.T.toFixed(2)} 秒，比基准 ${sg(e.loss, 2)}`) + '\n点一下定位到图上';
const whyAt = e => { const d = e.target.closest('.wy'); return d && WY.cur && WY.cur.segs.find(q => q.k === +d.dataset.k); };
$('whyList').onmousemove = e => { const q = whyAt(e), k = q ? q.k : -1; tip(e, q ? whySeg(q) : ''); if (k !== S.hoverRing) { S.hoverRing = k; S.dirty = true; } };
$('whyList').onclick = async e => {
  const q = whyAt(e);
  if (!q) return;
  setFollow(false);                                    // 不然真机在飞时马上被实时画面顶掉
  if (!S.lap || !S.lap.meta || S.lap.n !== WY.cur.n) await openLap(WY.cur.n, true);
  goSeg(q.k);
  if (q.t != null) seek(q.t - .6);                     // 停在撞之前一点
};
$('cWhy').onmousemove = e => {
  const l = WY.at && WY.at(e.offsetX, e.offsetY);
  tip(e, l ? `第 ${l.n} 圈　${l.snap ? '快照 ' + l.snap : '按当前档案'}\n` + Object.keys(WC).map(c => `${WC[c][0]}　${l.num[c]} 段　亏 ${sg(l.sum[c])} 秒`).join('\n') : '');
};
$('why').onmouseleave = () => { tip(); if (S.hoverRing >= 0) { S.hoverRing = -1; S.dirty = true; } };
$('cWhy').onclick = e => { const l = WY.at && WY.at(e.offsetX, e.offsetY); if (l) { setFollow(false); openLap(l.n, true); } };

// ---------------- 模拟对比：data/sim 里的模拟圈，和真机最近 10 圈并排
function drawSim() {
  const el = $('sim'), note = $('lowNote'), par = S.race.par;
  note.textContent = '';
  if (WY.key !== S.race.id + 'sim') whyPull();
  const say = s => el.innerHTML = `<div class="none">${esc(s)}</div>`;
  if (WY.err) return say(WY.err);
  if (!whyReady() || !WY.sim) return say('读取中');
  const mean = v => v.length ? v.reduce((a, b) => a + b, 0) / v.length : NaN, med = v => v.length ? quant(v, .5) : NaN, pc = (a, n) => n ? `${Math.round(100 * a / n)}%<i>${a}/${n}</i>` : '—';
  const row = (name, L, hits, cls = '') => {                // L: [{done, T, k}]
    const d = L.filter(q => q.done), ok = d.filter(q => q.T != null && q.T < par);
    return `<tr><td${cls}>${esc(name)}</td><td>${L.length}</td><td>${pc(ok.length, L.length)}</td><td>${pc(d.length, L.length)}</td><td>${fx(med(d.map(q => q.T).filter(q => q != null)), 2)}</td><td>${hits}</td><td>${fx(med(L.map(q => q.k).filter(q => q != null)), 0)}</td></tr>`;
  };
  // 真机：结果取文字日志，撞数取归类里整圈平滑后判的
  const real = S.race.laps.slice(-10), H = real.map(l => WY.d.laps.find(q => q.n === l.n)).filter(q => q && q.nhit != null).map(q => q.nhit);
  const R = real.map(l => ({done: finished(l), T: l.off ? l.off.time : null, k: finished(l) ? Math.max(1, ringKeys(S.race.map).length - 1) : l.max}));
  let body = real.length ? row('真机 近' + real.length + '圈', R, H.length ? fx(mean(H), 1) + (H.length < real.length ? `<i>${H.length} 圈</i>` : '') : '—') : '<tr><td>真机</td><td colspan="6">没有飞行记录</td></tr>';
  const sim = WY.sim.rows;
  if (sim && sim.length) {
    const by = new Map();                                   // 按名字分，最后写入的排前面
    for (const [tag, T, done, hits, k] of sim) { const q = by.get(tag) || []; by.delete(tag); q.push({T, done, hits, k}); by.set(tag, q); }
    body += [...by].reverse().map(([tag, q]) => row('模拟 ' + (tag || '未命名'), q, fx(mean(q.map(x => x.hits).filter(x => x != null)), 1))).join('');
  }
  el.innerHTML = `<table class="tb"><tr><th>来源</th><th data-en="Laps">圈</th><th>达标</th><th>飞完</th><th title="只算飞完的圈，中位数">用时 s</th><th title="每圈撞击次数，平均。模拟和真机的判法不同，只看趋势">撞/圈</th><th title="到第几环，中位数">到环</th></tr>${body}</table>` +
    `<p class="n">标准 ${par} 秒。${sim && sim.length ? `模拟数据 ${hm(WY.sim.at)} 更新，撞击判法和真机不同。` : '还没有模拟数据'}${WY.d.wait ? `　真机撞数在算，还差 ${WY.d.wait} 圈` : ''}</p>`;
}
