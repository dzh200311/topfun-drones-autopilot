'use strict';
// 赛道立体图：WebGL2 画线（每条线段一个实例，屏幕空间加粗），文字和标记画在上面一层 2D 画布。
const V = (() => {
  const cv = $('gl'), ov = $('ov');
  const gl = cv.getContext('webgl2', {antialias: true, alpha: false, powerPreference: 'low-power'});
  const cam = {yaw: -.6, pitch: .85, dist: 200, tx: 0, ty: 0, tz: 0, hold: null};
  let prog, U, W = 1, H = 1, M = null, eye = [0, 0, 0], bound = null, batches = {}, drawn = [];

  const VS = `#version 300 es
  layout(location=0) in vec2 q; layout(location=1) in vec3 a; layout(location=2) in vec3 b;
  layout(location=3) in vec4 ca; layout(location=4) in vec4 cb; layout(location=5) in float w;
  uniform mat4 m; uniform vec2 px; uniform float zx, alpha, cut; out vec4 c;
  void main(){
    vec4 A=m*vec4(a.xy,a.z*zx,1.), B=m*vec4(b.xy,b.z*zx,1.);
    float n=.05; vec4 kA=ca, kB=cb;
    if(A.w<n&&B.w<n){gl_Position=vec4(2.,2.,2.,1.);return;}
    if(A.w<n){A=mix(A,B,(n-A.w)/(B.w-A.w));} else if(B.w<n){B=mix(B,A,(n-B.w)/(A.w-B.w));}
    vec2 sa=A.xy/A.w*px, sb=B.xy/B.w*px, d=sb-sa; float l=length(d);
    d=l>1e-4?d/l:vec2(1.,0.); vec2 o=vec2(-d.y,d.x);
    vec4 P=mix(A,B,q.x); vec2 s=mix(sa,sb,q.x)+o*q.y*w*.5+d*(q.x-.5)*min(w,2.)*.6;
    gl_Position=vec4(s/px*P.w,P.z,P.w); c=mix(kA,kB,q.x); c.a*=P.w<cut?alpha*.22:alpha;
  }`;
  const FS = `#version 300 es
  precision mediump float; in vec4 c; out vec4 o; void main(){o=c;}`;

  // 通道带：沿示范线铺一条，横向一格一格查危险表。表里没有样本的格画灰斜线，不上色
  const RVS = `#version 300 es
  layout(location=0) in vec3 p; layout(location=1) in vec4 v; uniform mat4 m; uniform float zx; out vec4 f;
  void main(){gl_Position=m*vec4(p.xy,p.z*zx,1.); f=v;}`;
  const RFS = `#version 300 es
  precision highp float; uniform highp sampler2D tab; uniform float nr,dr,top,d; in vec4 f; out vec4 o;
  vec3 ramp(float v){vec3 a=vec3(52,112,84),b=vec3(82,92,78),c=vec3(150,58,44),e=vec3(255,66,54);
    return (v<.06?mix(a,b,v/.06):v<.2?mix(b,c,(v-.06)/.14):mix(c,e,min(1.,(v-.2)/.3)))/255.;}
  void main(){
    if(f.x>f.w||f.x<f.z) discard;
    vec4 t=texelFetch(tab,ivec2(int(floor(f.x/dr+nr*.5)),int(floor(f.y+.5))),0);
    if(t.g>0.||t.b>0.){float v=t.r*255./250.*top; o=vec4(ramp(v),.5+.3*min(1.,v/.3)); return;}
    if(abs(f.x)>1.9) discard;
    if(mod(gl_FragCoord.x+gl_FragCoord.y,8.*d)<1.1*d) o=vec4(.55,.59,.6,.4); else discard;
  }`;
  const rib = {legs: {}};
  // k 段第 s（沿路 R）处的点、向右的法线；o = 偏右、偏高
  function railOf(map, k) {
    const P = legPoints(map, k), L = [0];
    for (let i = 1; i < P.length; i++) L.push(L[i - 1] + Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1]));
    return {P, L, len: L[L.length - 1]};
  }
  function railAt(r, s) {
    s = clamp(s, 0, r.len);
    let i = 1;
    while (i < r.L.length - 1 && r.L[i] < s) i++;
    const a = r.P[i - 1], b = r.P[i], f = clamp((s - r.L[i - 1]) / (r.L[i] - r.L[i - 1] || 1), 0, 1);
    return [0, 1, 2].map(j => lerp(a[j], b[j], f));
  }
  function planH(leg, s) {                             // 计划高度偏移；没有计划就是 0
    const m = leg && leg.plan;
    if (!m || !m.length) return 0;
    const f = s / (leg.L || 1);
    if (f <= m[0][0]) return m[0][2];
    for (let i = 1; i < m.length; i++) if (f <= m[i][0]) return lerp(m[i - 1][2], m[i][2], (f - m[i - 1][0]) / (m[i][0] - m[i - 1][0] || 1));
    return m[m.length - 1][2];
  }
  function corridor() {                                // 一段一个小网格 + 一张小贴图
    if (!gl) return;
    for (const q of Object.values(rib.legs)) { gl.deleteTexture(q.tex); gl.deleteBuffer(q.buf); gl.deleteVertexArray(q.vao); }
    rib.legs = {};
    const D = S.cor, map = S.race.map;
    if (!D || !map) return;
    for (const k in D.legs) {
      const g = D.legs[k], r = railOf(map, +k), n = g.n, hw = D.nr * D.dr / 2, th = [];
      if (!r.P.length || r.len < .1) continue;
      for (let i = 0; i < n; i++) { const s = r.len * i / (n - 1), a = railAt(r, s - .9), b = railAt(r, s + .9); th.push(Math.atan2(b[1] - a[1], b[0] - a[0])); if (i) while (th[i] - th[i - 1] > Math.PI) th[i] -= 2 * Math.PI; if (i) while (th[i] - th[i - 1] < -Math.PI) th[i] += 2 * Math.PI; }
      const v = new Float32Array(n * 14), ds = r.len / (n - 1);
      for (let i = 0; i < n; i++) {
        const s = ds * i, c = railAt(r, s), h = planH(g, s), cur = (th[Math.min(n - 1, i + 2)] - th[Math.max(0, i - 2)]) / (ds * (Math.min(n - 1, i + 2) - Math.max(0, i - 2)));      // 弯的内侧超过转弯半径就不铺，免得折起来
        const lo = cur < -.01 ? Math.max(-hw, .92 / cur) : -hw, hi = cur > .01 ? Math.min(hw, .92 / cur) : hw, nx = -Math.sin(th[i]), ny = Math.cos(th[i]);
        v.set([c[0] - nx * hw, c[1] - ny * hw, c[2] + h, -hw, i, lo, hi, c[0] + nx * hw, c[1] + ny * hw, c[2] + h, hw, i, lo, hi], i * 14);
      }
      const raw = Uint8Array.from(atob(g.tab), q => q.charCodeAt(0)), px = new Uint8Array(n * D.nr * 4);
      for (let i = 0; i < n * D.nr; i++) { px[i * 4] = raw[i * 3]; px[i * 4 + 1] = raw[i * 3 + 1]; px[i * 4 + 2] = raw[i * 3 + 2]; px[i * 4 + 3] = 255; }
      g.raw = raw;
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, D.nr, n, 0, gl.RGBA, gl.UNSIGNED_BYTE, px);
      for (const [a, b] of [[gl.TEXTURE_MIN_FILTER, gl.NEAREST], [gl.TEXTURE_MAG_FILTER, gl.NEAREST], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, a, b);
      const vao = gl.createVertexArray(), buf = gl.createBuffer();
      gl.bindVertexArray(vao); gl.bindBuffer(gl.ARRAY_BUFFER, buf); gl.bufferData(gl.ARRAY_BUFFER, v, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0); gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 28, 12);
      gl.bindVertexArray(null);
      rib.legs[k] = {tex, buf, vao, n: n * 2};
    }
  }
  function drawRibbon(k0, k1) {
    gl.useProgram(rib.prog); gl.uniformMatrix4fv(rib.u.m, false, M); gl.uniform1f(rib.u.zx, S.zx); gl.uniform1i(rib.u.tab, 0);
    gl.uniform1f(rib.u.nr, S.cor.nr); gl.uniform1f(rib.u.dr, S.cor.dr); gl.uniform1f(rib.u.top, S.cor.top); gl.uniform1f(rib.u.d, devicePixelRatio || 1);
    gl.activeTexture(gl.TEXTURE0);
    for (const k in rib.legs) if (k >= k0 && k <= k1) { gl.bindTexture(gl.TEXTURE_2D, rib.legs[k].tex); gl.bindVertexArray(rib.legs[k].vao); gl.drawArrays(gl.TRIANGLE_STRIP, 0, rib.legs[k].n); }
    gl.useProgram(prog);
  }
  // 障碍物（data/obstacles，录像视差还原）：先铺半透明的面、写深度，再描没被挡住的棱
  const BVS = `#version 300 es
  layout(location=0) in vec3 p; layout(location=1) in vec4 c; uniform mat4 m; uniform float zx, cut; out vec4 f;
  void main(){gl_Position=m*vec4(p.xy,p.z*zx,1.); f=c; f.a*=step(cut,gl_Position.w);}`;
  const box = {n: 0};
  function obstacles() {
    const O = S.race.obst, B = O ? O.boxes : [], seg = new Seg(), F = [], most = O && O.laps.length || 6;
    box.n = 0;
    if (!gl) return;
    for (const [x, y, z0, z1, rx, ry, n] of B) {
      const a = n == null ? 1 : clamp(n / most, .3, 1), P = (i, j, z) => [x + i * rx, y + j * ry, z], e = [150, 160, 163, .2 + .65 * a];
      const c = [[-1, -1], [1, -1], [1, 1], [-1, 1]];
      c.forEach(([i, j], q) => {
        const [u, v] = c[(q + 1) % 4], sh = q % 2 ? .15 : .19, col = [sh, sh * 1.08, sh * 1.1, .3 + .4 * a];
        seg.add(P(i, j, z0), P(u, v, z0), e, e, 1); seg.add(P(i, j, z1), P(u, v, z1), e, e, 1); seg.add(P(i, j, z0), P(i, j, z1), e, e, 1);
        for (const [s, t, z] of [[i, j, z0], [u, v, z0], [u, v, z1], [i, j, z0], [u, v, z1], [i, j, z1]]) F.push(...P(s, t, z), ...col);
      });
      const col = [.24, .26, .265, .3 + .4 * a];
      for (const [i, j] of [c[0], c[1], c[2], c[0], c[2], c[3]]) F.push(...P(i, j, z1), ...col);
    }
    upload('obst', seg);
    if (!box.vao) { box.vao = gl.createVertexArray(); box.buf = gl.createBuffer(); }
    gl.bindVertexArray(box.vao); gl.bindBuffer(gl.ARRAY_BUFFER, box.buf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(F), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0); gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 28, 12);
    gl.bindVertexArray(null);
    box.n = F.length / 7;
  }
  function drawBoxes(P) {                              // 尾随时挡在镜头和飞机之间的只留淡淡的棱
    if (!box.n) return;
    const cut = S.cam === 'chase' && P ? dot(sub([P.x, P.y, P.z * S.zx], eye), look.f) + 1.5 : -1;
    gl.useProgram(box.prog); gl.uniformMatrix4fv(box.m, false, M); gl.uniform1f(box.zx, S.zx); gl.uniform1f(box.cut, cut);
    gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(1.5, 3); gl.bindVertexArray(box.vao); gl.drawArrays(gl.TRIANGLES, 0, box.n); gl.disable(gl.POLYGON_OFFSET_FILL);
    gl.useProgram(prog); gl.uniform1f(U.cut, cut); draw('obst'); gl.uniform1f(U.cut, -1);
  }

  function init() {
    if (!gl) return;
    const sh = (t, s) => { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(x)); return x; };
    prog = gl.createProgram();
    gl.attachShader(prog, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(prog);
    U = Object.fromEntries(['m', 'px', 'zx', 'alpha', 'cut'].map(n => [n, gl.getUniformLocation(prog, n)]));
    const rp = gl.createProgram();
    gl.attachShader(rp, sh(gl.VERTEX_SHADER, RVS)); gl.attachShader(rp, sh(gl.FRAGMENT_SHADER, RFS)); gl.linkProgram(rp);
    rib.prog = rp; rib.u = Object.fromEntries(['m', 'zx', 'tab', 'nr', 'dr', 'top', 'd'].map(n => [n, gl.getUniformLocation(rp, n)]));
    box.prog = gl.createProgram();
    gl.attachShader(box.prog, sh(gl.VERTEX_SHADER, BVS)); gl.attachShader(box.prog, sh(gl.FRAGMENT_SHADER, FS.replace('in vec4 c;', 'in vec4 f;').replace('o=c', 'if(f.a<.02) discard; o=f'))); gl.linkProgram(box.prog);
    box.m = gl.getUniformLocation(box.prog, 'm'); box.zx = gl.getUniformLocation(box.prog, 'zx'); box.cut = gl.getUniformLocation(box.prog, 'cut');
    init.quad = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, init.quad);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, -1, 1, -1, 0, 1, 1, 1]), gl.STATIC_DRAW);
    gl.enable(gl.BLEND); gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE);
    gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL);
  }

  // 线段收集器：每段 15 个数
  class Seg {
    constructor() { this.a = []; }
    add(a, b, ca, cb, w = 1) { this.a.push(a[0], a[1], a[2], b[0], b[1], b[2], ca[0] / 255, ca[1] / 255, ca[2] / 255, ca[3] ?? 1, cb[0] / 255, cb[1] / 255, cb[2] / 255, cb[3] ?? 1, w); }
  }
  function upload(name, seg) {
    let b = batches[name];
    if (!b) {
      b = batches[name] = {buf: gl.createBuffer(), vao: gl.createVertexArray(), n: 0};
      gl.bindVertexArray(b.vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, init.quad); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    }
    const d = seg.a instanceof Float32Array ? seg.a : new Float32Array(seg.a);
    b.n = d.length / 15;
    gl.bindBuffer(gl.ARRAY_BUFFER, b.buf); gl.bufferData(gl.ARRAY_BUFFER, d, gl.DYNAMIC_DRAW);
  }
  function draw(name, from = 0, to = 1e9, alpha = 1) {
    const b = batches[name];
    if (!b) return;
    to = Math.min(to, b.n);
    if (to <= from) return;
    gl.bindVertexArray(b.vao); gl.bindBuffer(gl.ARRAY_BUFFER, b.buf);
    [[1, 3, 0], [2, 3, 3], [3, 4, 6], [4, 4, 10], [5, 1, 14]].forEach(([l, n, o]) => { gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, n, gl.FLOAT, false, 60, from * 60 + o * 4); gl.vertexAttribDivisor(l, 1); });
    gl.uniform1f(U.alpha, alpha);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, to - from);
  }

  // ---------------- 相机：x 北 y 东 z 上，矩阵直接吃这套坐标
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const crs = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const nrm = a => { const l = Math.hypot(...a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
  function look(E, fwd, up, fov, ortho) {
    const f = nrm(fwd), r = nrm(crs(up, f)), u = crs(f, r), as = W / H, n = .3, F = 6000;   // 左手系：东在北的右边
    let m;
    if (ortho) {
      const sy = 1 / ortho, sx = sy / as, sz = 2 / (2 * F);
      m = [r[0] * sx, u[0] * sy, f[0] * sz, 0, r[1] * sx, u[1] * sy, f[1] * sz, 0, r[2] * sx, u[2] * sy, f[2] * sz, 0, -dot(r, E) * sx, -dot(u, E) * sy, -dot(f, E) * sz, 1];
    } else {
      const s = 1 / Math.tan(fov / 2), A = (F + n) / (F - n), B = -2 * F * n / (F - n);
      m = [r[0] * s / as, u[0] * s, f[0] * A, f[0], r[1] * s / as, u[1] * s, f[1] * A, f[1], r[2] * s / as, u[2] * s, f[2] * A, f[2], -dot(r, E) * s / as, -dot(u, E) * s, -dot(f, E) * A + B, -dot(f, E)];
    }
    M = m; eye = E; look.ortho = ortho; look.s = ortho ? H / 2 / ortho : H / 2 / Math.tan(fov / 2); look.f = f; look.r = r; look.u = u;
  }
  function proj(p) {                                   // → [屏幕 x, y, 深度]，在身后返回 null
    const x = p[0], y = p[1], z = p[2] * S.zx, w = M[3] * x + M[7] * y + M[11] * z + M[15];
    if (w < .05) return null;
    return [(1 + (M[0] * x + M[4] * y + M[8] * z + M[12]) / w) * W / 2, (1 - (M[1] * x + M[5] * y + M[9] * z + M[13]) / w) * H / 2, w];
  }
  const pxPerR = p => { if (look.ortho) return look.s; const d = dot(sub([p[0], p[1], p[2] * S.zx], eye), look.f); return d > .05 ? look.s / d : 0; };

  function aim(P) {
    if (S.cam === 'chase' && P) {
      const h = cam.hold, psi = P.psi + (cam.cy || 0), back = clamp(cam.cd || 9, 3, 60), pi = clamp((cam.cp ?? .3), -.2, 1.4);
      const want = [P.x, P.y, P.z * S.zx, psi];
      if (!h || Math.hypot(h[0] - want[0], h[1] - want[1]) > 12) cam.hold = want;
      else { const dp = Math.atan2(Math.sin(psi - h[3]), Math.cos(psi - h[3])); cam.hold = [0, 1, 2].map(i => lerp(h[i], want[i], .35)); cam.hold.push(h[3] + dp * .12); }
      const q = cam.hold, c = Math.cos(q[3]), s = Math.sin(q[3]), E = [q[0] - c * back * Math.cos(pi), q[1] - s * back * Math.cos(pi), q[2] + back * Math.sin(pi) + .6];
      look(E, sub([q[0] + c * 4, q[1] + s * 4, q[2] + .6], E), [0, 0, 1], 1.15);
      return;
    }
    if (!S.cam.startsWith('chase')) cam.hold = null;
    const tg = [cam.tx, cam.ty, cam.tz * S.zx];
    if (S.cam === 'plan') return look([tg[0], tg[1], tg[2]], [0, 0, -1], [Math.cos(cam.yaw0 || 0), Math.sin(cam.yaw0 || 0), 0], 0, cam.dist * .42);
    if (S.cam === 'side') return look(tg, [Math.cos(cam.yaw), Math.sin(cam.yaw), 0], [0, 0, 1], 0, cam.dist * .42);
    const cp = Math.cos(cam.pitch), f = [Math.cos(cam.yaw) * cp, Math.sin(cam.yaw) * cp, -Math.sin(cam.pitch)];
    look([0, 1, 2].map(i => tg[i] - f[i] * cam.dist), f, [0, 0, 1], .8);
  }
  function home() {
    if (!bound) return;
    size();
    const [a, b] = bound;
    cam.tx = (a[0] + b[0]) / 2; cam.ty = (a[1] + b[1]) / 2; cam.tz = (a[2] + b[2]) / 2;
    // 让赛道的长边横着放
    let cxx = 0, cyy = 0, cxy = 0;
    for (const k of ringKeys(S.race.map)) { const r = S.race.map.rings[k], x = r[0] - cam.tx, y = r[1] - cam.ty; cxx += x * x; cyy += y * y; cxy += x * y; }
    const ax = .5 * Math.atan2(2 * cxy, cxx - cyy);
    cam.yaw = ax + Math.PI / 2; cam.pitch = .8; cam.yaw0 = 0; cam.cd = 9; cam.cp = .3; cam.cy = 0;
    const as = W / H;
    let hw = 0, hh = 0;
    for (const k of ringKeys(S.race.map)) { const r = S.race.map.rings[k], x = r[0] - cam.tx, y = r[1] - cam.ty; hw = Math.max(hw, Math.abs(x * Math.cos(ax) + y * Math.sin(ax))); hh = Math.max(hh, Math.abs(-x * Math.sin(ax) + y * Math.cos(ax))); }
    if (S.cam === 'plan') { hw = (b[1] - a[1]) / 2; hh = (b[0] - a[0]) / 2; cam.dist = Math.max(hh, hw / as, 12) * 1.14 / .42; }
    else if (S.cam === 'side') cam.dist = Math.max(hw / as, 8) * 1.12 / .42;
    else {                                             // 逐步逼近：让所有环都落在画面里，尽量占满
      cam.dist = Math.max(hw, hh, 14) * 3;
      for (let it = 0; it < 12; it++) {
        aim(null);
        let l = 1e9, r = -1e9, t = 1e9, u = -1e9;
        for (const k of ringKeys(S.race.map)) { const p = proj(S.race.map.rings[k]); if (p) { l = Math.min(l, p[0]); r = Math.max(r, p[0]); t = Math.min(t, p[1]); u = Math.max(u, p[1]); } }
        if (r < l) break;
        const s = cam.dist / look.s, dx = ((l + r) / 2 - W / 2) * s, dy = ((t + u) / 2 - (H - 14) / 2) * s / Math.sin(cam.pitch);
        cam.tx += look.r[0] * dx - Math.cos(cam.yaw) * dy; cam.ty += look.r[1] * dx - Math.sin(cam.yaw) * dy;
        cam.dist *= clamp(Math.max((r - l) / (W - 90), (u - t) / (H - 84)), .5, 2);
      }
    }
    S.dirty = true;
  }

  // ---------------- 几何
  let normals = {}, floor = 0;
  function build() {                                   // 换场次或地图更新时：地面、示范线、原图
    const map = S.race.map, ks = ringKeys(map);
    normals = {};
    if (!ks.length) { bound = null; return; }
    const lo = [0, 0, 0], hi = [0, 0, 0];
    for (const k of ks) for (let i = 0; i < 3; i++) { lo[i] = Math.min(lo[i], map.rings[k][i]); hi[i] = Math.max(hi[i], map.rings[k][i]); }
    bound = [lo, hi]; floor = lo[2] - 3;
    const g = new Seg(), step = 10, r0 = [30, 36, 38], r1 = [48, 56, 59];
    const x0 = Math.floor((lo[0] - 15) / 10) * 10, x1 = Math.ceil((hi[0] + 15) / 10) * 10, y0 = Math.floor((lo[1] - 15) / 10) * 10, y1 = Math.ceil((hi[1] + 15) / 10) * 10;
    for (let x = x0; x <= x1; x += step) g.add([x, y0, floor], [x, y1, floor], x % 50 ? r0 : r1, x % 50 ? r0 : r1);
    for (let y = y0; y <= y1; y += step) g.add([x0, y, floor], [x1, y, floor], y % 50 ? r0 : r1, y % 50 ? r0 : r1);
    build.box = [x0, x1, y0, y1];
    upload('grid', g);
    const d = new Seg();
    route(d, map, [150, 158, 160, .9], 1.2, p => p);
    upload('demo', d);
    for (const k of ks) {
      const a = legPoints(map, k), b = map.rings[k + 1] ? legPoints(map, k + 1) : null, R = map.rings[k];
      const p = a[Math.max(0, a.length - 3)] || [0, 0, 0], q = b ? b[Math.min(2, b.length - 1)] : R;
      let n = [q[0] - p[0], q[1] - p[1], 0];
      if (Math.hypot(...n) < .01) n = [1, 0, 0];
      normals[k] = nrm(n);
    }
    const o = S.race.orig, seg = new Seg();
    if (o && S.race.learned) {                         // 原图按整体转角对齐后叠上去，剩下的差别就是逐环改正
      const a = (S.race.corr ? S.race.corr.rot : 0) * Math.PI / 180, c = Math.cos(a), s = Math.sin(a), f = p => [c * p[0] - s * p[1], s * p[0] + c * p[1], p[2]], col = [178, 128, 74, .9];
      route(seg, o, col, 1.2, f);
      const sh = S.race.corr ? S.race.corr.shift : 0;
      for (const k of ringKeys(o)) { const p = f(o.rings[k]), q = map.rings[k + sh]; if (q) seg.add(p, q, [...col.slice(0, 3), .55], [...col.slice(0, 3), .55], 1); const e = .9; seg.add([p[0] - e, p[1], p[2]], [p[0] + e, p[1], p[2]], col, col, 1.5); seg.add([p[0], p[1] - e, p[2]], [p[0], p[1] + e, p[2]], col, col, 1.5); }
    }
    upload('orig', seg);
  }
  function route(seg, map, col, w, f) {                // 虚线：画 .8 空 .6
    let s = 0;
    for (const k of ringKeys(map)) {
      const P = legPoints(map, k).map(f);
      for (let i = 1; i < P.length; i++) {
        const a = P[i - 1], b = P[i], L = Math.hypot(...sub(b, a)), m = Math.max(1, Math.ceil(L / .7));
        for (let j = 0; j < m; j++, s++) if (s % 2 === 0) seg.add([0, 1, 2].map(i => lerp(a[i], b[i], j / m)), [0, 1, 2].map(i => lerp(a[i], b[i], (j + 1) / m)), col, col, w);
      }
    }
  }
  function trail(lap, w, a) {
    const c = lap.c, n = lap.len, d = new Float32Array(Math.max(0, n - 1) * 15);
    for (let i = 0; i < n - 1; i++) {
      const o = i * 15, u = spdC(Math.hypot(c.vx[i], c.vy[i])), v = spdC(Math.hypot(c.vx[i + 1], c.vy[i + 1]));
      const jump = Math.hypot(c.x[i + 1] - c.x[i], c.y[i + 1] - c.y[i], c.z[i + 1] - c.z[i]) > 1.6;            // 位置改正的跳变画淡
      d.set([c.x[i], c.y[i], c.z[i], c.x[i + 1], c.y[i + 1], c.z[i + 1], u[0] / 255, u[1] / 255, u[2] / 255, jump ? a * .25 : a, v[0] / 255, v[1] / 255, v[2] / 255, jump ? a * .25 : a, w], o);
    }
    return {a: d};
  }
  function trails(others) {
    const L = others.map(l => trail(l, 1, 1).a), all = new Float32Array(L.reduce((s, a) => s + a.length, 0));
    let o = 0;
    for (const a of L) { all.set(a, o); o += a.length; }
    if (gl) upload('past', {a: all});
  }
  const current = () => gl && upload('cur', S.lap && !S.lap.demo ? trail(S.lap, 2.4, 1) : new Seg());

  const RN = 28, CS = Array.from({length: RN + 1}, (_, i) => [Math.cos(i / RN * 2 * Math.PI), Math.sin(i / RN * 2 * Math.PI)]);
  function rings(seg, map, tgt, loss) {
    drawn = [];
    for (const k of ringKeys(map)) {
      const R = map.rings[k], n = normals[k], pp = pxPerR(R), r = pp ? Math.max(1, 5 / pp) : 1, on = k === tgt;
      const v = loss && loss[k] != null ? lossC(loss[k]) : [126, 135, 138], col = on ? [223, 232, 58] : loss && loss[k] != null ? v.map(x => Math.min(255, x * 1.15 + 14)) : v;
      const rt = [-n[1], n[0], 0], z = S.zx, w = on ? 3 : loss && loss[k] > .5 ? 2.4 : 1.6;
      for (let i = 0; i < RN; i++) { const a = CS[i], b = CS[i + 1], q = c => [R[0] + rt[0] * c[0] * r, R[1] + rt[1] * c[0] * r, R[2] + c[1] * r / z]; seg.add(q(a), q(b), col, col, w); }
      seg.add([R[0], R[1], R[2] - r / z], [R[0], R[1], floor], [...col.slice(0, 3), .42], [...col.slice(0, 3), .12], 1);
      const p = proj(R);
      if (p) drawn.push([k, p[0], p[1], Math.max(5, pp * r), p[2]]);
    }
  }
  function craft(seg, P, col, full) {
    const s = Math.max(.55, 8 / (pxPerR([P.x, P.y, P.z]) || 1)), c = Math.cos(P.psi), n = Math.sin(P.psi), z = S.zx;
    const q = (f, r, u = 0) => [P.x + (c * f - n * r) * s, P.y + (n * f + c * r) * s, P.z + u * s / z];
    const L = [[q(1.3, 0), q(-.8, -.8)], [q(-.8, -.8), q(-.35, 0)], [q(-.35, 0), q(-.8, .8)], [q(-.8, .8), q(1.3, 0)]];
    for (const [a, b] of L) seg.add(a, b, col, col, 2);
    seg.add([P.x, P.y, P.z], [P.x, P.y, floor], [...col.slice(0, 3), .6], [...col.slice(0, 3), .25], 1);
    if (full) for (const [a, b] of [[q(-.35, 0), q(-.6, 0, .6)], [q(-.6, 0, .6), q(-.8, 0)]]) seg.add(a, b, col, col, 2);
  }

  function size() { const r = cv.parentElement.getBoundingClientRect(); W = Math.max(1, r.width); H = Math.max(1, r.height); return devicePixelRatio || 1; }

  // ---------------- 每帧
  function frame() {
    const d = size();
    if (cv.width !== Math.round(W * d) || cv.height !== Math.round(H * d)) { cv.width = Math.round(W * d); cv.height = Math.round(H * d); }
    const [g] = fit(ov), map = S.race && S.race.map;
    if (!gl) { txt(g, '这个浏览器不支持 WebGL2，画不了立体图', 10, 20, C.loss); return; }
    gl.viewport(0, 0, cv.width, cv.height); gl.clearColor(12 / 255, 14 / 255, 15 / 255, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    if (!map || !bound) return;
    const P = S.lap && S.lap.len ? pose(S.lap, S.t) : null, G = S.ghostLap && S.ghostLap !== S.lap && P ? pose(S.ghostLap, S.t) : null;
    if (S.rot && S.cam === 'orbit') cam.yaw += .0035;
    aim(P);
    gl.useProgram(prog); gl.uniformMatrix4fv(U.m, false, M); gl.uniform2f(U.px, W / 2, H / 2); gl.uniform1f(U.zx, S.zx); gl.uniform1f(U.cut, -1);
    gl.depthMask(false);
    draw('grid');
    const tg0 = P ? P.k : 0;
    if (S.zone !== 'off' && S.cor) S.zone === 'all' ? drawRibbon(-1, 1e9) : drawRibbon(tg0 - 1, tg0 + 2);
    const wall = S.walls && box.n;
    gl.depthMask(!!wall);                              // 有障碍物时轨迹也写深度，好分前后
    draw('past', 0, 1e9, S.cam === 'chase' ? .5 : .34);
    if (S.orig) draw('orig');
    draw('demo');
    gl.depthMask(true);
    if (P) { draw('cur', 0, P.i + 1, 1); draw('cur', P.i + 1, 1e9, .38); }
    const s = new Seg(), tgt = P ? P.k : -1;
    rings(s, map, tgt, lossOf());
    if (P) {
      const c = S.lap.c, i = P.i;
      const aimAt = S.lap.old ? [c.tx[i], c.ty[i], c.tz[i]] : map.rings[tgt];
      if (aimAt && fin(aimAt[0])) s.add([P.x, P.y, P.z], aimAt, [223, 232, 58, .7], [223, 232, 58, .7], 1);
      if (fin(c.vx[i])) s.add([P.x, P.y, P.z], [P.x + c.vx[i] * .6, P.y + c.vy[i] * .6, P.z + (fin(c.vz[i]) ? c.vz[i] * .6 : 0)], [88, 180, 214], [88, 180, 214], 2);
      if (G) craft(s, G, [150, 158, 160], false);
      craft(s, P, [255, 255, 255], true);
    }
    upload('dyn', s); draw('dyn');
    if (wall) drawBoxes(P);
    over(g, map, P, G, tgt);
  }

  function over(g, map, P, G, tgt) {
    // 撞点
    const used = [];
    for (const h of S.race.hits) {
      const R = map.rings[h[0]], p = R && proj([R[0] + h[1], R[1] + h[2], R[2] + h[3]]);
      if (!p || p[0] < 0 || p[0] > W || p[1] < 0 || p[1] > H) continue;
      const e = h[4] > 0 ? 5 : 3.5;
      line(g, [[p[0] - e, p[1] - e], [p[0] + e, p[1] + e]], C.hit, 1.6); line(g, [[p[0] - e, p[1] + e], [p[0] + e, p[1] - e]], C.hit, 1.6);
      used.push([p[0] - e, p[1] - e, 2 * e + (h[4] > 0 ? 16 : 0), 2 * e]);
      if (h[4] > 0) txt(g, '×' + (h[4] + 1), p[0] + 7, p[1], C.hit);
    }
    // 选中的段：这一圈的走法描白，对照圈描灰虚线
    if (S.pin >= 0) {
      const draw1 = (l, c, w) => { let run = []; const q = l.c; for (let i = 0; i <= l.len; i++) { const p = i < l.len && q.k[i] === S.pin ? proj([q.x[i], q.y[i], q.z[i]]) : null; if (p) run.push(p); else { if (run.length > 1) line(g, run, c, w); run = []; } } };
      if (S.ghostLap && S.ghostLap !== S.lap) { g.setLineDash([5, 4]); draw1(S.ghostLap, '#9aa5a8', 1.4); g.setLineDash([]); }
      if (S.lap && !S.lap.old) draw1(S.lap, C.w, 2.6);
    }
    if (S.hitL && S.lap && S.hitL.n === S.lap.n && S.hitL.hits && !S.lap.old) for (const [t] of S.hitL.hits) {
      const i = at(S.lap, t), q = S.lap.c, p = proj([q.x[i], q.y[i], q.z[i]]);
      if (p) { g.strokeStyle = C.hit; g.lineWidth = 1.2; g.beginPath(); g.arc(p[0], p[1], 5, 0, 7); g.stroke(); }
    }
    // 环号：目标、鼠标指着的优先，其余按近远，放不下就不写
    const loss = lossOf(), put = (x, y, w, h) => { for (const u of used) if (x < u[0] + u[2] && x + w > u[0] && y < u[1] + u[3] && y + h > u[1]) return false; used.push([x, y, w, h]); return true; };
    used.push([0, H - 22, W, 22], [0, 0, 450, (S.zone !== 'off') * 18 + (S.walls && S.race.obst ? 18 : 0)], [W - 64, 0, 64, 64]);
    const pd = P && proj([P.x, P.y, P.z]);
    if (pd) used.push([pd[0] - 9, pd[1] - 9, 18, 18]);
    const pri = k => k === tgt ? -2 : k === S.pin || k === S.hoverRing ? -1 : loss && loss[k] > 1 ? 0 : 1;
    for (const [k, x, y, rr] of [...drawn].sort((a, b) => pri(a[0]) - pri(b[0]) || a[4] - b[4])) {
      if (x < -20 || x > W + 20 || y < -20 || y > H + 20) continue;
      const hot = k === tgt || k === S.hoverRing || k === S.pin, bad = loss && loss[k] != null && loss[k] > 1, s = k + (hot || bad ? loss && loss[k] != null ? ' ' + sg(loss[k]) : '' : ''), w = s.length * 6.1 + 2;
      const o = Math.min(rr, 60) * .75 + 2;
      const at = [[x + o, y - o - 6], [x - o - w, y + o - 5], [x - o - w, y - o - 6], [x + o, y + o - 5]].find(q => put(q[0], q[1], w, 11)) || (hot || bad ? [x + o, y - o - 6] : null);
      if (at) txt(g, s, at[0] + 1, at[1] + 6, k === tgt ? C.tgt : bad ? C.loss : k === S.hoverRing ? C.w : C.d);
    }
    const p0 = proj([0, 0, 0]);
    if (p0) { line(g, [[p0[0] - 6, p0[1]], [p0[0] + 6, p0[1]]], C.w); line(g, [[p0[0], p0[1] - 6], [p0[0], p0[1] + 6]], C.w); if (put(p0[0] + 7, p0[1] - 6, 24, 12)) txt(g, '起点', p0[0] + 8, p0[1], C.w, 'left', '11px ' + UI); }
    if (G) { const q = proj([G.x, G.y, G.z]); if (q && put(q[0] + 10, q[1] + 4, 40, 12)) txt(g, S.ghostLap.demo ? '示范' : '圈' + S.ghostLap.n, q[0] + 11, q[1] + 10, C.t, 'left', '11px ' + UI); }
    // 指北
    const nx = look.r[0], ny = look.u[0], l = Math.hypot(nx, ny);
    if (l > .15) { const a = nx / l, b = -ny / l, cx = W - 32, cy = 32; line(g, [[cx - a * 13, cy - b * 13], [cx + a * 13, cy + b * 13]], C.t, 1); line(g, [[cx + a * 13 - a * 6 - b * 4, cy + b * 13 - b * 6 + a * 4], [cx + a * 13, cy + b * 13], [cx + a * 13 - a * 6 + b * 4, cy + b * 13 - b * 6 - a * 4]], C.t, 1); txt(g, '北', cx - a * 21, cy - b * 21, C.t, 'center', '11px ' + UI); }
    // 底边：比例尺、速度色标
    g.fillStyle = C.p; g.fillRect(0, H - 20, W, 20); line(g, [[0, H - 20.5], [W, H - 20.5]], C.rule);
    const y = H - 10;
    let x = 8;
    const ref = pxPerR([cam.tx, cam.ty, cam.tz]);
    if (S.cam !== 'chase' && ref > 0) {
      const n = [1, 2, 5, 10, 20, 50, 100, 200].find(q => q * ref > 38) || 500, w = n * ref;
      line(g, [[x, y - 4], [x, y + 4], [x, y], [x + w, y], [x + w, y - 4], [x + w, y + 4]], C.t); txt(g, n + ' R' + (S.cam === 'orbit' ? '（视线中心处）' : ''), x + w + 5, y, C.t);
      x += w + (S.cam === 'orbit' ? 138 : 56);
    }
    txt(g, '速度', x, y, C.d, 'left', '11px ' + UI); x += I18N.en ? 46 : 38;
    for (let i = 0; i < 80; i++) { g.fillStyle = css(spdC(i / 80 * VMAX)); g.fillRect(x + i, y - 4, 1, 6); }
    for (const v of [0, 4, 8, 12, 16]) line(g, [[x + v * 5 + .5, y + 2], [x + v * 5 + .5, y + 5]], C.d);
    txt(g, '0', x - 3, y - 1, C.d, 'right', '10px ' + NUM); txt(g, '16 R/s', x + 84, y, C.d); x += 134;
    const key = (c, s, dash) => { g.font = '11px ' + UI; const w = (I18N.en ? g.measureText(s).width + 6 : s.length * 11) + 28; if (x + w > W) return; if (dash) g.setLineDash([3, 3]); line(g, [[x, y], [x + 16, y]], c, 2); g.setLineDash([]); txt(g, s, x + 20, y, C.d, 'left', '11px ' + UI); x += w; };
    key('#969ea0', '示范', 1); key(C.tgt, '目标环'); key(C.loss, '损失');
    if (x + 40 < W && S.race.hits.length) { line(g, [[x, y - 4], [x + 8, y + 4]], C.hit, 1.6); line(g, [[x, y + 4], [x + 8, y - 4]], C.hit, 1.6); txt(g, '撞点（地图里记的）', x + 12, y, C.d, 'left', '11px ' + UI); x += 116; }
    if (x + 70 < W && S.hitL && S.lap && S.hitL.n === S.lap.n && S.hitL.hits && S.hitL.hits.length) { g.strokeStyle = C.hit; g.lineWidth = 1.2; g.beginPath(); g.arc(x + 4, y, 4, 0, 7); g.stroke(); txt(g, '本圈疑似碰撞', x + 12, y, C.d, 'left', '11px ' + UI); x += 88; }
    if (S.orig) key('#b2804a', '录像原图', 1);
    if (S.zone !== 'off' && S.cor) {                   // 左上角：通道带的图例
      const yy = 11;
      let a = 8;
      txt(g, '通道带', a, yy, C.t, 'left', '11px ' + UI); a += I18N.en ? 52 : 42;
      for (let i = 0; i < 60; i++) { g.fillStyle = css(riskC(i / 60 * .5)); g.fillRect(a + i, yy - 5, 1, 10); }
      txt(g, '0', a + 3, yy, C.w, 'left', '10px ' + NUM); txt(g, '≥.5', a + 58, yy, C.w, 'right', '10px ' + NUM); a += 65;
      txt(g, '代价 秒/R', a, yy, C.d, 'left', '11px ' + UI); a += 58;
      g.save(); g.beginPath(); g.rect(a, yy - 5, 18, 10); g.clip(); for (let i = -10; i < 20; i += 5) line(g, [[a + i, yy + 5], [a + i + 10, yy - 5]], '#8c9699', 1); g.restore();
      txt(g, '无数据', a + 22, yy, C.d, 'left', '11px ' + UI); a += 66;
      txt(g, '按飞过的轨迹推算，不是障碍物实测', a, yy, C.d, 'left', '11px ' + UI);
    }
    if (S.walls && S.race.obst) {
      const O = S.race.obst;
      txt(g, `障碍 ${O.boxes.length} 块　${O.by || '录像视差还原，只有大件可靠；细柱、栏杆多半缺失'}` + (W > 900 ? `　用了 ${O.laps.length} 圈，${O.made || ''}` : ''), 8, S.zone !== 'off' && S.cor ? 28 : 11, C.d, 'left', '11px ' + UI);
    }
  }

  // ---------------- 鼠标
  let drag = null;
  ov.addEventListener('contextmenu', e => e.preventDefault());
  ov.addEventListener('pointerdown', e => { ov.setPointerCapture(e.pointerId); drag = {x: e.clientX, y: e.clientY, b: e.button || (e.shiftKey ? 2 : 0), m: 0}; });
  ov.addEventListener('pointermove', e => {
    if (!drag) {
      const k = pick(e);
      if (k !== S.hoverRing) { S.hoverRing = k; S.dirty = true; }
      return tip(e, k >= 0 ? ringTip(k) : '');
    }
    tip();
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    drag.x = e.clientX; drag.y = e.clientY; drag.m += Math.abs(dx) + Math.abs(dy);
    if (drag.m < 4) return;
    if (S.cam === 'chase') { cam.cy = (cam.cy || 0) - dx * .006; cam.cp = clamp((cam.cp ?? .3) + dy * .005, -.2, 1.4); }
    else if (drag.b || S.cam === 'plan') {
      const k = 1 / (look.ortho ? look.s : look.s / cam.dist), u = S.cam === 'orbit' ? [Math.cos(cam.yaw), Math.sin(cam.yaw), 0] : look.u, v = S.cam === 'orbit' ? 1 / Math.max(.35, Math.sin(cam.pitch)) : 1;
      cam.tx += (-look.r[0] * dx + u[0] * dy * v) * k; cam.ty += (-look.r[1] * dx + u[1] * dy * v) * k; if (S.cam === 'side') cam.tz += dy * k / S.zx;
    } else { cam.yaw -= dx * .006; if (S.cam === 'orbit') cam.pitch = clamp(cam.pitch + dy * .005, .03, 1.55); }
    S.dirty = true;
  });
  ov.addEventListener('pointerup', e => { if (drag && drag.m < 4) { const k = pick(e); if (k >= 0) seekRing(k); } drag = null; });
  ov.addEventListener('pointerleave', () => { tip(); if (S.hoverRing >= 0) { S.hoverRing = -1; S.dirty = true; } });
  ov.addEventListener('wheel', e => { e.preventDefault(); const f = Math.exp(e.deltaY * .0012); if (S.cam === 'chase') cam.cd = clamp((cam.cd || 9) * f, 3, 60); else cam.dist = clamp(cam.dist * f, 6, 3000); S.dirty = true; }, {passive: false});
  function pick(e) {
    const r = ov.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    let b = -1, bd = 1e9;
    for (const [k, px, py, rr] of drawn) { const d = Math.hypot(px - x, py - y); if (d < Math.min(rr, 40) + 5 && d < bd) { bd = d; b = k; } }
    return b;
  }
  function focus(k) { const R = S.race.map.rings[k]; if (!R || S.cam === 'chase') return; cam.tx = R[0]; cam.ty = R[1]; cam.tz = R[2]; cam.dist = Math.min(cam.dist, 70); S.dirty = true; }
  function focusLeg(k) {                               // 把第 k 段整个放进画面
    const R = S.race.map.rings, b = R[k], a = R[k - 1] || (k ? b : [0, 0, 0]);
    if (!b || S.cam === 'chase') return;
    let lo = [...b], hi = [...b];
    const eat = p => { for (let i = 0; i < 3; i++) { lo[i] = Math.min(lo[i], p[i]); hi[i] = Math.max(hi[i], p[i]); } };
    eat(a);
    if (S.lap && !S.lap.old) { const c = S.lap.c; for (let i = 0; i < S.lap.len; i++) if (c.k[i] === k && fin(c.x[i])) eat([c.x[i], c.y[i], c.z[i]]); }
    [cam.tx, cam.ty, cam.tz] = [0, 1, 2].map(i => (lo[i] + hi[i]) / 2);
    cam.dist = clamp(Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) * 1.7, 18, 160); S.dirty = true;
  }
  init();
  return {obstacles, corridor, railOf, railAt, planH, frame, build, trails, current, home, focus, focusLeg, cam};
})();
