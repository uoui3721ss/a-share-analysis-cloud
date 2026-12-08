import os, paramiko
host = os.getenv("SSH_HOST"); user = os.getenv("SSH_USER", "root")
pwd = os.getenv("SSH_PASS"); port = int(os.getenv("SSH_PORT", "22"))
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
try:
    c.connect(host, port=port, username=user, password=pwd, timeout=15)
    print("SSH_CONNECT_OK")
    for cmd in ["uname -sm", "cat /etc/os-release | head -2", "python3 --version", "df -h / | tail -1", "free -m | head -2"]:
        si, so, se = c.exec_command(cmd, timeout=20)
        out = so.read().decode("utf-8", "ignore").strip()
        err = se.read().decode("utf-8", "ignore").strip()
        print("$ " + cmd)
        print(out)
        if err: print("ERR: " + err)
    c.close()
except Exception as e:
    print("SSH_FAIL:", type(e).__name__, str(e)[:200])
