#!/usr/bin/env bash
# 把 m3u 产物同步到 Gitee 仓库（gitee.com/IptvIptv/Iptv 的 master 分支）。
#
# 为什么要有这个脚本：
#   Gitee 对仓库内容有自动审查，含“VOA / 美国之音”的条目会让整个 m3u 文件返回
#   451（The content may contain violation information），且改后缀、改文件名都无效。
#   因此这里在推送前把这些条目剔掉，Gitee 侧留一份“干净版”，其他平台（GitHub raw、
#   Cloudflare 站点）仍然保留完整版本。
#
# 依赖：
#   secrets.GITEE_SSH_KEY —— 与 Gitee 账号里已添加的公钥配对的私钥（无口令）。
#   未配置时脚本直接跳过，流水线不会失败。
set -euo pipefail

GITEE_REPO="git@gitee.com:IptvIptv/Iptv.git"
WORK="${GITHUB_WORKSPACE:-$(pwd)}"

# 节目单：EPG 仓 output 分支有多少分类就同步多少（e.xml/cc.xml/difang.xml/gat.xml…）
XML_FILES=""
shopt -s nullglob
for x in "$WORK"/m3u/*.xml "$WORK"/m3u/*.xml.gz; do
  if [ -f "$x" ]; then XML_FILES="$XML_FILES $(basename "$x")"; fi
done
shopt -u nullglob
echo "节目单文件:${XML_FILES:- 无}"
FILES="bbxx365.m3u bbxx365_hotel.m3u bbxx365_ott.m3u bbxx365_lite.m3u bbxx365_mini.m3u hotel_tvn.m3u sources.json$XML_FILES"

if [ -z "${GITEE_SSH_KEY:-}" ]; then
  echo "GITEE_SSH_KEY 未配置，跳过 Gitee 同步。"
  exit 0
fi

KEY="$RUNNER_TEMP/gitee_key"
printf '%s\n' "$GITEE_SSH_KEY" > "$KEY"
chmod 600 "$KEY"

# ServerAlive* 保活：GitHub 的海外 runner 拉 Gitee 时链路上常被中断，
# 不加保活会出现 "unexpected disconnect / early EOF / invalid index-pack output"。
export GIT_SSH_COMMAND="ssh -i $KEY -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new \
 -o ServerAliveInterval=15 -o ServerAliveCountMax=10 -o TCPKeepAlive=yes"
export GIT_AUTHOR_NAME="github-actions[bot]"
export GIT_AUTHOR_EMAIL="41898282+github-actions[bot]@users.noreply.github.com"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME"
export GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"

rm -rf /tmp/gitee && mkdir -p /tmp/gitee
# 拉回旧分支再覆盖，保留本流水线在云端产不出的文件（mini_home 只能在家里网络实测产出）
# 海外 runner 到 Gitee 的链路不稳定，做成 3 次带退避的自动重试。
clone_gitee() {
  local attempt=1 wait=15
  while [ "$attempt" -le 3 ]; do
    rm -rf /tmp/gitee
    if git clone -q --depth 1 --single-branch -b master "$GITEE_REPO" /tmp/gitee 2>"$RUNNER_TEMP/gitee_clone.err"; then
      return 0
    fi
    echo "Gitee 克隆失败（第 ${attempt} 次）：$(tail -3 "$RUNNER_TEMP/gitee_clone.err" 2>/dev/null | tr '\n' ' ')"
    [ "$attempt" -lt 3 ] && { echo "等待 ${wait}s 后重试…"; sleep "$wait"; wait=$((wait * 2)); }
    attempt=$((attempt + 1))
  done
  return 1
}

if ! clone_gitee; then
  echo "Gitee 克隆连续 3 次失败，本轮跳过同步（产物已在 GitHub 侧就绪）。"
  exit 1
fi

rm -f /tmp/gitee/probe-*.xml /tmp/gitee/v-*.xml /tmp/gitee/d[0-9].xml /tmp/gitee/t-* /tmp/gitee/bbxx365_mini_home.m3u

for f in $FILES; do
  src=""
  [ -f "$WORK/m3u/$f" ] && src="$WORK/m3u/$f"
  # mini_home 由 publish 分支带回来，本地 m3u 里不一定有
  [ -z "$src" ] && [ -f "/tmp/pub/$f" ] && src="/tmp/pub/$f"
  [ -z "$src" ] && { echo "跳过（无产物）: $f"; continue; }

  # m3u 按条目剔除、xml 按节目条目剔除，规则见 scripts/gitee_filter.py
  python3 "$WORK/scripts/gitee_filter.py" "$src" "/tmp/gitee/$f"
done

# 后台管理页：从仓库根目录直接复制（不过滤频道，它不是 m3u）
if [ -f "$WORK/admin.html" ]; then
  cp "$WORK/admin.html" /tmp/gitee/admin.html
  echo "admin.html: 已复制到 Gitee 根目录"
fi

# 台标图：assets/logos/ 整目录推到 Gitee 的 logos/，
# m3u 里的 tvg-logo 就写 https://gitee.com/IptvIptv/Iptv/raw/master/logos/<名字>.png
if [ -d "$WORK/assets/logos" ]; then
  rm -rf /tmp/gitee/logos && mkdir -p /tmp/gitee/logos
  find "$WORK/assets/logos" -maxdepth 1 -name '*.png' -exec cp {} /tmp/gitee/logos/ \;
  echo "台标图: 已复制 $(ls /tmp/gitee/logos | wc -l | tr -d ' ') 张到 Gitee logos/"
fi

cd /tmp/gitee
git add -A
if git diff --cached --quiet; then
  echo "Gitee 侧无变化，跳过推送。"
  exit 0
fi
git commit -q -m "sync $(date -u +%Y-%m-%dT%H:%MZ)"

push_once() {
  local attempt=1 wait=10
  while [ "$attempt" -le 3 ]; do
    if git push origin master 2>&1 | tail -20; then
      [ "${PIPESTATUS[0]}" -eq 0 ] && return 0
    fi
    echo "Gitee 推送失败（第 ${attempt} 次），${wait}s 后重试…"
    [ "$attempt" -lt 3 ] && sleep "$wait"
    wait=$((wait * 2)); attempt=$((attempt + 1))
  done
  return 1
}

if push_once; then
  echo "已推送 Gitee master"
else
  echo "首次推送失败，尝试剔除 gat.xml 后重推（港澳台节目单可能触发 Gitee 内容审查）"
  for f in gat.xml; do
    if [ -f "/tmp/gitee/$f" ]; then
      git rm -q --cached "$f" || true
      rm -f "/tmp/gitee/$f"
      echo "已剔除: $f"
    fi
  done
  if git diff --cached --quiet && [ -z "$(git status --porcelain)" ]; then
    echo "剔除后无可推送内容"
  else
    git add -A
    git commit -q --amend --no-edit
  fi
  if push_once; then
    echo "已推送 Gitee master（不含 gat.xml）"
  else
    echo "Gitee 推送失败，请查看上面的 git 报错"
    exit 1
  fi
fi
