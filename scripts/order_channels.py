#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按频道序号把分组内的台排好：央视 CCTV1→CCTV17（5+ 紧跟 5，CGTN 与数字付费台在后），
卫视按常见转播顺序（湖南/浙江/江苏/东方/北京…）。同一台的多条线路整体搬，内部顺序不动。

用法：python scripts/order_channels.py "m3u/bbxx365_hotel.m3u" "m3u/bbxx365_lite.m3u"
"""
import glob, os, re, sys

GROUP_RE = re.compile(r'group-title="([^"]*)"')

CCTV_PAY_RANK = [
    "CCTV女性时尚", "CCTV世界地理", "CCTV第一剧场", "CCTV怀旧剧场", "CCTV风云足球",
    "CCTV央视台球", "CCTV风云剧场", "CCTV高尔夫网球", "CCTV风云音乐", "CCTV文化精品",
    "CCTV电视指南", "CCTV央视文化精品", "CCTV兵器科技", "CCTV卫生健康", "CCTV怀旧",
]
CGTN_RANK = ["CGTN", "CGTN英语", "CGTN纪录", "CGTN西班牙语", "CGTN法语", "CGTN俄语",
             "CGTN阿拉伯语", "CGTN西语", "CGTN阿语", "CGTN俄语频道"]

SAT_RANK = [
    "湖南卫视", "浙江卫视", "江苏卫视", "东方卫视", "北京卫视", "安徽卫视", "山东卫视",
    "广东卫视", "深圳卫视", "天津卫视", "重庆卫视", "四川卫视", "湖北卫视", "河南卫视",
    "河北卫视", "福建卫视", "东南卫视", "江西卫视", "辽宁卫视", "黑龙江卫视", "吉林卫视",
    "陕西卫视", "山西卫视", "云南卫视", "贵州卫视", "广西卫视", "甘肃卫视", "宁夏卫视",
    "青海卫视", "新疆卫视", "西藏卫视", "内蒙古卫视", "海南卫视", "三沙卫视",
    "南方卫视", "延边卫视", "兵团卫视", "厦门卫视", "康巴卫视", "旅游卫视", "中教卫视",
]


def name_of(extinf):
    return extinf.split(",", 1)[-1].strip()


def key_cctv(n):
    m = re.search(r'CCTV[\s\-—－]?(\d+)(\s*\+)?', n, re.I)
    if m:
        return (0, int(m.group(1)), 1 if m.group(2) else 0)
    if re.match(r'CGTN', n, re.I):
        for i, k in enumerate(CGTN_RANK):
            if n.upper().startswith(k.upper()):
                return (1, i)
        return (1, 99)
    base = re.sub(r'高清|超高清|HD|标清|频道|台$', '', n).strip()
    for i, k in enumerate(CCTV_PAY_RANK):
        if k.replace("CCTV", "") and k.replace("CCTV", "") in n:
            return (2, i)
    return (3, len(n), n)


def key_sat(n):
    base = re.sub(r'[（(].*?[)）]', '', n)
    for i, k in enumerate(SAT_RANK):
        if k in base or k.replace("卫视", "") and base.startswith(k.replace("卫视", "")):
            return (0, i)
    return (1, len(base), base)


def split_blocks(path):
    lines = open(path, encoding="utf-8", errors="replace").read().split("\n")
    header, blocks, i = [], [], 0
    while i < len(lines):
        l = lines[i]
        if l.startswith("#EXTM3U"):
            header.append(l); i += 1; continue
        if l.startswith("#EXTINF"):
            blk, j = [l], i + 1
            while j < len(lines) and not lines[j].startswith("http") and not lines[j].startswith("#EXTINF"):
                if lines[j].strip():
                    blk.append(lines[j])
                j += 1
            if j < len(lines) and lines[j].startswith("http"):
                blk.append(lines[j]); j += 1
            m = GROUP_RE.search(l)
            blocks.append({"g": m.group(1) if m else "", "n": name_of(l), "blk": blk, "i": i})
            i = j; continue
        i += 1
    return header, blocks


def process(path):
    header, blocks = split_blocks(path)
    if not blocks:
        return 0
    groups = []
    for b in blocks:
        if b["g"] not in groups:
            groups.append(b["g"])
    out = list(header)
    for g in groups:
        sub = [b for b in blocks if b["g"] == g]
        if "央视" in g:
            sub.sort(key=lambda b: (key_cctv(b["n"]), b["i"]))
        elif "卫视" in g:
            sub.sort(key=lambda b: (key_sat(b["n"]), b["i"]))
        for b in sub:
            out.extend(b["blk"])
    while out and out[-1] == "":
        out.pop()
    new = "\n".join(out) + "\n"
    old = open(path, encoding="utf-8", errors="replace").read()
    if new != old:
        open(path, "w", encoding="utf-8").write(new)
        return 1
    return 0


if __name__ == "__main__":
    changed = 0
    for a in sys.argv[1:]:
        for p in sorted(glob.glob(a)):
            changed += process(p)
            print("[order]", os.path.basename(p), "已排序")
    print("[order] 处理完成，改动文件", changed)
