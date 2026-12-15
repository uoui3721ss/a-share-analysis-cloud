"""告警通知：邮件（HTML 排版）/ 兼容旧的 Server酱、PushPlus、企业微信。

默认走 email 渠道：把纯文本内容渲染成带换行、分节、涨跌颜色的 HTML，
再以 multipip 形式发送（纯文本 + HTML）。
"""
import html
import logging
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

import requests

log = logging.getLogger(__name__)

_STOCK_RE = re.compile(r"^(\d{6})\s+(\S+?)\s*[:：]\s*(.+)$")
_STOCK_LOOSE_RE = re.compile(r"^(\d{6})\s+(\S+)(?:\s+(.*))?$")
_GOOD = re.compile(r"\+(\d)")
_BAD = re.compile(r"(?<![+\d])-(\d)")


def _esc(text: str) -> str:
    return html.escape(str(text), quote=False)


def render_email_html(title: str, content: str = "") -> str:
    """把纯文本告警内容渲染成结构清晰的 HTML 邮件正文。"""
    lines = (content or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            blocks.append('<div class="gap"></div>')
            continue
        if re.fullmatch(r"[-=_]{3,}", stripped):
            blocks.append("<hr>")
            continue
        m = re.match(r"^【([^】]+)】\s*(.*)$", stripped)
        if m:
            blocks.append("<h2>【%s】</h2>" % _esc(m.group(1)))
            rest = m.group(2).strip()
            if rest:
                blocks.append("<p>%s</p>" % _esc(rest))
            continue
        m = _STOCK_RE.match(stripped) or _STOCK_LOOSE_RE.match(stripped)
        if m:
            code, name, detail = m.groups()
            detail = detail or ""
            cls = ""
            if _GOOD.search(detail):
                cls = " up"
            elif _BAD.search(detail):
                cls = " down"
            blocks.append(
                '<div class="row%s"><span class="code">%s</span>'
                '<span class="name">%s</span>'
                '<span class="detail">%s</span></div>'
                % (cls, _esc(code), _esc(name), _esc(detail))
            )
            continue
        if "：" in stripped and "。" not in stripped and len(stripped) <= 60 and stripped.endswith("："):
            blocks.append('<h3>%s</h3>' % _esc(stripped))
            continue
        blocks.append('<p>%s</p>' % _esc(stripped))
    body = "\n".join(blocks)
    return """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s</title>
<style>
  body { margin: 0; padding: 24px 12px; background: #f4f5f7;
         font-family: -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; }
  .card { max-width: 680px; margin: 0 auto; background: #ffffff; border-radius: 12px;
          overflow: hidden; box-shadow: 0 2px 10px rgba(0,0,0,0.08); }
  .head { background: #1f2937; color: #ffffff; padding: 18px 22px; }
  .head h1 { margin: 0; font-size: 19px; font-weight: 600; letter-spacing: .5px; }
  .head .sub { margin-top: 6px; font-size: 12px; color: #9ca3af; }
  .body { padding: 18px 22px 22px; font-size: 14px; color: #1f2937; line-height: 1.7; }
  h2 { font-size: 15px; margin: 16px 0 8px; padding-left: 9px; border-left: 3px solid #2563eb;
       color: #111827; }
  h3 { font-size: 14px; margin: 14px 0 6px; color: #374151; }
  p { margin: 6px 0; }
  hr { border: none; border-top: 1px solid #e5e7eb; margin: 14px 0; }
  .gap { height: 8px; }
  .row { margin: 6px 0; padding: 8px 12px; background: #f9fafb; border-radius: 8px;
         border: 1px solid #eef0f3; }
  .row .code { font-family: Consolas, Menlo, monospace; font-size: 12px; color: #6b7280;
               margin-right: 8px; }
  .row .name { font-weight: 600; }
  .row .detail { display: block; margin-top: 3px; color: #374151; }
  .row.up .detail { color: #dc2626; }
  .row.down .detail { color: #16a34a; }
  .foot { padding: 12px 22px 18px; font-size: 12px; color: #9ca3af; border-top: 1px solid #f0f0f0; }
</style>
</head>
<body>
  <div class="card">
    <div class="head">
      <h1>%s</h1>
      <div class="sub">生成时间 %s</div>
    </div>
    <div class="body">
%s
    </div>
    <div class="foot">此邮件由 a-share-analysis-cloud 自动发送，请勿直接回复。</div>
  </div>
</body>
</html>
""" % (_esc(title), _esc(title), formatdate(localtime=True), body)


class Notifier:
    def __init__(self, config: dict):
        n = config.get("notify", {}) or {}
        self.channel = (n.get("channel") or "none").lower()
        self.serverchan_key = n.get("serverchan_key", "")
        self.pushplus_token = n.get("pushplus_token", "")
        self.wecom_webhook = n.get("wecom_webhook", "")
        # 邮件配置
        self.mail_to = n.get("mail_to", "316945875@qq.com")
        self.mail_from = n.get("mail_from") or n.get("smtp_user") or self.mail_to
        self.smtp_host = n.get("smtp_host", "smtp.qq.com")
        self.smtp_port = int(n.get("smtp_port", 465))
        self.smtp_user = n.get("smtp_user") or self.mail_from
        self.smtp_password = n.get("smtp_password") or os.environ.get("ASTOCK_SMTP_PASSWORD", "")
        self.smtp_ssl = bool(n.get("smtp_ssl", True))

    def send(self, title: str, content: str = "", html_body: str = None) -> None:
        try:
            if self.channel == "email":
                self.send_email(title, content, html_body)
            elif self.channel == "serverchan" and self.serverchan_key:
                requests.post("https://sctapi.ftqq.com/" + self.serverchan_key + ".send",
                              data={"title": title, "desp": content or title}, timeout=10)
                log.info("serverchan sent: %s", title)
            elif self.channel == "pushplus" and self.pushplus_token:
                requests.post("https://www.pushplus.plus/send",
                              json={"token": self.pushplus_token, "title": title,
                                    "content": content or title, "template": "txt"}, timeout=10)
                log.info("pushplus sent: %s", title)
            elif self.channel == "wecom" and self.wecom_webhook:
                requests.post(self.wecom_webhook, json={"msgtype": "text",
                              "text": {"content": title + "\n" + content}}, timeout=10)
                log.info("wecom sent: %s", title)
            else:
                log.info("[notify off] %s | %s", title, content)
        except Exception as e:
            log.warning("notify failed: %s", e)

    def send_email(self, title: str, content: str = "", html_body: str = None) -> bool:
        if not self.smtp_password:
            log.warning("邮件通知未配置 smtp_password（QQ 邮箱授权码），跳过: %s", title)
            return False
        recipients = [r.strip() for r in str(self.mail_to).split(",") if r.strip()]
        if not recipients:
            log.warning("邮件通知未配置收件人，跳过: %s", title)
            return False
        msg = EmailMessage()
        msg["Subject"] = title
        msg["From"] = formataddr((str(title), self.mail_from))
        msg["To"] = ", ".join(recipients)
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid()
        text = content or title
        msg.set_content(text)
        msg.add_alternative(html_body or render_email_html(title, text), subtype="html")

        if self.smtp_ssl:
            ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, context=ctx, timeout=20) as s:
                s.login(self.smtp_user, self.smtp_password)
                s.send_message(msg)
        else:
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=20) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(self.smtp_user, self.smtp_password)
                s.send_message(msg)
        log.info("email sent: %s -> %s", title, self.mail_to)
        return True
