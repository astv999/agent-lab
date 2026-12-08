#!/usr/bin/env python3
"""Create the GitHub repo and push the current branch.

Token: read from GITHUB_TOKEN / GH_TOKEN, otherwise prompted with hidden input.
Never printed, never written to .git/config.

Usage (from agent-lab/):
    python scripts/publish_github.py --visibility public
    python scripts/publish_github.py --repo agent-lab-eval --visibility private

Proxy: uses HTTPS_PROXY / https_proxy if set, otherwise `git config --get http.proxy`.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import os
import subprocess
import sys

import httpx

API = "https://api.github.com"


def git(*args: str, check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if check and proc.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} 失败：{(proc.stderr or proc.stdout).strip()[:800]}")
    return proc


def git_proxy() -> str | None:
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        value = os.environ.get(key)
        if value:
            return value
    proc = git("config", "--get", "http.proxy", check=False)
    value = (proc.stdout or "").strip()
    return value or None


def api_client(proxy: str | None) -> httpx.Client:
    kwargs: dict = {"timeout": 30.0, "follow_redirects": True}
    if proxy:
        kwargs["proxy"] = proxy
    return httpx.Client(**kwargs)


def main() -> int:
    parser = argparse.ArgumentParser(description="创建 GitHub 仓库并推送当前分支")
    parser.add_argument("--repo", default="agent-lab", help="仓库名（默认 agent-lab）")
    parser.add_argument("--visibility", choices=["private", "public"], default="private")
    parser.add_argument("--description", default="From-scratch ReAct agent + self-built evaluation suite")
    parser.add_argument("--git-name", default="", help="提交 author 名字（默认 GitHub 登录名）")
    parser.add_argument("--git-email", default="", help="提交 author 邮箱（默认 <login>@users.noreply.github.com）")
    parser.add_argument("--proxy", default="", help="显式指定代理，如 http://127.0.0.1:7897")
    parser.add_argument("--branch", default="main")
    args = parser.parse_args()

    if not (os.path.isdir(".git")):
        print("当前目录不是 git 仓库；请 cd 到 agent-lab/", file=sys.stderr)
        return 2

    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if not token:
        token = getpass.getpass("输入 GitHub token（不回显，仅本次进程使用）: ").strip()
    if not token:
        print("未提供 token", file=sys.stderr)
        return 2

    proxy = args.proxy or git_proxy()
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": "agent-lab-publish",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    with api_client(proxy) as client:
        print("1/5 校验 token ...", flush=True)
        try:
            me = client.get(f"{API}/user", headers=headers)
        except Exception as exc:  # noqa: BLE001
            print(f"连接 GitHub 失败：{exc}。检查代理（当前：{proxy or '直连'}）", file=sys.stderr)
            return 3
        if me.status_code != 200:
            print(f"认证失败 HTTP {me.status_code}：{me.text[:300]}", file=sys.stderr)
            return 3
        login = me.json()["login"]
        print(f"    已认证：{login}", flush=True)

        name = args.git_name or login
        email = args.git_email or f"{login}@users.noreply.github.com"

        print("2/5 配置本仓库提交身份（仅 --local）...", flush=True)
        git("config", "--local", "user.name", name)
        git("config", "--local", "user.email", email)
        git("config", "--local", "core.autocrlf", "false")
        git("branch", "-M", args.branch, check=False)

        print("3/5 提交 ...", flush=True)
        git("add", "-A")
        staged = git("diff", "--cached", "--name-only", check=False).stdout.strip()
        if staged:
            git("commit", "-m", "agent-lab: from-scratch agent harness + evaluation seed set")
            print(f"    已提交 {len(staged.splitlines())} 个文件", flush=True)
        else:
            print("    没有待提交的变更", flush=True)

        print(f"4/5 创建仓库 {login}/{args.repo} ({args.visibility}) ...", flush=True)
        existing = client.get(f"{API}/repos/{login}/{args.repo}", headers=headers)
        if existing.status_code == 200:
            print("    仓库已存在，继续推送", flush=True)
        elif existing.status_code == 404:
            payload = {
                "name": args.repo,
                "private": args.visibility == "private",
                "description": args.description,
                "auto_init": False,
            }
            created = client.post(f"{API}/user/repos", headers=headers, json=payload)
            if created.status_code != 201:
                print(f"创建仓库失败 HTTP {created.status_code}：{created.text[:400]}", file=sys.stderr)
                return 4
            print("    仓库已创建", flush=True)
        else:
            print(f"查询仓库失败 HTTP {existing.status_code}：{existing.text[:300]}", file=sys.stderr)
            return 4

    print("5/5 推送 ...", flush=True)
    remote_url = f"https://github.com/{login}/{args.repo}.git"
    git("remote", "remove", "origin", check=False)
    git("remote", "add", "origin", remote_url)

    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "Never"
    env["GIT_CONFIG_COUNT"] = "1"
    env["GIT_CONFIG_KEY_0"] = "http.extraheader"
    env["GIT_CONFIG_VALUE_0"] = f"AUTHORIZATION: basic {basic}"
    pushed = subprocess.run(
        ["git", "push", "-u", "origin", args.branch],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if pushed.returncode != 0:
        print(f"推送失败：{(pushed.stderr or pushed.stdout).strip()[:800]}", file=sys.stderr)
        print("常见原因：代理未生效、token 无 repo 权限、远端已有无关历史。", file=sys.stderr)
        return 5

    print("")
    print(f"完成：{remote_url}")
    if args.visibility == "private":
        print("提示：面试前可把仓库改成 public，或给对方发邀请。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
