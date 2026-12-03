#!/bin/bash
# 双击运行（或在终端执行 bash PUSH.command）
# 作用：把本地已提交的仓库推到 GitHub，并触发 Pages 首次部署
set -e
cd "$(dirname "$0")"

REPO="etf-index-flows"
read -rp "输入你的 GitHub PAT（只需 repo 权限，输入不回显）: " -s PAT; echo
API="https://api.github.com"
H1="Authorization: Bearer $PAT"
H2="Accept: application/vnd.github+json"

echo "1/4 创建公开仓库 $REPO …"
code=$(curl -s -o /tmp/_repo.json -w '%{http_code}' -X POST -H "$H1" -H "$H2" \
  "$API/user/repos" \
  -d "{\"name\":\"$REPO\",\"description\":\"8 指数 · 125 只 ETF 一级市场申赎资金，每工作日自动更新\",\"private\":false,\"auto_init\":false}")
if [ "$code" = "201" ]; then echo "   已创建"; 
elif grep -q "already exists" /tmp/_repo.json; then echo "   仓库已存在，继续";
else echo "   创建失败："; cat /tmp/_repo.json; exit 1; fi

OWNER=$(curl -s -H "$H1" "$API/user" | python3 -c "import sys,json;print(json.load(sys.stdin)['login'])")
echo "2/4 推送代码到 github.com/$OWNER/$REPO …"
git remote remove origin 2>/dev/null || true
git remote add origin "https://x-access-token:$PAT@github.com/$OWNER/$REPO.git"
git push -u origin main

echo "3/4 开启 GitHub Pages …"
code=$(curl -s -o /tmp/_pg.json -w '%{http_code}' -X POST -H "$H1" -H "$H2" \
  "$API/repos/$OWNER/$REPO/pages" -d '{"source":{"branch":"main","path":"/"}}')
[ "$code" = "201" ] || [ "$code" = "409" ] || { echo "   Pages 开启失败："; cat /tmp/_pg.json; }

echo "4/4 等待首次部署 …"
for i in $(seq 1 30); do
  st=$(curl -s -H "$H1" "$API/repos/$OWNER/$REPO/pages/builds/latest" | python3 -c "import sys,json;print(json.load(sys.stdin).get('status',''))" 2>/dev/null)
  [ "$st" = "built" ] && break
  sleep 6
done

URL="https://$OWNER.github.io/$REPO/"
echo
echo "完成 → $URL"
echo "（首次部署可能需要 1-2 分钟才可访问）"
command -v open >/dev/null && open "$URL" || true
