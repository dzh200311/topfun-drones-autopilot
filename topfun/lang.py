"""屏幕输出的中英对照。程序内部一律用中文（状态要比较、菜单要认中文字、别的脚本要读中文输出），只在打印那一刻翻成英文。

    setup()          选语言：参数 > 环境变量 TOPFUN_LANG > Windows 显示语言（中文 → 中文，其余 → 英文）
    say(...)         代替 print；中文时原样打印
    tr(text)         翻译一句；中文时、对照表里没有时，原样返回
新加一句会打印出来的话，就在 TABLE 里补一行，tests/test_lang.py 会查有没有漏。
"""
from __future__ import annotations

import os
import re
from functools import lru_cache

from .courses import EN, SITES

GAME = " Automatic travel needs the game language set to Simplified Chinese, because it reads menu text by OCR."
RACE = " If the game is not in Simplified Chinese, switch the language and try again."

# 占位符：{} 随便什么，里面是中文就接着翻；{n} 数字；{l} 用“、”隔开的数字；{s} 地点名；{r} 原样照抄。英文那边按顺序填，也可以写 {0} {1} 换位置
TABLE = {
    # ---- viz/server.py ----
    "顶趣无人机遥测台": "Top Fun Drones dashboard",
    "真机文本日志所在文件夹；没有也能用": "folder with saved console logs; optional",
    "项目目录，默认是 viz 的上一级": "project folder, by default the one above viz",
    "实时状态文件，默认 data/live.json": "live status file, data/live.json by default",
    "量出来的障碍物所在文件夹，默认 data/obstacles，可以没有": "folder with measured obstacles, data/obstacles by default; optional",
    "模拟圈结果所在文件夹，默认 data/sim，可以没有": "folder with simulated laps, data/sim by default; optional",
    "启动后打开浏览器": "open the browser after starting",
    "命令行提示的语言：zh 中文，en 英文（网页的语言在网页右上角切换）": "language of the console text, zh or en (the page has its own switch at the top right)",
    "遥测台 {r}   进程 {n}   Ctrl+C 退出": "Dashboard {}   process {}   Ctrl+C to quit",
    "没找到文本日志文件夹，圈次只显示飞行记录里有的内容；用 --logs 指定": "No console log folder found, so laps only show what is in the flight records. Use --logs to set one",
    # ---- run.py：命令行 ----
    "GTA6 顶趣无人机自动驾驶，按 F8 随时停止": "Autopilot for the GTA6 Top Fun Drones races. Press F8 to stop at any time." + GAME,
    "地点中文名或英文代号，不写就会问": 'site name or id, for example "Vice Beach" or vicebeach; asks if left out',
    "从现在这个地点开始，自动坐车走遍 14 个地点（会花游戏里的车费和首次报名费）":
        "start at this site, then travel to all 14 sites automatically (spends in-game money on rides and first-time entry fees)",
    "先自动坐车去这个地点再飞": "take a ride to this site first, then fly",
    "只飞第几场": "fly only this race",
    "每场最多飞几次（默认 15）": "most tries per race (default 15)",
    "已通过的也重飞": "fly races again even if already passed",
    "第 3 场也要达标（默认飞完就算过）": "race 3 must beat the par time too (by default finishing is enough)",
    "已经在倒计时里，跳过选场": "the countdown is already running, skip race selection",
    "显示 42 场的进度": "show progress for all 42 races",
    "只认一下当前画面并存图，不按任何键": "only recognise the current screen and save a picture, press nothing",
    "输出语言：zh 中文，en 英文（默认看 TOPFUN_LANG，再看 Windows 显示语言）":
        "output language (default: TOPFUN_LANG, then the Windows display language)",
    "data/progress.json 读不出来，请改名或删掉它再运行": "Cannot read data/progress.json. Rename or delete it, then run again.",
    # ---- run.py：进度 ----
    "达标 {n} 场，只飞完 {n} 场，共 {n} 场": "Beat par: {}, finished only: {}, total races: {}",
    "{s}（{r}）": "{} ({})",
    "  √ {n}. {r} 标准 {r}  {r}": "  * {}. {} par {}  {}",
    "    {n}. {r} 标准 {r}  {r}": "    {}. {} par {}  {}",
    "最好 {n}s": "best {}s",
    "飞完，未达标": "finished, par not beaten",
    "已达标": "par beaten",
    "飞过 {n} 次": "tries so far: {}",
    "未飞": "not flown",
    # ---- run.py：开始与结束 ----
    "虚拟手柄用不了（{}），改用键盘。键盘没有在真机上验收过，成绩可能差一些":
        "The virtual gamepad does not work ({}), using the keyboard instead. The keyboard has not been fully tested on a real console, so times may be worse.",
    "没有找到地点“{r}”": 'No site called "{}".',
    "地点：{r}": "Sites: {}",
    "{s}({r})": "{} ({})",
    "现在在哪个地点？": "Which site are you at? ",
    "当前画面：{}，按键提示：{r}，标准时间：{r}，截图：{r}": "Screen: {}, button prompts: {}, par time: {}, screenshot: {}",
    "这些场次都已经通过了，想重飞请加 --redo": "These races are already passed. Add --redo to fly them again.",
    "开始：{s}，要飞第 {l} 场。按 F8 停止": "Starting at {}, race {}. Press F8 to stop.",
    "第 {n} 场通过，已记录": "Race {} passed and saved.",
    "第 {n} 场过了，已记录。{}": "Race {} passed and saved. {}",
    "没去成【{s}】：{}": "Could not get to {}: {}",
    "【{s}】先放一放，去下一个地点": "Leaving {} for later, going to the next site.",
    "第 {n} 轮飞完": "Round {} done.",
    "这个地点飞完了，请去下一个地点": "This site is done. Go to the next one.",
    "完成": "Done.",
    "已停下": "Stopped.",
    "\n已停止，按键已全部松开": "\nStopped. All buttons are released.",
    "停下了：{}": "Stopped: {}",
    # ---- 画面和按键的名字 ----
    "倒计时": "countdown", "比赛中": "racing", "选场页": "race selection", "结算页": "results", "付费提示": "payment prompt",
    "黑屏": "black screen", "灰屏": "grey screen", "没有按键提示": "no button prompts", "认不出": "not recognised",
    "✕": "Cross", "○": "Circle", "□": "Square", "△": "Triangle",
    # ---- 选场和菜单 ----
    "[{s}] 第 {n} 场 {r}（标准 {r}）": "[{}] Race {}: {} (par {})",
    "实际开始的是第 {n} 场": "race {} started instead",
    "画面上的标准时间 {r} 秒不属于【{s}】，地点是不是选错了？": "The par time on screen ({} s) does not belong to {}. Is this the right site?" + RACE,
    "选场页上的标准时间 {r} 秒不属于【{s}】，地点是不是选错了？":
        "The par time on the race selection screen ({} s) does not belong to {}. Is this the right site?" + RACE,
    "串流画面 {n} 秒没有更新，请检查网络和 chiaki": "The stream has not updated for {} seconds. Check the network and chiaki.",
    "{}\n  当前画面：{}，截图：{r}": "{}\n  Screen: {}, screenshot: {}",
    "  {} 没有反应，再按一次": "  {} did nothing, pressing it again",
    "长按 ○ 没能退出比赛": "Holding Circle did not leave the race.",
    "移动光标后离开了选场页": "Moving the cursor left the race selection screen.",
    "光标移不到第 {n} 场，多半还没解锁（要先通过前一场）": "The cursor cannot reach race {}. It is probably still locked (pass the race before it first).",
    "  正在倒计时的是上一场，等开跑后退回选场页": "  The countdown is for the previous race. Going back to race selection once it starts.",
    "  正在飞的是别的场，长按 ○ 退回选场页": "  A different race is running. Holding Circle to go back to race selection.",
    "  比赛已经在进行，长按 □ 从头开始": "  The race is already running. Holding Square to restart it.",
    "长按 □ 没能重开": "Holding Square did not restart the race.",
    "  重试不了，长按 ○ 退回选场页重新进": "  Cannot retry. Holding Circle to go back to race selection and enter again.",
    "在选场页按 ✕ 没有反应": "Pressing Cross on the race selection screen did nothing.",
    "结算页上没有 {}，没法开始第 {n} 场，请手动选好这一场再启动":
        "The results screen has no {} prompt, so race {} cannot be started. Select this race by hand, then run again." + RACE,
    "已经付过一次费，又回到付费提示，不再付第二次": "Already paid once, but the payment prompt came back. Not paying again.",
    "按 {} 没有反应": "Pressing {} did nothing.",
    "认不出现在的画面，请停在选场页、结算页或倒计时再启动":
        "Cannot recognise this screen. Go to the race selection screen, the results screen or a countdown, then run again." + RACE,
    "试了 10 步还没进入第 {n} 场": "Race {} still has not started after 10 steps." + RACE,
    "没能在结算页按 {}": "Could not press {} on the results screen." + RACE,
    "  {}，退回选场页重新选": "  {}, going back to race selection to choose again",
    "想飞第 {n} 场，{}，请手动选好再启动": "Wanted race {}, but {}. Select it by hand, then run again.",
    "  {}，就先飞这一场": "  {}, flying that one first",
    "  试了 {n} 次还没过，先停下。再运行一次会接着学": "  Not passed after {} tries, stopping here. Run again to keep learning.",
    "  没能自动退出结算页，请手动按 ○": "  Could not leave the results screen. Press Circle yourself.",
    # ---- 飞行 ----
    "  地图方向记错了，按最近几圈实测改正：{}": "  Map directions were wrong, corrected from recent laps: {}",
    "第 {n} 段转 {n} 度": "leg {} turned {} degrees",
    "  第 {n} 段照示范线飞几乎圈圈撞，换成自己没撞过的那条路试几圈": "  Leg {}: the demo line crashes almost every lap, trying a line of our own that has not hit anything",
    "  第 {n} 段换的路确实少撞，留下": "  Leg {}: the new line hits less, keeping it",
    "  第 {n} 段换的路没有更好，换回示范线": "  Leg {}: the new line is no better, back to the demo line",
    "  方位条已校准：{r}": "  Compass calibrated: {}",
    "    没能找撞的边界：{}": "    Could not work out where the crashes start: {}",
    "    没能提前算好要飞的线：{}": "    Could not plan the line ahead of time: {}",
    "    高低要让开的段：{}": "    Legs flown higher or lower to avoid hits: {}",
    "{n}（更高）": "{} (higher)",
    "{n}（更低）": "{} (lower)",
    "    立墙的段：{}": "    Legs with a virtual wall: {}",
    "{n}（{n} 处右 {n}，界外撞 {n} 界内 {n}）": "{} (at {} right {}, hits beyond {} inside {})",
    "{n}（{n} 处左 {n}，界外撞 {n} 界内 {n}）": "{} (at {} left {}, hits beyond {} inside {})",
    "    {}：轻推 {n} 段 / 共 {n} 段，估计整圈 {n} 秒": "    {}: slow on {} of {} legs, expected lap {} s",
    "冲分": "Going for time", "探路": "Scouting", "练习": "Practice",
    "画面停住十几秒，多半是串流断了：这一圈不算，也不记成绩": "The picture froze for over ten seconds, the stream probably dropped. This lap does not count and is not saved.",
    "    {}：第 {n} 段，比画面断掉早 {n} 秒": "    {} on leg {}, {} s before the picture cut out",
    "    {}：第 {n} 段，比画面断掉早 {n} 秒，下一圈这里飞高一点": "    {} on leg {}, {} s before the picture cut out. Flying higher here next lap.",
    "沉到水里": "Went into the water", "撞毁": "Destroyed in a crash",
    "    坠毁时刻没认出来：{}": "    Could not tell when the crash happened: {}",
    "    {n} 秒：第 {n} 环被挡住还在连撞，倒回 {n} 秒前看得见它的地方":
        "    {} s: ring {} is blocked and the drone keeps hitting things, backing up to where the ring was visible {} s ago",
    "    {n} 秒：第 {n} 环看得见却几秒没靠近，换路翻过去（第 {n} 次）": "    {} s: ring {} is visible but not getting closer, trying another way over (attempt {})",
    "  地图里的第 {n} 个环其实不存在，已删掉": "  Ring {} on the map does not exist, removed it",
    "  没等到倒计时，再按一次重试键": "  No countdown yet, pressing retry again",
    "  录像地图和实际对不上（漏了第一个环，或起跑方向记错），已改好，重新开始":
        "  The map does not match the real course (first ring missing or wrong start direction). Fixed it, starting again.",
    "    按手柄震动核对：第 {n} 环起多数了一个，后面的不拿来学": "    Rumble check: one ring too many counted from ring {} on, not learning from the rest",
    "    提示音：最近 {n} 次过环对上 {n} 次 {}": "    Ring sound: last {} rings, {} matched {}",
    "画面上的标准时间对应第 {n} 场，不是第 {n} 场，请用 --race {n} 重新启动": "The par time on screen is for race {}, not race {}. Run again with --race {}.",
    "  第 {n} 次：{}，穿过 {n} 环，用时 {n}s / 标准 {n}s": "  Try {}: {}, {} rings, time {}s / par {}s",
    "  第 {n} 次：{}，穿过 {n} 环 / 标准 {n}s": "  Try {}: {}, {} rings / par {}s",
    "通过": "passed", "飞完了，没到标准时间": "finished, par not beaten", "超时": "over time", "坠毁": "crashed", "卡住": "stuck",
    "赶不上，提前重开": "too slow, restarted early",
    "  最近几圈明显比第 {n} 圈那会儿差：退回那时学到的，重新来": "  Recent laps are clearly worse than around lap {}: going back to what was learned then",
    "  这一圈的数据已存好，换新程序接着飞": "  Data for this lap is saved, restarting with the new program version",
    "  二十来圈了还是老出错，也不见少：多半是地图有错，先放一放": "  Still the same mistakes after about twenty laps. The map is probably wrong, leaving this race for now.",
    "    结果没记成：{}": "    Could not save the result: {}",
    "    计划没记成：{}": "    Could not save the plan: {}",
    "    手柄震动：过环 {n} 次，程序数了 {n} 次；撞 {n} 次，其中重撞 {n} 次；撞后重推位置 {n} 次":
        "    Rumble: {} ring passes, program counted {}; hits: {}, hard hits: {}; position corrected after a hit: {}",
    # ---- 坐车和走路 ----
    "去【{s}】": "Going to {}",
    "  先坐渡轮离开岛": "  Taking the ferry off the island first",
    "  坐渡轮": "  Taking the ferry",
    "  没赶上车，先走到马路边再叫": "  Missed the ride, walking to the road before calling again",
    "  这里叫不到车，走开一段再试": "  No rides here, walking a bit before trying again",
    "到了，选场页已打开": "Arrived, the race selection screen is open",
    "报名点像是关着，从自动存档重进一次": "The entry point seems closed, reloading the autosave once",
    "  没走到确认加载那一步，退出菜单": "  Did not reach the load confirmation, leaving the menu." + GAME,
    "{}\n  画面上的字：{r}\n  截图：{r}": "{}\n  Text on screen: {}\n  Screenshot: {}",
    "{}\n  光标经过：{r}": "{}\n  Cursor passed: {}",
    "退不出赛场": "Could not leave the race area." + GAME,
    "手机里没有打开“坐我行”": "Could not open the ride app on the phone." + GAME,
    "活动列表里没有找到“顶趣无人机”": "Top Fun Drones was not found in the activity list." + GAME,
    "列表里没有【{s}】": "{} is not in the list." + GAME,
    "行程页上的目的地不对": "The trip page shows a different destination." + GAME,
    "选了地点，却没出来叫车页": "Selected the site, but the ride page did not open." + GAME,
    "叫车按钮按不动": "The button to call a ride does not respond.",
    "没走到车旁边": "Could not walk to the ride.",
    "车费不对劲：{r}": "The fare looks wrong: {}",
    "车上没有出现“跳过行驶过程”": "The prompt to skip the ride did not appear." + GAME,
    "没走到面包车侧门": "Could not walk to the side door of the van.",
    "没有进入选场页": "The race selection screen did not open." + GAME,
    "认不出方向，没敢接着走（{r}）": "Could not tell the direction, so stopped walking ({}).",
    "走到了码头，但没看到渡轮的提示": "Reached the dock, but the ferry prompt did not appear." + GAME,
    "按了渡轮，提示还在，没有再按": "Pressed the ferry prompt, but it is still there. Not pressing again.",
    "渡轮一直没有到岸": "The ferry never arrived.",
    # ---- 串流、手柄、声音、文字识别 ----
    "没找到 {r} 的可见窗口，请先打开 chiaki-ng 并连上 PS5": "No visible {} window found. Open chiaki-ng and connect to the PS5 first.",
    "没找到 chiaki 窗口": "No chiaki window found.",
    "串流窗口太小或被最小化了": "The stream window is too small or minimised.",
    "抓屏失败": "Screen capture failed.",
    "抓取串流画面失败：{}": "Could not capture the stream: {}",
    "收不到串流画面，窗口是不是最小化了？": "No picture from the stream. Is the window minimised?",
    "COM 调用失败 #{r}": "COM call failed #{}",
    "收不到手柄震动： {}": "No gamepad rumble: {}",
    "没找到 {r}": "{} not found",
    "没有声音数据": "no sound data",
    "RuntimeError('{}')": "RuntimeError('{}')",
    "Windows 没有装中文文字识别（设置 → 时间和语言 → 语言 → 中文 → 光学字符识别）":
        "Chinese text recognition is not installed in Windows (Settings > Time & language > Language > Chinese > "
        "Optical character recognition). It is needed because the game menus are read in Simplified Chinese.",
}

_SITE = {cn: EN[sid] for sid, cn, _ in SITES}
_EXACT = {**_SITE, **{k: v for k, v in TABLE.items() if "{" not in k}}
_KIND = {"{}": "(.*?)", "{r}": "(.*?)", "{n}": r"([+-]?(?:\d[\d.]*|nan|inf)%?)", "{l}": r"([\d、]+)", "{s}": f"({'|'.join(_SITE)})"}
_HAN = re.compile("[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]")          # 汉字和全角标点
_LIST = re.compile("(?<=）)，|(?<=度)，(?=第 )")                         # 一句里并列的几项
_rules: list = []                                 # [(固定文字, 正则, 占位符种类, 英文)]，固定文字多的在前
_en = False


def _compile():
    for zh, en in TABLE.items():
        q = re.split(r"(\{\w?\})", zh)
        if len(q) > 1:
            _rules.append(([p for p in q[::2] if p], re.compile("".join(_KIND[p] if i % 2 else re.escape(p) for i, p in enumerate(q)), re.S), q[1::2], en))
    _rules.sort(key=lambda r: -sum(map(len, r[0])))


def _part(s, kind="{}"):
    """占位符里抓到的那一段。"""
    if kind == "{l}":
        return s.replace("、", ", ")
    if kind in ("{r}", "{n}"):
        return s
    if s in _EXACT:
        return _EXACT[s]
    v = [_whole(p) for p in _LIST.split(s)]
    return ", ".join(v) if len(v) > 1 and not any(map(_HAN.search, v)) else _whole(s)


def _whole(s):
    if s in _EXACT:
        return _EXACT[s]
    best, left = s, len(_HAN.findall(s))
    for lits, rx, kinds, en in _rules:
        if not left:
            break
        m = all(p in s for p in lits) and rx.fullmatch(s)
        if m:                                     # 几条都对得上时，取剩下中文最少的
            t = en.format(*map(_part, m.groups(), kinds))
            n = len(_HAN.findall(t))
            if n < left:
                best, left = t, n
    return best


_cached = lru_cache(2048)(_whole)


def tr(text):
    return _cached(text) if _en and isinstance(text, str) else text


def say(*a, sep=" ", **kw):
    print(*((tr(sep.join(map(str, a))),) if _en else a), sep=sep, **kw)


def _system():
    try:
        import ctypes
        return "zh" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3ff == 4 else "en"
    except (AttributeError, OSError):             # 不是 Windows
        return "zh" if os.environ.get("LANG", "").lower().startswith("zh") else "en"


def setup(lang=None):
    """选定输出语言并返回 "zh" 或 "en"；认不出的写法当没写。"""
    global _en
    q = [str(s).strip().lower()[:2] for s in (lang, os.environ.get("TOPFUN_LANG")) if s]
    lang = next((s for s in q if s in ("zh", "en")), None) or _system()
    _en = lang == "en"
    if _en and not _rules:
        _compile()
    return lang
