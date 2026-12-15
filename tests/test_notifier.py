import unittest
from unittest import mock

from monitor.notifier import Notifier, render_email_html


class FakeSMTP:
    sent = []

    def __init__(self, host, port, context=None, timeout=None):
        self.host, self.port = host, port
        self.login_args = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, user, pwd):
        self.login_args = (user, pwd)

    def send_message(self, msg):
        FakeSMTP.sent.append((self.host, self.port, self.login_args, msg))


class TestEmailNotifier(unittest.TestCase):
    def setUp(self):
        FakeSMTP.sent.clear()

    def test_render_html_keeps_line_breaks_and_sections(self):
        html = render_email_html("A股收盘分析 2026-12-15",
                                 "【A股收盘分析 2026-12-15】当日推荐 2 只\n"
                                 "600519 贵州茅台: 当日 +1.23%（收盘 1680.00）\n"
                                 "000001 平安银行: 当日 -0.50%（收盘 10.20）\n"
                                 "\n当日表现：胜率 50%")
        self.assertIn("<h2>【A股收盘分析 2026-12-15】</h2>", html)
        self.assertIn('class="row up"', html)
        self.assertIn('class="row down"', html)
        self.assertIn("<p>当日表现：胜率 50%</p>", html)
        self.assertIn("<title>A股收盘分析 2026-12-15</title>", html)

    def test_render_html_escapes(self):
        html = render_email_html("t", "<script>alert(1)</script>")
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_send_email_multipart(self):
        n = Notifier({"notify": {"channel": "email", "mail_to": "a@b.com",
                                 "smtp_user": "a@b.com", "smtp_password": "x"}})
        with mock.patch("monitor.notifier.smtplib.SMTP_SSL", FakeSMTP):
            n.send("A股测试", "第一行\n600519 贵州茅台: 当日 +1.23%")
        self.assertEqual(len(FakeSMTP.sent), 1)
        host, port, login_args, msg = FakeSMTP.sent[0]
        self.assertEqual((host, port), ("smtp.qq.com", 465))
        self.assertEqual(login_args, ("a@b.com", "x"))
        parts = msg.get_payload()
        self.assertEqual({p.get_content_type() for p in parts}, {"text/plain", "text/html"})

    def test_missing_password_skips(self):
        n = Notifier({"notify": {"channel": "email", "mail_to": "a@b.com"}})
        with mock.patch("monitor.notifier.smtplib.SMTP_SSL", FakeSMTP):
            n.send("t", "c")
        self.assertEqual(FakeSMTP.sent, [])

    def test_serverchan_channel_still_available(self):
        n = Notifier({"notify": {"channel": "serverchan", "serverchan_key": "k"}})
        self.assertEqual(n.channel, "serverchan")


if __name__ == "__main__":
    unittest.main()
