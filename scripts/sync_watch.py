"""把本地 data/watchlist.json 同步到云端服务器（盘中监控热加载用）。

用法（配置好 SSH_HOST 等环境变量后）:
  python scripts/sync_watch.py
"""
import os
import paramiko


def main():
    host = os.getenv("SSH_HOST")
    user = os.getenv("SSH_USER", "root")
    pwd = os.getenv("SSH_PASS")
    port = int(os.getenv("SSH_PORT", "22"))
    remote_dir = os.getenv("REMOTE_DIR", "/opt/astock-ai")
    local = "data/watchlist.json"
    if not host or not pwd:
        print("缺少 SSH_HOST / SSH_PASS"); return
    if not os.path.exists(local):
        print("本地无 data/watchlist.json，先 watch add"); return
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(host, port=port, username=user, password=pwd, timeout=20)
    sftp = c.open_sftp()
    sftp.put(local, remote_dir + "/data/watchlist.json")
    print("SYNC_OK ->", remote_dir + "/data/watchlist.json")
    sftp.close(); c.close()


if __name__ == "__main__":
    main()
