"""用 GitHub API 上传 A股项目（无需 git 客户端）。Token 从环境变量 GH_TOKEN 读取。"""
import os, base64, sys
import requests

TOKEN = os.getenv("GH_TOKEN", "")
OWNER = "uoui3721ss"
REPO = "a-share-analysis-cloud"
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRANCH = "main"
API = "https://api.github.com"
H = {"Authorization": "Bearer " + TOKEN, "Accept": "application/vnd.github+json", "User-Agent": "openclaw"}

if not TOKEN:
    print("NO TOKEN"); sys.exit(1)

r = requests.get(API + "/user", headers=H, timeout=20)
print("token user:", r.status_code, r.json().get("login") if r.ok else r.text[:150])
if not r.ok:
    sys.exit(1)

r = requests.get(f"{API}/repos/{OWNER}/{REPO}", headers=H, timeout=20)
if r.status_code == 404:
    r2 = requests.post(API + "/user/repos", headers=H, json={"name": REPO, "private": False}, timeout=20)
    print("create repo:", r2.status_code, "" if r2.ok else r2.text[:200])
else:
    print("repo exists:", r.status_code)

EXCLUDE_DIRS = {".git", "__pycache__", ".venv", "venv", "logs", "data", ".pytest_cache"}
EXCLUDE_FILES = {".env", "configs/config.yaml"}
files = []
for root, dirs, fs in os.walk(PROJECT):
    dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
    for f in fs:
        if f.startswith("_") and f.endswith(".py"):
            continue
        full = os.path.join(root, f)
        rel = os.path.relpath(full, PROJECT).replace("\\", "/")
        if rel in EXCLUDE_FILES or f.endswith(".pyc"):
            continue
        files.append((rel, full))
print("files to upload:", len(files))

# 空仓库先初始化 README
info = requests.get(f"{API}/repos/{OWNER}/{REPO}", headers=H, timeout=20).json()
if info.get("size", 0) == 0:
    rp = os.path.join(PROJECT, "README.md")
    with open(rp, "rb") as fh:
        c0 = base64.b64encode(fh.read()).decode()
    ri = requests.put(f"{API}/repos/{OWNER}/{REPO}/contents/README.md", headers=H,
                      json={"message": "init", "content": c0}, timeout=30)
    print("init README:", ri.status_code, "" if ri.ok else ri.text[:150])

tree = []
for rel, full in files:
    with open(full, "rb") as fh:
        content = fh.read()
    rb = requests.post(f"{API}/repos/{OWNER}/{REPO}/git/blobs", headers=H,
                       json={"content": base64.b64encode(content).decode(), "encoding": "base64"}, timeout=30)
    if not rb.ok:
        print("blob fail", rel, rb.status_code); continue
    tree.append({"path": rel, "mode": "100644", "type": "blob", "sha": rb.json()["sha"]})
rt = requests.post(f"{API}/repos/{OWNER}/{REPO}/git/trees", headers=H, json={"tree": tree}, timeout=30)
tree_sha = rt.json()["sha"]
print("tree:", rt.status_code)

rp = requests.get(f"{API}/repos/{OWNER}/{REPO}/git/ref/heads/{BRANCH}", headers=H, timeout=20)
parent = rp.json()["object"]["sha"] if rp.status_code == 200 else None

import time as _t
_msg = os.getenv("COMMIT_MSG", "feat: A-share AI stock picker @ " + _t.strftime("%Y-%m-%d %H:%M"))
body = {"message": _msg, "tree": tree_sha}
if parent:
    body["parents"] = [parent]
rc = requests.post(f"{API}/repos/{OWNER}/{REPO}/git/commits", headers=H, json=body, timeout=30)
commit_sha = rc.json()["sha"]
print("commit message:", _msg.splitlines()[0])
print("commit:", rc.status_code, commit_sha)

if parent:
    rr = requests.patch(f"{API}/repos/{OWNER}/{REPO}/git/refs/heads/{BRANCH}", headers=H, json={"sha": commit_sha}, timeout=20)
else:
    rr = requests.post(f"{API}/repos/{OWNER}/{REPO}/git/refs", headers=H, json={"ref": f"refs/heads/{BRANCH}", "sha": commit_sha}, timeout=20)
print("ref:", rr.status_code, "" if rr.ok else rr.text[:200])
print("DONE:", f"https://github.com/{OWNER}/{REPO}")
