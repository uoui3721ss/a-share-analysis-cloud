import os, paramiko, stat
host = os.getenv("SSH_HOST"); user = os.getenv("SSH_USER", "root")
pwd = os.getenv("SSH_PASS"); port = int(os.getenv("SSH_PORT", "22"))
local = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
remote = "/opt/astock-ai"
EXCLUDE_DIRS = {".git", "__pycache__", ".venv", "venv", "logs", "data", ".pytest_cache"}

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(host, port=port, username=user, password=pwd, timeout=20)
sftp = c.open_sftp()

def mkdirs(path):
    parts = path.strip("/").split("/")
    cur = ""
    for p in parts:
        cur = cur + "/" + p
        try:
            sftp.stat(cur)
        except IOError:
            sftp.mkdir(cur)

mkdirs(remote)
count = 0
for root, dirs, files in os.walk(local):
    dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
    rel = os.path.relpath(root, local).replace("\\", "/")
    if rel == ".":
        rel = ""
    rdir = remote + ("/" + rel if rel else "")
    mkdirs(rdir)
    for f in files:
        if f.startswith("_") or f.endswith(".pyc"):
            continue
        lp = os.path.join(root, f)
        rp = rdir + "/" + f
        try:
            sftp.put(lp, rp)
            count += 1
        except Exception as e:
            print("skip", f, str(e)[:50])
print("UPLOADED", count, "files to", remote)
sftp.close(); c.close()
