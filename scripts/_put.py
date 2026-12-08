import os, sys, paramiko
host = os.getenv("SSH_HOST"); user = os.getenv("SSH_USER", "root")
pwd = os.getenv("SSH_PASS"); port = int(os.getenv("SSH_PORT", "22"))
local, remote = sys.argv[1], sys.argv[2]
c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(host, port=port, username=user, password=pwd, timeout=20)
sftp = c.open_sftp(); sftp.put(local, remote)
print("PUT_OK", remote)
sftp.close(); c.close()
