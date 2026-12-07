"""告警通知：微信推送（Server酱 / PushPlus / 企业微信）。"""
import logging
import requests

log = logging.getLogger(__name__)


class Notifier:
    def __init__(self, config: dict):
        n = config.get("notify", {}) or {}
        self.channel = n.get("channel", "none")
        self.serverchan_key = n.get("serverchan_key", "")
        self.pushplus_token = n.get("pushplus_token", "")
        self.wecom_webhook = n.get("wecom_webhook", "")

    def send(self, title: str, content: str = "") -> None:
        try:
            if self.channel == "serverchan" and self.serverchan_key:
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
