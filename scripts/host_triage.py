#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主机会诊：自动发现并清理「整机全死」的直播源主机。

规则（保守，宁可漏杀）：
  1. 每轮最多会诊 HOSTS_PER_RUN 个主机（默认 40），每个主机抽 3 条线路；
  2. 只有「3 条全不通，且其中 ≥2 条是硬错误（连不上 / 404+）」才算全死；
     超时记为可疑不算硬错误——云端机房超时不能证明国内看不了；
  3. 连续两轮全死 → 写进 assets/blacklist_hosts.txt（打 # auto 标记）；
  4. 已在名单里的 auto 主机满 30 天复检一次，活了就自动移出（# auto 行才可自动删）；
  5. 手工写入的行（无 # auto 标记）只读不动。

用法：
    python scripts/host_triage.py m3u/bbxx365_hotel.m3u
    python scripts/host_triage.py --dry-run m3u/bbxx365_hotel.m3u
"""
import argparse, json, os, random, subprocess, sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLACKLIST = os.path.join(ROOT, "assets", "blacklist_hosts.txt")
STATE = os.path.join(ROOT, "assets", "host-triage.json")   # --blacklist 指定时自动改名
UA = "AptvPlayer/1.0"
HOSTS_PER_RUN = int(os.environ.get("TRIAGE_HOSTS", "40"))
SAMPLES = 3
DEAD_ROUNDS = 2
REVIVE_CHECK_DAYS = 30
MIN_LINES = 3


def log(*a):
    print("[triage]", *a)


def parse(path):
    urls = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line.startswith("http"):
                urls.append(line)
    return urls


def group_by_host(urls):
    g = defaultdict(list)
    for u in urls:
        h = (urlparse(u).hostname or "").lower()
        if h:
            g[h].append(u)
    return g


def load_blacklist():
    """返回 (全部主机集合, 自动行所在的主机集合)"""
    hosts, auto = set(), set()
    if not os.path.exists(BLACKLIST):
        return hosts, auto
    for line in open(BLACKLIST, encoding="utf-8"):
        raw = line.rstrip("\n")
        body = raw.split("#", 1)[0].strip().lower()
        if not body:
            continue
        hosts.add(body)
        if "# auto" in raw.lower():
            auto.add(body)
    return hosts, auto


HOME_MODE = os.environ.get("TRIAGE_HOME", "0") == "1"


def probe(url):
    """返回 ok / hard / soft（HOME_MODE 下超时也算硬错误——家宽网络下超时就是死了）"""
    try:
        r = subprocess.run(
            ["curl", "-sL", "-o", "/dev/null", "-w", "%{http_code}",
             "--max-time", "6", "-r", "0-1023", "-A", UA, url],
            capture_output=True, text=True, timeout=12)
        code = (r.stdout or "").strip()
        if r.returncode != 0:
            if HOME_MODE:
                return "hard"
            return "hard" if r.returncode in (6, 7, 52, 56) else "soft"
        if code in ("200", "206", "302"):
            return "ok"
        if code.isdigit() and int(code) >= 404:
            return "hard"
        return "soft"
    except Exception:
        return "soft"


def judge(host, urls):
    with ThreadPoolExecutor(max_workers=3) as ex:
        res = list(ex.map(probe, urls))
    return res.count("ok"), res.count("hard")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("m3u")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--home", action="store_true", help="家宽模式：超时也算硬错误（默认关闭，云端保守）")
    ap.add_argument("--blacklist", help="指定名单文件（NAS 用 assets/blacklist_local.txt，与云端主名单分开）")
    args = ap.parse_args()
    global HOME_MODE, BLACKLIST, STATE
    if args.home:
        HOME_MODE = True
    if args.blacklist:
        BLACKLIST = args.blacklist if os.path.isabs(args.blacklist) else os.path.join(ROOT, args.blacklist)
        STATE = BLACKLIST.rsplit(".", 1)[0] + "-state.json"

    urls = parse(args.m3u)
    by_host = group_by_host(urls)
    black, auto = load_blacklist()
    state = {"hosts": {}}
    if os.path.exists(STATE):
        try:
            state = json.load(open(STATE, encoding="utf-8"))
        except Exception:
            state = {"hosts": {}}
    recs = state.setdefault("hosts", {})
    now = datetime.now(timezone.utc)

    # 候选：未拉黑、≥3 条；外加 auto 拉黑满 30 天待复检的
    cand, revive = [], []
    for h, us in by_host.items():
        if h in black:
            if h in auto:
                r = recs.get(h, {})
                last = r.get("lastChecked")
                if not last or (now - datetime.fromisoformat(last)) > timedelta(days=REVIVE_CHECK_DAYS):
                    revive.append(h)
            continue
        if len(us) < MIN_LINES:
            continue
        cand.append(h)
    cand.sort(key=lambda h: recs.get(h, {}).get("lastChecked", ""))
    sample_hosts = cand[:HOSTS_PER_RUN]
    log("候选主机 %d，本轮会诊 %d，复检存活 %d，黑名单现有 %d" % (len(cand), len(sample_hosts), len(revive), len(black)))

    targets = [(h, by_host[h]) for h in sample_hosts] + [(h, by_host.get(h, [])) for h in revive]
    if not targets:
        log("无可会诊主机")
        return 0

    rows = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for h, us in targets:
            pick = random.sample(us, min(SAMPLES, len(us))) if us else []
            rows.append((h, pick, ex.submit(judge, h, pick)))

    new_black, removed = [], []
    for h, pick, fut in rows:
        ok, hard = fut.result()
        r = recs.setdefault(h, {})
        r["lastChecked"] = now.isoformat()
        r["lines"] = len(by_host.get(h, []))
        if h in auto and h in black:   # 复检：活着就放出来
            if ok > 0:
                removed.append(h)
                r["deadRounds"] = 0
            else:
                r["deadRounds"] = 0   # 仍然死着，续期 30 天不再反复测
            log("复检 %s：活 %d/%d" % (h, ok, len(pick)))
            continue
        if ok > 0:
            r["deadRounds"] = 0
            continue
        if hard >= max(2, len(pick) - 1):
            r["deadRounds"] = r.get("deadRounds", 0) + 1
            log("全死 %s：硬错误 %d/%d，连续 %d 轮" % (h, hard, len(pick), r["deadRounds"]))
            if r["deadRounds"] >= DEAD_ROUNDS:
                new_black.append(h)
                r["deadRounds"] = 0
        else:
            log("疑似 %s：硬错误仅 %d/%d，先观察" % (h, hard, len(pick)))

    log("本轮新增拉黑 %d，移出 %d" % (len(new_black), len(removed)))
    if args.dry_run:
        log("dry-run，不写文件")
        return 0

    # 写回黑名单（手工行原样保留）
    if new_black or removed:
        lines = open(BLACKLIST, encoding="utf-8").read().split("\n") if os.path.exists(BLACKLIST) else []
        keep = []
        for line in lines:
            body = line.split("#", 1)[0].strip().lower()
            if body and body in removed and "# auto" in line.lower():
                continue
            keep.append(line)
        while keep and keep[-1] == "":
            keep.pop()
        for h in new_black:
            keep.append("%s  # auto %s 0/%d" % (h, now.strftime("%Y-%m-%d"), SAMPLES))
        open(BLACKLIST, "w", encoding="utf-8").write("\n".join(keep) + "\n")

    json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
