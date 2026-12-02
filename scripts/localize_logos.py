#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 m3u 里的 tvg-logo 统一指到「自己仓库里的台标图」。

为什么：
  原来绝大多数条目的 tvg-logo 指向 live.fanmingming.cn，那个站早已打不开，
  播放器里一片空白。现在台标图本身放在 assets/logos/（跟仓库走），
  经 scripts/gitee_sync.sh 同步到 Gitee 镜像仓库，国内直连、随发布一起更新。

做法：
  读 assets/logo.txt（台名 -> 图片地址），按频道名逐条替换 tvg-logo；
  没有映射的台（仓库里也没有那张图）保持原样，不动。

用法：
    python scripts/localize_logos.py                 # 默认处理主力源
    python scripts/localize_logos.py m3u/bbxx365.m3u m3u/bbxx365_mini.m3u
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGO_TXT = os.path.join(ROOT, "assets", "logo.txt")
DEFAULT_FILES = [os.path.join(ROOT, "m3u", "bbxx365_hotel.m3u")]

RE_LOGO = re.compile(r'tvg-logo="[^"]*"')


def load_map():
    m = {}
    try:
        with open(LOGO_TXT, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln or ln.startswith("#") or "," not in ln:
                    continue
                k, v = ln.split(",", 1)
                k, v = k.strip(), v.strip()
                if k and v:
                    m[k] = v
    except FileNotFoundError:
        print("找不到 %s" % LOGO_TXT)
    return m


def channel_name(extinf_first):
    n = extinf_first.rsplit(",", 1)[-1].strip()
    if n:
        return n
    mm = re.search(r'tvg-name="([^"]*)"', extinf_first)
    return mm.group(1).strip() if mm else ""


def process(path, logo_map):
    if not os.path.exists(path):
        print("跳过（不存在）%s" % path)
        return 0, 0
    with open(path, encoding="utf-8", errors="ignore") as f:
        lines = f.read().splitlines()

    total = replaced = 0
    for i, ln in enumerate(lines):
        if not ln.startswith("#EXTINF"):
            continue
        total += 1
        name = channel_name(ln)
        url = logo_map.get(name)
        if not url:
            continue
        if RE_LOGO.search(ln):
            new = RE_LOGO.sub('tvg-logo="%s"' % url, ln, count=1)
        else:
            new = ln.replace("#EXTINF:-1", '#EXTINF:-1 tvg-logo="%s"' % url, 1)
        if new != ln:
            lines[i] = new
            replaced += 1

    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
    print("[logo] %s：%d 条，改成仓库台标 %d 条" % (os.path.basename(path), total, replaced))
    return total, replaced


def main():
    files = sys.argv[1:] or DEFAULT_FILES
    logo_map = load_map()
    print("[logo] 映射表 %d 条" % len(logo_map))
    if not logo_map:
        print("映射表为空，什么都没做")
        return 0
    for p in files:
        process(p, logo_map)
    return 0


if __name__ == "__main__":
    sys.exit(main())
