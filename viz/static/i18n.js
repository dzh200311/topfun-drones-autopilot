'use strict';
// 界面双语。源码里只写中文；英文模式下在显示的边界上翻译：网页的文字和提示、画布上的字。中文模式什么都不做。
// Bilingual UI. The source strings are Chinese; in English mode they are translated where they are displayed
// (DOM text, title/label attributes, canvas text). In Chinese mode this file does nothing but wire up the button.
//
// 词典写法：先按换行和全角空格切成小段，再逐段查。{0} 配不含中文的一截，{*0} 配任意一截（会接着翻），{0|lap} 按数目写单复数。
// 同一个词在某处要译得不一样：在那个标签上写 data-en="…"。标签上有 translate="no" 的不翻。
const I18N = (() => {
  const KEY = 'topfun.lang';
  let lang = new URLSearchParams(location.search).get('lang');
  if (lang !== 'en' && lang !== 'zh') { try { lang = localStorage.getItem(KEY); } catch { } }
  if (lang !== 'en' && lang !== 'zh') lang = /^zh/i.test(navigator.language || '') ? 'zh' : 'en';
  const en = lang === 'en';

  addEventListener('DOMContentLoaded', () => {
    const b = document.getElementById('bLang');
    if (en) { b.textContent = '中'; b.title = 'Switch to Chinese'; }
    b.onclick = () => {
      try { localStorage.setItem(KEY, en ? 'zh' : 'en'); } catch { }
      const u = new URL(location.href), had = u.searchParams.has('lang');
      u.searchParams.delete('lang');
      if (had) location.replace(u.href); else location.reload();
    };
  });
  if (!en) return {en, t: s => s};

  const DICT = {
    // ---- 地点
    '哈姆雷特': 'Hamlet', '沃森湾': 'Watson Bay', '卡普里': 'Capri', '鹿皮沼泽': 'Buckskin Swamp', '巴尔塞罗': 'Balsero', '市中心': 'Downtown',
    '道尔顿岛': 'Dalton Island', '罪恶海滩': 'Vice Beach', '残月沙滩': 'Waning Sands', '安柏西亚': 'Ambrosia', '盖尔霍恩港': 'Port Gellhorn',
    '德雷珀岛': 'Draper Island', '墨卢锯木厂': 'Moreau Sawmill', '米尔波特': 'Millport',

    // ---- 通用
    '{*0} {1}': '{0} {1}', '{*0}（{*1}）': '{0} ({1})', '{*0}～{*1}': '{0}–{1}', '{0}: {*1}': '{0}: {1}',
    '{0} 场': '{0|race}', '{0} 圈': '{0|lap}', '{0} 环': '{0|ring}', '{0} 段': '{0|leg}', '{0} 分': '{0} min', '{0} 小时': '{0} h', '{0} 天': '{0} d', '{0} 秒': '{0} s',
    '{0} 圈 {1} 分': '{0|lap} {1} min', '第 {0} 圈': 'Lap {0}', '第 {0} 段': 'Leg {0}', '圈 {0}': 'Lap {0}', '圈{0}': 'Lap {0}', '环 {0}': 'Ring {0}',
    '标准 {0}': 'Par {0}', '标准 {0} 秒': 'Par {0} s', '示范 {0}': 'Demo {0}', '示范 {0} 秒': 'Demo {0} s', '计时 {0}': 'Timer {0}', '到环 {0}': 'Ring {0}',
    '圈': 'Lap', '段': 'Leg', '秒': 's', '度': 'deg', '毫秒': 'ms', '标准': 'Par', '示范': 'Demo', '实时': 'Live', '回放': 'Replay', '无数据': 'No data', '没有数据': 'No data',
    '北': 'N', '东': 'E', '南': 'S', '西': 'W', '左': 'Left', '右': 'Right', '读取中': 'Loading', '正在读': 'Loading', '没有飞行记录': 'No flights recorded', '没有记录': 'No log',

    // ---- 结果
    '达标': 'Made par', '飞完': 'Finished', '只飞完': 'Finished', '没过': 'Not passed', '没飞完过': 'Never finished', '没飞过': 'Not flown', '未通过': 'Not passed', '正在飞': 'Flying now',
    '没记下': 'No result', '赶不上': 'Too slow', '通过': 'Passed', '坠毁': 'Crashed', '卡住': 'Stuck', '超时': 'Timed out', '飞完了，没到标准时间': 'Finished over par', '赶不上，提前重开': 'Too slow, restarted early', '飞完未达标': 'Finished over par',

    // ---- 顶栏
    '顶趣遥测台': 'Top Fun telemetry', '总览': 'Overview', '单场': 'Race', '场次': 'Race', '圈次': 'Lap',
    '上一场 PgUp': 'Previous race (PgUp)', '下一场 PgDn': 'Next race (PgDn)', '上一圈 [': 'Previous lap ( [ )', '下一圈 ]': 'Next lap ( ] )',
    '跟新圈': 'Follow', '有新圈就自动切过去 F': 'Switch to each new lap automatically (F)', '按键表': 'Keys',
    '示范（录像）': 'Demo (video)', '正在飞 {*0} {1}': 'Flying {0} {1}',
    '真机 在飞': 'Live: flying', '真机 没有实时数据': 'Live: no data', '真机 {*0}没更新': 'Live: {0} ago', '每轮 {0} ms': 'Loop {0} ms', '滞后 {0} ms': 'Lag {0} ms', '处理器 {0}%': 'CPU {0}%',
    '每轮：最近存盘那一圈的中位 / 95%，超过 40 变红': 'Loop: median / 95% of the last saved lap in ms, red above 40', '滞后：画面到手时已经过了多久（中位）': 'Lag: age of the video frame when it arrives (median)', '处理器：整机占用': 'CPU: whole machine',
    'live.json 里没有认得的场次': 'No known race in live.json', '没有 {0}': 'No {0}', 'live.json 已 {0} 秒没更新': 'live.json not updated for {0} s', 'live.json 读到半截': 'live.json was only partly written',

    // ---- 左栏
    '成绩': 'Time', '圈数': 'Laps', '飞行分': 'Min', '达标 {0} 飞完 {1}': 'Par {0}, done {1}', '共 {0} 圈': '{0|lap}', '共 {0} 分': '{0} min',
    '本场各圈到达位置': 'Ring reached per lap', '纵轴 环号': '', '完赛 {0}': 'Finished {0}',
    '落盘': 'Saved', '终环': 'Ring', '计时 s': 'Timer s', '结果': 'Result', '运行日志': 'Run log',
    '右边画的是录像里量出来的地图': 'The view on the right shows the map measured from video', '没有文字日志': 'No text log', '启动时用 --logs 指定文件夹': 'Pass the folder with --logs at startup',
    '{*0} 第 {1} 场': '{0} race {1}', '最好 {0} 秒': 'best {0} s', '完赛最好 {0} 秒': 'best finish {0} s', '{0} 圈，在飞 {1} 分': '{0|lap}, {1} min in the air', '末圈 {0}': 'last lap {0}',
    '到环 {0}（最远 {1}）': 'Ring {0} (furthest {1})', '记录末次计时 {0} 秒': 'last timer reading {0} s', '{0} 秒，差标准 {1}': '{0} s, {1} vs par', '超过时限，没飞完就重开了': 'Over the time limit, restarted before finishing',
    '出处 {0}': 'Source: {0}', '这一圈的结果没有记下来': 'No result was recorded for this lap', '当时的地图和现在差 {0} R，不算损失，位置不对齐': 'The map was {0} R off the current one: no time loss, positions not aligned',

    // ---- 立体图
    '环绕': 'Orbit', '尾随': 'Chase', '俯视': 'Top', '侧视': 'Side', '原图': 'Original', '自转': 'Spin', '高 ×{0}': 'Height ×{0}', '近 {0} 圈': 'Last {0|lap}', '近 0 圈': 'No past laps',
    '对照 示范': 'Vs demo', '对照 圈{0}': 'Vs lap {0}', '对照 无完赛圈': 'Vs best (none)', '对照 无': 'Vs none',
    '通道 近段': 'Corridor: near', '通道 全程': 'Corridor: all', '通道 关': 'Corridor: off', '障碍': 'Obstacles', '障碍 未还原': 'No obstacles',
    '飞过的通道和危险区：近段 / 全程 / 关': 'Flown corridor and risky spots: near / all / off', '录像视差还原的障碍物': 'Obstacles rebuilt from video parallax',
    '示范线（录像里量出来的）': 'Demo line (measured from video)', '起点': 'Start', '{0} R（视线中心处）': '{0} R (at view center)',
    '速度': 'Speed', '目标环': 'Next ring', '损失': 'Loss', '撞点（地图里记的）': 'Hits on map', '本圈疑似碰撞': 'Suspected hits', '录像原图': 'Original map',
    '通道带': 'Corridor', '代价 秒/R': 'Cost s/R', '按飞过的轨迹推算，不是障碍物实测': 'Inferred from flown paths, not measured',
    '障碍 {0} 块': 'Obstacles: {0}', '录像视差还原，只有大件可靠；细柱、栏杆多半缺失': 'From video parallax: only large ones are reliable, thin poles and railings are mostly missing', '用了 {0} 圈，{1}': 'from {0|lap}, {1}', '用了 {0} 圈，': 'from {0|lap}',
    '这个浏览器不支持 WebGL2，画不了立体图': 'This browser has no WebGL2, so the 3D view cannot be drawn',
    '读不到这一场：{*0}': 'Could not load this race: {0}', '第 {0} 圈读不出来：{*1}': 'Could not load lap {0}: {1}', '服务没有回应：{*0}': 'Server not responding: {0}', '这一圈没飞到环 {0}': 'This lap did not reach ring {0}',
    '第 {0} 圈飞的时候地图和现在差 {1} R，轨迹按当时的坐标原样画，和环对不上': 'The map was {1} R off the current one when lap {0} was flown. The path is drawn in the old coordinates and does not line up with the rings',
    '北 {0} 东 {1} 高 {2}': 'N {0}  E {1}  height {2}', '本圈 {0} 秒': 'this lap {0} s', '撞点 {0} 处': '{0|hit spot}', '油门上限 {0}': 'Throttle cap {0}', '偏右 {0}': 'right {0}', '偏高 {0}': 'up {0}', '方向比原图 {0}°': 'Direction {0}° vs original',
    '通道 无数据': 'Corridor: no data', '通道样本 {0} 圈，其中 {1} 圈碰过': 'Corridor samples: {0|lap}, {1} with hits',

    // ---- 机头视角
    '机头视角（按记录重画）': 'Nose view (redrawn from log)', '实机画面': 'Live video', '每秒约 3 帧，默认关': 'About 3 fps, off by default', '抓不到画面：{*0}': 'No picture: {0}',
    '前': 'Fwd', '后': 'Back', '左移': 'Left', '右移': 'Right', '左转': 'Yaw L', '右转': 'Yaw R', '升': 'Up', '降': 'Down', '高 R': 'Ht R',
    '示范：没有按键和识别数据': 'Demo: no input or detection data', '旧圈：不画地图里的环': 'Old lap: map rings not drawn', '识别到环 已采用': 'Ring seen, used', '识别到环 未采用': 'Ring seen, not used', '没看到环': 'No ring seen',

    // ---- 读数
    '读数': 'Readouts', '长度单位 R = 圆环外半径': 'Length unit R = ring outer radius',
    '计时': 'Timer', '离标准': 'To par', '本段已飞': 'Leg time', '本段示范': 'Leg demo', '累计损失': 'Time lost', '水平速': 'Speed', '升降速': 'Climb', '航向': 'Heading', '高度': 'Height', '高差': 'To ring ht', '离航线高': 'Off line ht',
    '操纵': 'Input', '方位差': 'Bearing', '地图距': 'Map dist', '看环距': 'Seen dist', '预计到': 'ETA', '画面动': 'Motion', '画面滞后': 'Video lag', '每轮处理': 'Loop', '连续': 'Analog', '全推': 'Full',
    '标准时间减去当前计时，秒': 'Par time minus the current timer, s', '在这一段里已经花的时间，秒': 'Time spent in this leg so far, s', '录像里人飞这一段的时间，秒': 'Time the human pilot in the video took for this leg, s', '到现在为止比示范多花的时间，秒': 'Time lost to the demo so far, s',
    '目标环相对机头的方位，度，右为正。来自估计位置和地图': 'Bearing of the next ring from the nose, degrees, right positive. From the estimated position and the map', '估计位置到目标环，R': 'Estimated position to the next ring, R', '由看到的环大小换算的距离 0.768/r，R': 'Distance from the apparent ring size, 0.768/r, R',
    '规划器给出的到环时间，秒': 'Time to the ring given by the planner, s', '画面运动量，记录原值': 'Amount of picture motion, raw logged value', '处理这一轮时，画面已经是多久以前的，毫秒': 'Age of the video frame when this loop ran, ms', '和上一轮隔了多久，毫秒。超过 40 算慢': 'Time since the previous loop, ms. Above 40 is slow',
    '目标环高度减去当前高度，R': 'Height of the next ring minus current height, R', '当前高度减去升降正在跟的航线高度，R。正数是飞高了': 'Current height minus the height of the line being followed, R. Positive is too high',
    '连续：四个轴能推任意力度；全推：每个轴只有推满和松开': 'Analog: all four axes take any stick amount. Full: each axis is either full or released', '游戏里的计时，秒': 'In-game timer, s',

    // ---- 横截面、地图订正
    '横截面': 'Section', '地图订正': 'Map fixes', '方向 °': 'Dir °', '自动转': 'Auto', '段长 %': 'Len %', '高差 R': 'Ht R', '样本': 'N', '撞点': 'Hits',
    '比录像原图偏多少，已扣整体转角': 'Offset from the original video map, overall rotation removed', '程序认出方向记错后自动转了多少度（bent），各次相加': 'Degrees turned automatically after the program found a wrong direction (bent), summed',
    '没飞过，没有可比的': 'Not flown, nothing to compare', '起跑朝向 {0}°': 'Start {0}°', '整体转 {0}°': 'turned {0}°', '第 {0} 段（环 {1}）': 'Leg {0} (ring {1})', '方向比录像原图偏 {0}°（已扣整体转角）': 'Direction {0}° off the original map (overall rotation removed)',
    '段长 {0}%': 'Length {0}%', '高差 {0} R': 'height diff {0} R', '环 {0} 位置样本 {1}': 'Position samples for ring {0}: {1}',
    '正在算通道': 'Computing the corridor', '通道读不出来：{*0}': 'Could not load the corridor: {0}', '第 {0} 段没有示范线，没有通道': 'Leg {0} has no demo line, so no corridor', '沿路 {0} R': 'at {0} R',
    '无数据：这一段没有可用的飞行样本': 'No usable samples on this leg', '旧地图飞的圈，算不出偏移': 'Flown on an old map, no offset', '这一刻算不出偏移': 'No offset at this moment', '此处无数据（全段有 {0} 圈）': 'No data here ({0|lap} on the whole leg)',
    '前后 1.2 R：{0} 圈 {1} 个样本，碰 {2}': '±1.2 R: {0|lap}, {1|sample}, {2|hit}', '样本少': '(few)', '机 {0}': 'At {0}', '代价': 'Cost', '右 R': 'Right',
    '整段摊平': 'Whole leg', '代价表 {0}': 'cost grid {0}', '样本 {0} 圈，碰过 {1} 圈': '{0|lap}, {1} with hits', '照自己飞通的线': 'own proven line',
    '偏右 {0} R': 'Sideways {0} R', '规划代价 {0} 秒/R': 'Planner cost {0} s/R', '{0} 圈从这里干净过去': '{0|lap} passed here cleanly', '{0} 圈从这里干净过去，碰过 {1} 次': '{0|lap} passed here cleanly, {1|hit}', '无数据，代价只按离示范线远近估': 'No data: cost estimated only from the distance to the demo line',

    // ---- 曲线条
    '播放': 'Play', '暂停': 'Pause', '空格': 'Space', '每轮': 'Loop', '进/退': 'Fwd/back', '右/左转': 'Yaw R/L', '右/左移': 'Side R/L', '升/降': 'Up/down',
    '示范本身就是基准': 'The demo is the baseline', '飞完存盘后才算': 'Computed once the lap is saved', '当时的地图和现在对不上，算不了': 'Flown on an old map, cannot be computed',
    '红短线 疑似碰撞 {0}': 'Red ticks: suspected hits {0}', '灰线 示范': 'Gray: demo', '灰线 第 {0} 圈': 'Gray: lap {0}', '黄线 目标环高度': 'Yellow: ring height', '绿线 升降在跟的高度': 'Green: height followed', '操纵条越厚推得越多': 'Thicker input bar: more stick',
    '目标环 {0}': 'next ring {0}', '速度 {0} R/s': 'Speed {0} R/s', '高 {0} R': 'height {0} R', '航向 {0}°': 'Heading {0}°', '累计损失 {0} 秒': 'time lost {0} s',

    // ---- 右下各页
    '学习曲线': 'Learning curve', '逐段对比': 'Legs', '损失热图': 'Heatmap', '失败归类': 'Failures', '模拟对比': 'Simulation', '比示范': 'Vs demo', '比最好圈': 'Vs best lap',
    '实飞 − 示范，秒': 'Flown − demo, s', '地图大改': 'Map shift', '圈时 s': 'Lap s', '还没飞完过一圈，没有圈时': 'No finished lap yet', '到环': 'Ring', '近 5 圈中位到 {0} 环，之前 5 圈 {1}': 'Median ring: last 5 laps {0}, 5 before {1}',
    '白横线：两个断点之间各圈到环的中位数': 'White line: median ring reached between two breaks', '竖线：程序重启': 'Vertical line: program restart', '虚竖线：地图大改': 'Dashed line: map shift', '点：飞完的圈时，灰折线是当时的最好成绩': 'Dots: finished lap times; the gray line is the best so far',
    '程序重启：{0} → {1}': 'Program restart: {0} → {1}', '地图大改：{0} 段比下来，环到环的位移中位数变了 {1} R': 'Map shift: the median ring-to-ring offset changed by {1} R over {0|leg}', '每轮 中位 {0}': 'Loop median {0}', '95% {0} 毫秒': '95% {0} ms',
    '差 s': 'Diff s', '本圈': 'This', '对照': 'Ref', '疑碰': 'Hits?', '有手柄震动记录的圈按震动算；更早的圈按速度突降推断，误报多': 'Laps with controller rumble data use the rumble. Earlier laps are inferred from sudden speed drops, with many false alarms',
    '还没有完赛圈，改和示范比合计 {0} s': 'No finished lap yet, vs demo: total {0} s', '最好的第 {0} 圈是旧地图飞的，改和示范比合计 {1} s': 'Best lap {0} was flown on an old map, vs demo: total {1} s', '这就是最好的一圈，改和示范比合计 {0} s': 'This is the best lap, vs demo: total {0} s',
    '合计 {0} s': 'Total {0} s', '亏得最多的 5 段占亏掉的 {0}%': 'worst 5 legs: {0}% of the loss', '能比的 {0} 段合计': 'Total over {0} comparable legs',
    '飞完存盘后才能逐段比': 'Legs can be compared once the lap is saved', '选一圈飞行记录来比': 'Pick a flown lap to compare', '这一圈用的地图和现在差 {0} R，环号对不上，不能逐段比': 'This lap used a map {0} R off the current one, so legs cannot be compared', '这一圈没有飞完的段': 'This lap has no finished legs',
    '这一圈 {0}': 'This lap {0}', '第 {0} 圈 {1}': 'Lap {0}: {1}', '差 {0} 秒': 'diff {0} s', '疑似碰撞 {0} 次（刚撞过之后误报多）': 'Suspected hits: {0} (many false alarms right after a hit)', '点一下跳到这段': 'Click to jump to this leg',
    '中位': 'Med.', '各圈损失中位数 {0} 秒': 'Median loss over laps {0} s', '第 {0} 圈 第 {1} 段': 'Lap {0}, leg {1}', '当时的地图和现在差 {0} R，不能逐段比': 'The map was {0} R off the current one, legs cannot be compared', '没飞到': 'Not reached', '这一段没飞完': 'Leg not finished', '实飞 {0}': 'Flown {0}', '损失 {0} 秒': 'loss {0} s',

    // ---- 失败归类
    '线选错': 'Wrong line', '上一段带偏': 'Carried over', '没跟住·左右': 'Drift, side', '没跟住·高度': 'Drift, height', '没撞': 'No hit', '带偏': 'Carried', '偏左右': 'Side', '偏高度': 'Height',
    '在线上撞（线选错）': 'Hit while on the line (wrong line)', '开段就偏（上一段带偏）': 'Off from the start of the leg (carried over)', '中途偏·左右（没跟住线）': 'Drifted sideways mid-leg (did not hold the line)', '中途偏·高度（没跟住线）': 'Drifted in height mid-leg (did not hold the line)',
    '服务还是旧版本，重启 viz/server.py 之后才有': 'The server is an old version. Restart viz/server.py to get this', '取不到：{*0}': 'Could not load: {0}', '有的圈算不了：{*0}': 'Some laps failed: {0}', '后台在算，还差 {0} 圈': 'Computing, {0|lap} to go',
    '圈 {0} 快照 {1}': 'Lap {0}, snapshot {1}', '圈 {0} 无快照，按当前档案': 'Lap {0}, no snapshot, using the current profile', '快照：飞这一圈之前最后保存的那份档案（data/keep）': 'Snapshot: the last profile saved before this lap was flown (data/keep)', '最近几圈都算不了': 'None of the recent laps could be computed',
    '本圈次': 'This lap', '亏 s': 'Lost s', '近{0} 次': 'Last {0}', '亏/圈': 'Lost/lap', '这一圈还没算好': 'This lap has not been computed yet', '记录太短或和地图对不上': 'Log too short, or it does not match the map', '未完': 'DNF', '类': 'Type', '左右': 'L/R', '高': 'Ht',
    '比最近几圈里这一段较快的用时（25% 分位）多花的秒': 'Seconds over a fast time for this leg in recent laps (25th percentile)', '撞的那一刻离当时选的线：左右，右为正': 'Offset from the chosen line at the moment of the hit: sideways, right positive', '撞的那一刻离当时选的线：高差': 'Offset from the chosen line at the moment of the hit: height',
    '第一次撞在进段 {0} R，这段共撞 {1} 次': 'First hit {0} R into the leg, {1|hit} on this leg', '离选的线 左右 {0}': 'Off the chosen line: sideways {0}', '这一段没飞完，不计秒数': 'Leg not finished, no time counted', '用时 {0} 秒，比基准 {1}': 'Took {0} s, {1} vs baseline', '点一下定位到图上': 'Click to find it on the map',
    '快照 {0}': 'snapshot {0}', '按当前档案': 'using the current profile', '亏 {0} 秒': 'lost {0} s',

    // ---- 模拟对比
    '真机 近{0}圈': 'Real, last {0|lap}', '真机': 'Real', '模拟 {*0}': 'Sim {0}', '未命名': 'unnamed', '来源': 'Source', '用时 s': 'Time s', '撞/圈': 'Hits/lap', '只算飞完的圈，中位数': 'Finished laps only, median', '到第几环，中位数': 'Ring reached, median',
    '每圈撞击次数，平均': 'Hits per lap, mean', '模拟和真机的判法不同，只看趋势': 'The simulator and the real game detect hits differently, so only compare trends', '模拟数据 {0} 更新，撞击判法和真机不同': 'Simulation data from {0}; hits are detected differently from the real game', '还没有模拟数据': 'No simulation data yet', '真机撞数在算，还差 {0} 圈': 'Counting real hits, {0|lap} to go',

    // ---- 总览
    '总览读不出来：{*0}': 'Could not load the overview: {0}', '最远 {0}': 'Reached {0}', '最远到第几环': 'Furthest ring reached', '达标 {0}': 'Made par {0}', '只飞完 {0}': 'Finished over par {0}', '飞过没过 {0}': 'Flown, not passed {0}', '没飞过 {0}': 'Not flown {0}',
    '正在读飞行记录 {0}': 'Reading flight logs {0}', '共 {0} 圈，在飞 {1} 小时': '{0|lap}, {1} h in the air',
    '照最近的速度还要多久': 'Time left at the recent pace', '窗口': 'Window', '窗口里过了几场': 'Races passed in the window', '过了': 'Passed', '窗口里飞了几圈': 'Laps flown in the window', '真正在飞的时间占窗口的比例': 'Share of the window spent flying', '在飞': 'In air',
    '剩下的场数 ÷ 窗口里每小时过的场数': 'Races left ÷ races passed per hour in the window', '还要': 'Left', '最近 {0} 小时': 'Last {0} h', '全程 {*0}': 'All {0}', '还在读': 'Loading', '样本不够': 'Too few', '跑完了': 'All done',
    '过了 {0} 场，剩 {1} 场（第 3 场飞完就算过）': '{0|race} passed, {1} left (finishing is enough for race 3)', '还要 = 剩下场数 ÷ 窗口里每小时过的场数；窗口按真实时间算，换地点、停机、改程序都在内': 'Left = races left ÷ races passed per hour in the window. Windows are wall-clock time, including travel, stops and code changes',
    '小字是 80% 区间，只算次数少带来的误差，没算后面的场更难或更容易': 'Small print is the 80% interval. It covers only the error from small counts, not later races being harder or easier', '窗口里过不到 3 场的不推': 'No estimate for windows with fewer than 3 passes', '已过的 {0} 场，每场中位 {1} 圈、在飞 {2} 分': 'Median over the {0|race} passed: {1|lap} and {2} min in the air',
    '处理快慢': 'Processing speed', '每轮中位': 'Loop med.', '每轮 95%': 'Loop 95%', '两轮处理之间隔多久（记录第 1 列的差分），一圈的中位数': 'Time between two loops (difference of log column 1), median of the lap', '一圈里最慢的 5% 从多少起': 'Where the slowest 5% of the lap begins', '画面到手时已经过了多久，一圈的中位数': 'Age of the video frame when it arrives, median of the lap',
    '最近一圈': 'Latest lap', '{*0} {1} 圈 {2}': '{0} {1} lap {2}', '最近 {0} 圈中位': 'Median, last {0|lap}', '再往前 {0} 圈中位': 'Median, {0|lap} before', '还没有可以统计的圈': 'No laps to measure yet',
    '中位超过 {0} 毫秒算慢（红）；最近 {1} 圈里有 {2} 圈': 'A median above {0} ms is slow (red): {2} of the last {1|lap}', '真机不把每轮耗时写进 live.json，所以只能等一圈存盘后才知道': 'Loop time is not written to live.json, so it is only known once a lap is saved',
    '时间轴': 'Timeline', '柱高 最远到环': 'Bar: furthest ring', '绿 达标': 'Green: made par', '橙 飞完': 'Orange: finished', '红帽 坠毁或卡住': 'Red cap: crashed or stuck', '短竖线 程序启动': 'Tick: program start', '点柱子看那一圈': 'Click a bar to open the lap',
    '最远到环': 'Furthest', '每轮毫秒': 'Loop ms', '最近 {0} 小时没有飞行记录': 'No flights in the last {0} h', '{0} 程序启动': '{0} program start', '最远 {0} 环': 'Reached ring {0}', '无文字记录': 'no text record', '{0} 秒（{1}）': '{0} s ({1})', '画面滞后 {0} 毫秒': 'video lag {0} ms',

    // ---- 按键表
    '播放 / 暂停': 'Play / pause', '环绕 / 尾随 / 俯视 / 侧视': 'Orbit / chase / top / side', '退 / 进 1 秒（Shift 0.1 秒）': 'Back / forward 1 s (Shift: 0.1 s)', '显示最近几圈轨迹': 'Show paths of recent laps', '上一环 / 下一环': 'Previous / next ring', '对照：示范 / 最快完赛圈 / 无': 'Compare with: demo / fastest finished lap / none',
    '上一圈 / 下一圈': 'Previous / next lap', '叠加录像原图': 'Overlay the original video map', '上一场 / 下一场': 'Previous / next race', '高度放大 1 / 2 / 4 倍': 'Height scale 1 / 2 / 4', '放慢 / 加快': 'Slower / faster', '视角自转': 'Spin the view', '实机画面开关': 'Live video on / off',
    '通道和危险区：近段 / 全程 / 关': 'Corridor and risky spots: near / all / off', '横截面 / 地图订正': 'Section / map fixes', '障碍物（录像视差还原）': 'Obstacles (from video parallax)', '学习曲线 / 逐段对比 / 损失热图 / 失败归类 / 模拟对比': 'Learning curve / legs / heatmap / failures / simulation',
    '取消选中的段': 'Clear the selected leg', '视角复位': 'Reset the view', '开关本表': 'Show or hide this table',
    '左键拖动转视角，右键拖动平移，滚轮缩放，点环跳到飞向它的那一刻': 'Drag with the left button to rotate, right button to pan, wheel to zoom. Click a ring to jump to the moment the drone heads for it', '曲线图上拖动可以找时刻，热图点格子跳到那一圈那一段': 'Drag on the curves to scrub through time. Click a heatmap cell to jump to that lap and leg',
    '轨迹以当时的目标环为准挪到学过的地图上，换环时会有小跳': 'Paths are moved onto the learned map relative to the ring being flown to, so they jump slightly when the ring changes', '环的朝向按示范线推算': 'Ring orientation is inferred from the demo line', '远处的环放大到看得见': 'Distant rings are enlarged so they stay visible',
    '学习曲线：白横线是两个断点之间各圈到环的中位数；细竖线是程序重启（两圈的结果写在不同的日志里）；虚竖线是地图大改（环到环的位移中位数一下变了 1 R 以上，平时每圈只动 0.1～0.3 R）': 'Learning curve: white lines are the median ring reached between two breaks. Thin vertical lines are program restarts (two laps recorded in different logs). Dashed lines are map shifts (the median ring-to-ring offset changed by more than 1 R at once; normally it moves 0.1–0.3 R per lap)',
    '每轮毫秒是两轮处理之间的间隔': 'Loop ms is the time between two processing loops', '疑似碰撞用飞行程序自己的判断，刚撞过之后误报不少': 'Suspected hits use the flight program’s own test, which gives a fair number of false alarms right after a hit',
    '失败归类：每段只看第一次撞的那一刻，离飞这一圈之前那份档案里选的线多远': 'Failures: only the first hit on each leg counts, by its distance from the line chosen in the profile saved before the lap', '左右 .45、高 .4 以内算在线上撞（线选错）；否则进这段不到 4 R 算上一段带偏；再往后按左右或高度算没跟住': 'Within .45 sideways and .4 in height it is a hit on the line (wrong line). Otherwise, less than 4 R into the leg it was carried over from the leg before. Later than that it is drift, sideways or in height',
    '撞点由整圈平滑后判断，和图上红圈的疑似碰撞不是同一套': 'These hits are found after smoothing the whole lap, not by the same test as the red circles (suspected hits) in the view',
    '通道带的颜色是规划器用的代价表：每前进 1 R 比最好走的那条线多付几秒，按飞过的轨迹推算，不是障碍物实测': 'The corridor colors show the planner’s cost table: extra seconds per 1 R forward compared with the easiest line, inferred from flown paths, not measured obstacles', '灰斜线是没有样本的地方，规划器只按离示范线远近估': 'Gray hatching has no samples; there the planner only uses the distance to the demo line',
    '处处都碰过的地方，减掉最好走的线后代价也会接近 0，要连着红叉一起看': 'Where every line has been hit, the cost relative to the easiest line is also near 0, so read it together with the red crosses', '“照自己飞通的线”的段，离那条线 0.3 R 以外就加代价，飞过没碰的地方也会偏红': 'On legs marked “own proven line”, cost rises more than 0.3 R from that line, so clean areas can look red too',

    // ---- 服务器报的错
    '没有这份数据': 'No such data', '只给本机用': 'Local access only', '还没有画面': 'No picture yet', '没找到 chiaki 窗口': 'chiaki window not found', 'chiaki 窗口最小化了': 'The chiaki window is minimized', '收不到画面': 'No frames received', '记录不完整': 'Incomplete log', '计算进程退出了': 'The worker process exited',
    '计划线没算出来：{*0}': 'The planned line could not be computed: {0}', '没有输出': 'no output', '飞行程序的动力学改过，页面里的快速算法和它差 {0}，不显示': 'The flight program’s dynamics changed and the fast version here is off by {0}, so nothing is shown',

    // ---- 飞行程序写的运行日志
    '第 {0} 次：{*1}，穿过 {2} 环 / 标准 {3}': 'Try {0}: {1}, {2|ring} / par {3}', '第 {0} 次：{*1}，穿过 {2} 环，用时 {3} / 标准 {4}': 'Try {0}: {1}, {2|ring}, time {3} / par {4}', '[{*0}] 第 {1} 场 {2}（标准 {3}）': '[{0}] Race {1} {2} (par {3})',
    '冲分：轻推 {0} 段 / 共 {1} 段，估计整圈 {2} 秒': 'Time attack: gentle on {0} of {1|leg}, estimated lap {2} s', '练习：轻推 {0} 段 / 共 {1} 段，估计整圈 {2} 秒': 'Practice: gentle on {0} of {1|leg}, estimated lap {2} s', '探路：轻推 {0} 段 / 共 {1} 段，估计整圈 {2} 秒': 'Scouting: gentle on {0} of {1|leg}, estimated lap {2} s',
    '手柄震动：过环 {0} 次，程序数了 {1} 次；撞 {2} 次，其中重撞 {3} 次；撞后重推位置 {4} 次': 'Rumble: {0|ring}, program counted {1}; {2|hit}, {3} hard; position re-estimated after a hit {4}×', '手柄震动：过环 {0} 次，程序数了 {1} 次；撞 {2} 次，其中重撞 {3} 次': 'Rumble: {0|ring}, program counted {1}; {2|hit}, {3} hard', '提示音：最近 {0} 次过环对上 {1} 次': 'Chime: matched {1} of the last {0|ring}',
    '高低要让开的段：{*0}': 'Legs to clear in height: {0}', '更高': 'higher', '更低': 'lower', '立墙的段：{*0}': 'Legs with walls: {0}', '{0} 处右 {1}': '{0|spot}, right {1}', '{0} 处左 {1}': '{0|spot}, left {1}', '界外撞 {0} 界内 {1}': 'hits outside {0}, inside {1}',
    '{0} 秒：第 {1} 环被挡住还在连撞，倒回 {2} 秒前看得见它的地方': '{0} s: ring {1} blocked and still hitting, going back to where it was visible {2} s ago', '{0} 秒：第 {1} 环看得见却几秒没靠近，换路翻过去（第 {2} 次）': '{0} s: ring {1} in sight but no closer for seconds, trying another way over (attempt {2})',
    '地图方向记错了，按最近几圈实测改正：{*0}': 'Map direction was wrong, corrected from recent laps: {0}', '第 {0} 段转 {1} 度': 'leg {0} by {1}°', '第 {0} 段照示范线飞几乎圈圈撞，换成自己没撞过的那条路试几圈': 'Leg {0} hits almost every lap on the demo line, trying a line that has not hit', '第 {0} 段换的路确实少撞，留下': 'Leg {0}: the new line hits less, kept', '第 {0} 段换的路没有更好，换回示范线': 'Leg {0}: the new line is no better, back to the demo line',
    '方位条已校准：{0}': 'Compass strip calibrated: {0}', '地图里的第 {0} 个环其实不存在，已删掉': 'Ring {0} in the map does not exist, removed', '录像地图和实际对不上（漏了第一个环，或起跑方向记错），已改好，重新开始': 'The video map did not match (first ring missing, or wrong start direction). Fixed, starting again', '按手柄震动核对：第 {0} 环起多数了一个，后面的不拿来学': 'Rumble check: one ring too many counted from ring {0}, the rest is not learned from',
    '这一圈的数据已存好，换新程序接着飞': 'Lap data saved, restarting with the new program', '二十来圈了还是老出错，也不见少：多半是地图有错，先放一放': 'Still failing after some twenty laps with no improvement: the map is probably wrong, leaving it for now', '最近几圈明显比第 {0} 圈那会儿差：退回那时学到的，重新来': 'Recent laps are clearly worse than around lap {0}: going back to what was learned then',
    '撞毁：第 {0} 段，比画面断掉早 {1} 秒': 'Crashed on leg {0}, {1} s before the picture cut', '沉到水里：第 {0} 段，比画面断掉早 {1} 秒，下一圈这里飞高一点': 'Into the water on leg {0}, {1} s before the picture cut, flying higher here next lap', '坠毁时刻没认出来：{*0}': 'Crash moment not found: {0}',
    '没能找撞的边界：{*0}': 'Could not find the hit boundary: {0}', '没能提前算好要飞的线：{*0}': 'Could not precompute the line: {0}', '结果没记成：{*0}': 'Result not saved: {0}', '计划没记成：{*0}': 'Plan not saved: {0}', '没等到倒计时，再按一次重试键': 'No countdown, pressing retry again',
    '画面停住十几秒，多半是串流断了：这一圈不算，也不记成绩': 'Picture frozen for over ten seconds, the stream probably dropped. This lap does not count', '画面上的标准时间对应第 {0} 场，不是第 {1} 场，请用 --race {2} 重新启动': 'The par time on screen belongs to race {0}, not race {1}. Restart with --race {2}',
    '比赛已经在进行，长按 □ 从头开始': 'Race already running, holding □ to restart it', '重试不了，长按 ○ 退回选场页重新进': 'Cannot retry, holding ○ to go back to race select', '试了 {0} 次还没过，先停下': 'Not passed after {0} tries, stopping', '再运行一次会接着学': 'Run it again to keep learning', '正在飞的是别的场，长按 ○ 退回选场页': 'A different race is running, holding ○ to go back to race select',
    '正在倒计时的是上一场，等开跑后退回选场页': 'The countdown is for the previous race, going back to race select once it starts', '{0} 没有反应，再按一次': 'No response to {0}, pressing again', '没能自动退出结算页，请手动按 ○': 'Could not leave the results page, please press ○', '实际开始的是第 {0} 场': 'race {0} started instead', '{*0}，就先飞这一场': '{0}, flying it first', '{*0}，退回选场页重新选': '{0}, going back to race select',
    '光标移不到第 {0} 场，多半还没解锁（要先通过前一场）': 'Cannot move the cursor to race {0}, probably still locked (pass the previous race first)', '试了 10 步还没进入第 {0} 场': 'Could not enter race {0} after 10 steps', '长按 ○ 没能退出比赛': 'Holding ○ did not leave the race', '没能在结算页按 {0}': 'Could not press {0} on the results page', '长按 □ 没能重开': 'Holding □ did not restart',
    '画面上的标准时间 {0} 秒不属于【{*1}】，地点是不是选错了？': 'The par time on screen, {0} s, does not belong to {1}. Wrong location?', '选场页上的标准时间 {0} 秒不属于【{*1}】，地点是不是选错了？': 'The par time on race select, {0} s, does not belong to {1}. Wrong location?', '串流画面 {0} 秒没有更新，请检查网络和 chiaki': 'No new picture for {0} s, check the network and chiaki',
    '移动光标后离开了选场页': 'Left race select after moving the cursor', '在选场页按 ✕ 没有反应': 'No response to ✕ on race select', '按 {0} 没有反应': 'No response to {0}', '结算页上没有 {0}，没法开始第 {1} 场，请手动选好这一场再启动': 'No {0} on the results page, cannot start race {1}. Select it by hand and run again', '想飞第 {0} 场，{*1}，请手动选好再启动': 'Wanted race {0}, but {1}. Select it by hand and run again',
    '已经付过一次费，又回到付费提示，不再付第二次': 'Already paid once and the payment prompt came back, not paying twice', '认不出现在的画面，请停在选场页、结算页或倒计时再启动': 'Screen not recognized. Start from race select, the results page or the countdown',
    '当前画面：{*0}，截图：{1}': 'Screen: {0}, screenshot: {1}', '截图：{0}': 'Screenshot: {0}', '画面上的字：{*0}': 'Text on screen: {0}', '光标经过：{*0}': 'Cursor passed: {0}', '倒计时': 'countdown', '比赛中': 'racing', '选场页': 'race select', '结算页': 'results', '付费提示': 'payment prompt', '黑屏': 'black', '灰屏': 'gray', '没有按键提示': 'no button prompts', '认不出': 'unknown',
    '去【{*0}】': 'Going to {0}', '到了，选场页已打开': 'Arrived, race select is open', '没去成【{*0}】：{*1}': 'Did not get to {0}: {1}', '【{*0}】先放一放，去下一个地点': 'Leaving {0} for now, on to the next location', '坐渡轮': 'Taking the ferry', '先坐渡轮离开岛': 'Taking the ferry off the island first', '没赶上车，先走到马路边再叫': 'Missed the car, walking to the road and calling again', '这里叫不到车，走开一段再试': 'No car available here, walking away a bit and trying again',
    '报名点像是关着，从自动存档重进一次': 'The sign-up point looks closed, reloading the autosave', '没走到确认加载那一步，退出菜单': 'Did not reach the load confirmation, leaving the menu', '没走到车旁边': 'Did not reach the car', '没走到面包车侧门': 'Did not reach the van side door', '没有进入选场页': 'Race select did not open', '退不出赛场': 'Could not leave the venue', '叫车按钮按不动': 'The call button does not respond',
    '活动列表里没有找到“顶趣无人机”': 'Top Fun Drones not found in the activity list', '列表里没有【{*0}】': '{0} is not in the list', '车上没有出现“跳过行驶过程”': 'No skip prompt appeared in the car', '手机里没有打开“坐我行”': 'The ride app did not open on the phone', '选了地点，却没出来叫车页': 'Location picked, but the ride page did not open', '行程页上的目的地不对': 'Wrong destination on the ride page', '车费不对劲：{*0}': 'Odd fare: {0}',
    '渡轮一直没有到岸': 'The ferry never arrived', '认不出方向，没敢接着走（{*0}）': 'Lost direction, stopped walking ({0})', '走到了码头，但没看到渡轮的提示': 'Reached the dock, but no ferry prompt', '按了渡轮，提示还在，没有再按': 'Pressed for the ferry, prompt still there, not pressing again',
    '第 {0} 场过了，已记录': 'Race {0} passed, recorded', '第 {0} 场通过，已记录': 'Race {0} passed, recorded', '达标 {0} 场，只飞完 {1} 场，共 {2} 场': '{0} made par, {1} finished over par, {2} in total', '第 {0} 轮飞完': 'Round {0} done', '开始：{*0}，要飞第 {*1} 场': 'Starting: {0}, race {1}', '{*0}、{*1}': '{0}, {1}', '按 F8 停止': 'Press F8 to stop',
    '虚拟手柄用不了（{*0}），改用键盘': 'Virtual controller not available ({0}), using the keyboard', '键盘没有在真机上验收过，成绩可能差一些': 'The keyboard has not been validated on the real game and may be slower', '这些场次都已经通过了，想重飞请加 --redo': 'These races are already passed. Add --redo to fly them again', '这个地点飞完了，请去下一个地点': 'This location is done, go to the next one', '完成': 'Done', '已停下': 'Stopped', '已停止，按键已全部松开': 'Stopped, all keys released', '停下了：{*0}': 'Stopped: {0}',
    '没找到 {0} 的可见窗口，请先打开 chiaki-ng 并连上 PS5': 'No visible window of {0}. Open chiaki-ng and connect to the PS5 first', '串流窗口太小或被最小化了': 'The stream window is too small or minimized', '抓屏失败': 'Screen capture failed', '抓取串流画面失败：{*0}': 'Capturing the stream failed: {0}', '收不到串流画面，窗口是不是最小化了？': 'No stream picture. Is the window minimized?',
    '没有声音数据': 'no audio data', '没找到 {0}': '{0} not found', '收不到手柄震动：{*0}': 'No controller rumble: {0}', 'Windows 没有装中文文字识别（设置 → 时间和语言 → 语言 → 中文 → 光学字符识别）': 'Chinese OCR is not installed in Windows (Settings → Time & language → Language → Chinese → Optical character recognition)',
  };

  const CJK = /[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]/, exact = new Map(), rules = [];
  for (const [zh, e] of Object.entries(DICT)) {
    if (!/\{\*?\d\}/.test(zh)) { exact.set(zh, e); continue; }
    const lit = zh.split(/\{\*?\d\}/), n = [];
    const re = zh.replace(/[.*+?^$()[\]\\|]/g, '\\$&').replace(/\{(\\\*)?(\d)\}/g, (_, any) => { n.push(!!any); return any ? '(.+?)' : '([^\\u3000-\\u303f\\u3400-\\u9fff\\uff00-\\uffef]+?)'; });
    rules.push({re: new RegExp('^' + re + '$'), en: e, any: n, key: lit.reduce((a, b) => b.length > a.length ? b : a), han: /[\u3400-\u9fff]/.test(lit.join('')), size: lit.join('').length});
  }
  rules.sort((a, b) => b.size - a.size);               // 字面越长越具体，先试

  const fill = (r, a) => r.en.replace(/\{(\d)(?:\|([^}]+))?\}/g, (_, i, noun) => noun ? `${a[i]} ${noun}${a[i] === '1' ? '' : 's'}` : a[i]);
  const hint = new Map(), shape = s => s.replace(/[\d.]+/g, '#');
  const SPLIT = [[/。/, '. '], [/；/, '; '], [/(?<=）)，/, ', '], [/，/, ', '], [/：/, ': '], [/ \/ /, ' / ']];
  function use(r, q, sub) {                            // 套一条模板；有一截翻不出来就算没配上
    const m = q.includes(r.key) && r.re.exec(q);
    if (!m) return null;
    const a = m.slice(1).map((x, i) => r.any[i] ? sub(x) : x);
    return a.includes(null) ? null : fill(r, a);
  }
  function strict(s) {                                 // 翻一小段，翻不全就返回 null
    if (!CJK.test(s)) return s;
    const q = s.trim(), h = shape(q), known = hint.get(h);
    let v = exact.has(q) ? exact.get(q) : known ? use(known, q, strict) : null;
    if (v === null) for (const r of rules) if ((v = use(r, q, strict)) !== null) { if (hint.size > 2000) hint.clear(); hint.set(h, r); break; }
    if (v === null) for (const [cut, glue] of SPLIT) {
      const p = q.split(cut);
      if (p.length < 2) continue;
      const w = p.map(strict);
      if (!w.includes(null)) { v = w.join(glue).trimEnd(); break; }
    }
    return v === null ? null : s.replace(q, () => v);
  }
  function loose(s) {                                  // 翻不全时（比如夹着别处来的中文）能翻多少翻多少，一点都翻不出就原样
    const v = strict(s);
    if (v !== null) return v;
    for (const r of rules) if (r.han) { const w = use(r, s.trim(), loose); if (w !== null) return w; }
    for (const [cut, glue] of SPLIT) { const p = s.split(cut), w = p.length > 1 ? p.map(loose) : p; if (w.some((x, i) => x !== p[i])) return w.join(glue).trimEnd(); }
    return s;
  }
  const memo = new Map();
  function t(s) {
    if (typeof s !== 'string' || !CJK.test(s)) return s;
    let v = memo.get(s);
    if (v === undefined) {
      v = s.split(/([\n\u3000]+)/).map(x => x[0] === '\n' ? x : x[0] === '\u3000' ? '\u2003' : loose(x)).join('').replace(/^\u2003+/, '');
      if (s.length >= 400 && CJK.test(v)) v = v.replace(/[,;(][^,;(]*$/, ' …');      // 运行日志只留前 400 字，最后半句认不出来
      if (memo.size > 4000) memo.clear();
      memo.set(s, v);
    }
    return v;
  }

  // ---------------- 网页：插进来的文字和属性在画出来之前就换掉
  const ATTR = ['title', 'aria-label', 'placeholder', 'label'];
  const skip = n => n && n.closest('[translate=no]');
  function text(n) {
    if (!CJK.test(n.data)) return;
    const p = n.parentElement;
    if (skip(p)) return;
    const v = p && p.dataset.en || t(n.data);
    if (v !== n.data) n.data = v;
  }
  function attrs(e) { for (const a of ATTR) { const s = e.getAttribute(a); if (s && CJK.test(s) && !skip(e)) { const v = t(s); if (v !== s) e.setAttribute(a, v); } } }
  function walk(root) {
    if (root.nodeType === 3) return text(root);
    if (root.nodeType !== 1) return;
    attrs(root);
    const w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) n.nodeType === 3 ? text(n) : attrs(n);
  }
  document.documentElement.lang = 'en';
  walk(document.documentElement);
  const mo = new MutationObserver(list => {
    for (const m of list) m.type === 'childList' ? m.addedNodes.forEach(walk) : m.type === 'attributes' ? attrs(m.target) : text(m.target);
    mo.takeRecords();                                  // 自己改的不用再看一遍
  });
  mo.observe(document.documentElement, {subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTR});

  // ---------------- 画布
  const G = CanvasRenderingContext2D.prototype, {fillText, measureText} = G;
  G.fillText = function (s, ...a) { return fillText.call(this, t(s), ...a); };
  G.measureText = function (s) { return measureText.call(this, t(s)); };
  return {en, t};
})();
