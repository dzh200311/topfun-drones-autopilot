"""par 为标准时间（秒）；第 3 场只需飞完，时间仅供参考。"""

SITES = [
    ("hamlet", "哈姆雷特", [("Deep Roots", 91), ("Power Station South", 86), ("Power Station North", 124)]),
    ("watson", "沃森湾", [("Leonida RC Raceway", 87), ("Watson Bay", 94), ("Marshland Animal Park", 77)]),
    ("capri", "卡普里", [("Capri Train Station", 110), ("Ravella Drive", 111), ("Capri Lake", 121)]),
    ("buckskin", "鹿皮沼泽", [("Kowaachobee Village", 84), ("Swampy Sal's Safari Park", 100), ("Camp Moonflower", 108)]),
    ("balsero", "巴尔塞罗", [("Navitrak", 89), ("Apollo Aggregates", 87), ("Tisha-Wocka Flea Market", 68)]),
    ("downtown", "市中心", [("Future Leonida Art Museum", 107), ("Shoreline Market", 121), ("Wildland Zoo", 90)]),
    ("dalton", "道尔顿岛", [("Avarice Petroleum", 113), ("The Jamaica", 76), ("Ivory Towers", 102)]),
    ("vicebeach", "罪恶海滩", [("Leaf Links", 90), ("Vice Regal Hotel", 101), ("St. Vitus Medical Center", 120)]),
    ("waning", "残月沙滩", [("Hot Skidz", 99), ("Thundergolf", 117), ("Evergreen Mall", 112)]),
    ("ambrosia", "安柏西亚", [("Captain O'Malley Marina", 123), ("Allied Crystal", 122), ("Waste Transfer Services", 115)]),
    ("gellhorn", "盖尔霍恩港", [("Manifest Canyon", 88), ("Red Apple Orchard", 72), ("Port Gellhorn", 99)]),
    ("draper", "德雷珀岛", [("Draper Island Terminal", 109), ("Draper Refinery East", 104), ("Draper Refinery West", 111)]),
    ("moreau", "墨卢锯木厂", [("Abandoned Mining Pit", 63), ("Adler Creek", 81), ("Macalister Gold Mine", 59)]),
    ("millport", "米尔波特", [("Millport", 91), ("Rushwood Logging", 128), ("Tallaloko Lakeside Resort", 125)]),
]
BY_ID = {s[0]: s for s in SITES}
EN = {"hamlet": "Hamlet", "watson": "Watson Bay", "capri": "Capri", "buckskin": "Buckskin Swamp", "balsero": "Balsero", "downtown": "Downtown",
      "dalton": "Dalton Island", "vicebeach": "Vice Beach", "waning": "Waning Sands", "ambrosia": "Ambrosia", "gellhorn": "Port Gellhorn",
      "draper": "Draper Island", "moreau": "Moreau Sawmill", "millport": "Millport"}


def find_site(q: str):
    q = q.strip().lower()
    for s in SITES:
        if q in (s[0], s[1]):
            return s
    hit = [s for s in SITES if s[0].startswith(q) or q in s[1]]
    if not hit:                                   # 英文名：大小写、空格、连字符都不管，写一半也行
        n = lambda t: "".join(c for c in t.lower() if c.isascii() and c.isalnum())
        hit = [s for s in SITES if len(n(q)) > 2 and n(q) in n(EN[s[0]])]
    return hit[0] if len(hit) == 1 else None


def race_from_par(site_id: str, par: int | None) -> int | None:
    """同一地点内三场的 par 互不相同，读到 par 就知道在飞第几场。"""
    if par is None:
        return None
    for i, (_, p) in enumerate(BY_ID[site_id][2]):
        if p == par:
            return i
    return None
