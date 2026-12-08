"""用 gh 的已登录凭据，通过 GitHub REST API 提交并推送整个项目（无需 git 客户端）。"""
import base64
import os
import subprocess
import sys
import time

import requests

OWNER = "uoui3721ss"
REPO = "a-share-analysis-cloud"
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRANCH = "main"
API = "https://api.github.com"
EXCLUDE_DIRS = {".git", "__pycache__", ".venv", "venv", "logs", "data", ".pytest_cache", "deploy-backup"}
EXCLUDE_FILES = {".env", "configs/config.yaml"}


def token_from_stdin():
    tok = (sys.stdin.read() or "").strip()
    if not tok:
        return None
    return tok


def token_from_gh():
    exe = os.getenv("GH_EXE", "gh")
    try:
        out = subprocess.run([exe, "auth", "token"], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        print("GH_NOT_INSTALLED")
        sys.exit(2)
    tok = (out.stdout or "").strip()
    if out.returncode != 0 or not tok:
        print("GH_NOT_AUTHENTICATED:", (out.stderr or "").strip()[:200])
        sys.exit(2)
    return tok


def main():
    token = token_from_stdin() if "--stdin-token" in sys.argv else None
    if not token:
        token = token_from_gh()
    h = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
         "User-Agent": "openclaw-astock-push"}
    me = requests.get(API + "/user", headers=h, timeout=20)
    print("auth:", me.status_code, me.json().get("login") if me.ok else me.text[:150])
    if not me.ok:
        sys.exit(1)

    owner = me.json()["login"]
    repo = requests.get(f"{API}/repos/{owner}/{REPO}", headers=h, timeout=20)
    if repo.status_code == 404:
        created = requests.post(API + "/user/repos", headers=h,
                                json={"name": REPO, "private": False}, timeout=30)
        print("create repo:", created.status_code)
        if not created.ok:
            print(created.text[:200])
            sys.exit(1)
    elif not repo.ok:
        print("repo lookup failed:", repo.status_code, repo.text[:200])
        sys.exit(1)

    files = []
    for root, dirs, fs in os.walk(PROJECT):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
        for f in fs:
            if f.endswith(".pyc"):
                continue
            rel = os.path.relpath(os.path.join(root, f), PROJECT).replace("\\", "/")
            if rel in EXCLUDE_FILES or rel.startswith("."):
                continue
            files.append((rel, os.path.join(root, f)))

    tree = []
    for rel, full in files:
        with open(full, "rb") as fh:
            blob = requests.post(f"{API}/repos/{owner}/{REPO}/git/blobs", headers=h,
                                 json={"content": base64.b64encode(fh.read()).decode(), "encoding": "base64"},
                                 timeout=30)
        if not blob.ok:
            print("blob failed", rel, blob.status_code)
            sys.exit(1)
        tree.append({"path": rel, "mode": "100644", "type": "blob", "sha": blob.json()["sha"]})
    print("files:", len(tree))

    created_tree = requests.post(f"{API}/repos/{owner}/{REPO}/git/trees", headers=h,
                                 json={"tree": tree}, timeout=30)
    if not created_tree.ok:
        print("tree failed:", created_tree.status_code, created_tree.text[:300])
        sys.exit(1)

    ref = requests.get(f"{API}/repos/{owner}/{REPO}/git/ref/heads/{BRANCH}", headers=h, timeout=20)
    msg = os.getenv("COMMIT_MSG") or ("chore: sync astock @ " + time.strftime("%Y-%m-%d %H:%M"))
    body = {"message": msg, "tree": created_tree.json()["sha"]}
    if ref.status_code == 200:
        body["parents"] = [ref.json()["object"]["sha"]]
        if not tree:
            print("nothing to commit")
            return
    commit = requests.post(f"{API}/repos/{owner}/{REPO}/git/commits", headers=h, json=body, timeout=30)
    if not commit.ok:
        print("commit failed:", commit.status_code, commit.text[:300])
        sys.exit(1)
    sha = commit.json()["sha"]
    if ref.status_code == 200:
        upd = requests.patch(f"{API}/repos/{owner}/{REPO}/git/refs/heads/{BRANCH}", headers=h,
                             json={"sha": sha}, timeout=30)
    else:
        upd = requests.post(f"{API}/repos/{owner}/{REPO}/git/refs", headers=h,
                            json={"ref": f"refs/heads/{BRANCH}", "sha": sha}, timeout=30)
    print("commit:", sha)
    print("ref:", upd.status_code)
    print("DONE: https://github.com/%s/%s/commit/%s" % (owner, REPO, sha))


if __name__ == "__main__":
    main()
