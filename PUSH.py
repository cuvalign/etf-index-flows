#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一键把本目录推到 github.com/cuvalign/etf-index-flows 并开启 Pages。
用法：python PUSH.py            (Windows: 双击本文件 / python PUSH.py)
"""
import json, subprocess, sys, time, urllib.request, base64, os

OWNER, REPO = "cuvalign", "etf-index-flows"
API = "https://api.github.com"

def req(method, path, token, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(API + path, data=data, method=method,
                               headers={"Authorization": "Bearer " + token,
                                        "Accept": "application/vnd.github+json",
                                        "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=40) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")

def main():
    token = os.environ.get("GH_TOKEN") or input("粘贴 GitHub Token（勾选 repo 权限）: ").strip()
    print("1/4 校验权限 …")
    st, me = req("GET", "/user", token)
    if st != 200 or me.get("login") != OWNER:
        print("  Token 无效或不是 cuvalign 的：", me.get("message")); return 1
    st, rp = req("GET", f"/repos/{OWNER}/{REPO}", token)
    perm = (rp.get("permissions") or {}).get("push") if st == 200 else None
    print(f"  连接成功，对 {REPO} 的 push 权限：{perm}")

    print("2/4 推送代码（git push）…")
    url = f"https://x-access-token:{token}@github.com/{OWNER}/{REPO}.git"
    subprocess.run(["git", "remote", "remove", "origin"], capture_output=True)
    subprocess.run(["git", "remote", "add", "origin", url], check=True)
    r = subprocess.run(["git", "push", "-u", "origin", "main"], capture_output=True, text=True)
    if r.returncode != 0:
        print("  推送失败：")
        print("  " + (r.stderr or r.stdout).strip().replace(token, "***")[-500:])
        print("\n  → 该 Token 缺少本仓库的写入权限。请重新生成一个 Token，务必：")
        print("     · 选择 Fine-grained：Repository access 选「Only select repositories」并勾上 etf-index-flows，")
        print("       或选「All repositories」；Permissions → Contents 设为 Read and write")
        print("     · 或选择 Classic：勾选 repo 整个大类")
        return 1
    print("  已推送")

    print("3/4 开启 GitHub Pages …")
    st, pg = req("POST", f"/repos/{OWNER}/{REPO}/pages", token,
                 {"source": {"branch": "main", "path": "/"}})
    print("  " + ("已开启" if st in (201, 204) else ("已存在，跳过" if st == 409 else f"失败 {st}: {pg.get('message')}")))

    print("4/4 等待首次部署 …")
    for _ in range(40):
        st, b = req("GET", f"/repos/{OWNER}/{REPO}/pages/builds/latest", token)
        if b.get("status") == "built":
            break
        time.sleep(6)

    url = f"https://{OWNER}.github.io/{REPO}/"
    print(f"\n完成 → {url}")
    print("每天 09:45（北京时间，工作日）自动更新。首次部署可能要 1-2 分钟。")
    return 0

if __name__ == "__main__":
    sys.exit(main())
