"""Offline coverage for alerting, resilience, saved settings and the Windows UI."""
import json
import math
import os
from pathlib import Path
import queue
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import crypto_monitor as cm


class SettingsTests(unittest.TestCase):
    def test_old_settings(self):
        old = {"tokens": [{"identifier": "BTCUSDT", "source": "Auto", "alias": "BTC"}]}
        interval, opacity, theme, tokens = cm.read_settings(old)
        self.assertEqual((interval, opacity, theme), (15, 84, "dark"))
        self.assertEqual((tokens[0].low, tokens[0].high, tokens[0].alias), (None, None, "BTC"))

    def test_portable_settings_do_not_include_runtime_state(self):
        token = cm.TokenSpec("x", "OKX", "ETH-USDT", low=1200, high=3200, price=2000, zone="上限")
        item = token.to_config()
        self.assertEqual(set(item), {"uid", "source", "identifier", "platform", "alias", "low", "high"})
        restored = cm.read_settings({"tokens": [item]})[3][0]
        self.assertEqual((restored.low, restored.high, restored.zone), (1200, 3200, ""))

    def test_invalid_documents_and_duplicate_ids(self):
        item = {"identifier": "BTCUSDT", "source": "Binance"}
        for bad in [None, {}, {"tokens": {}}, {"tokens": [item] * 11}, {"tokens": [item, item]},
                    {"tokens": [{"identifier": ""}]}, {"tokens": [], "interval": 0},
                    {"tokens": [], "opacity": True}, {"tokens": [dict(item, source="other")]}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cm.read_settings(bad)

    def test_limit_validation(self):
        self.assertEqual(cm.parse_limits("  ", "0.00001"), (None, 0.00001))
        for low, high in [(1, 1), (10, 1), (-1, None), (None, 0), ("nan", 6), (True, 1), (1, "inf")]:
            with self.subTest(low=low, high=high), self.assertRaises(ValueError):
                cm.parse_limits(low, high)

    def test_small_price_preserves_exponent(self):
        self.assertEqual(cm.format_price(1e-10), "$1e-10")

    def test_invalid_import_leaves_settings_intact(self):
        app = cm.CryptoMonitorApp.__new__(cm.CryptoMonitorApp)
        app.apply_settings = Mock()
        app.save_config = Mock()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "invalid.json"
            path.write_text('{"tokens":[{"identifier":"A","low":2,"high":1}]}', encoding="utf-8")
            app.root = Mock()
            with patch.object(cm.filedialog, "askopenfilename", return_value=str(path)), \
                    patch.object(cm.messagebox, "showerror") as error:
                app.import_settings()
            error.assert_called_once()
            app.apply_settings.assert_not_called()
            app.save_config.assert_not_called()


class QuoteTests(unittest.TestCase):
    def setUp(self):
        self.token = cm.TokenSpec("x", "Binance", "BTCUSDT", low=90, high=100)
        app = self.app = cm.CryptoMonitorApp.__new__(cm.CryptoMonitorApp)
        app.tokens = [self.token]
        app.result_queue = queue.Queue()
        app.rows = {}
        app.tray_icon = Mock()
        app.root = Mock()
        app.status_var = Mock()
        app.poll_interval = 5
        app.last_age_check = 0
        app.locked = True

    def send(self, price, age=0):
        quote = cm.Quote("Binance", "BTCUSDT", price, 1, time.time() - age)
        self.app.result_queue.put(("quote", self.token, quote))
        self.app.process_queue()

    def test_notify_once_per_zone_including_boundary(self):
        for price in [95, 100, 101, 100, 99, 100, 90, 89]:
            self.send(price)
        self.assertEqual(self.app.tray_icon.notify.call_count, 3)

    def test_previews_do_not_trigger_alerts(self):
        self.app.locked = False
        self.send(110)
        self.app.tray_icon.notify.assert_not_called()
        self.app.locked = True
        self.send(110)
        self.app.tray_icon.notify.assert_called_once()

    def test_old_quotes_and_bad_values_do_not_alert(self):
        self.send(110, age=100)
        self.assertTrue(self.token.stale)
        for price in [0, -1, float("nan"), float("inf")]:
            self.send(price)
            self.assertTrue(self.token.failed)
        self.app.tray_icon.notify.assert_not_called()

    def test_error_preserves_timestamp_then_recovers(self):
        self.send(95)
        stamp = self.token.updated_at
        self.app.result_queue.put(("error", self.token, "offline"))
        self.app.result_queue.put(("wait", self.token, 30))
        self.app.process_queue()
        self.assertEqual(self.token.updated_at, stamp)
        self.assertTrue(self.token.stale)
        self.assertGreater(self.token.retry_at, time.monotonic())
        self.app.fetch_once = Mock()
        self.app.refresh_specs([self.token], False)
        self.app.fetch_once.assert_not_called()
        self.send(99)
        self.assertFalse(self.token.stale)
        self.assertEqual(self.token.retry_at, 0)

    def test_throttle_is_not_a_fresh_quote(self):
        self.send(95)
        stamp = self.token.updated_at
        self.app.result_queue.put(("wait", self.token, 45))
        self.app.process_queue()
        self.assertEqual(self.token.updated_at, stamp)

    def test_delayed_reply_cannot_overwrite_newer_price(self):
        self.send(95)
        self.send(110, age=2)
        self.assertEqual(self.token.price, 95)
        self.app.tray_icon.notify.assert_not_called()

    def test_replaced_watchlist_ignores_old_request(self):
        self.app.tokens = [cm.TokenSpec("x", "Binance", "BTCUSDT")]
        self.send(110)
        self.assertIsNone(self.app.tokens[0].price)

    def test_notification_failure_does_not_stop_ui(self):
        self.app.tray_icon.notify.side_effect = RuntimeError("unavailable")
        self.send(101)
        self.app.root.bell.assert_called_once()
        self.app.root.after.assert_called_once()

    def test_cache_and_long_intervals(self):
        self.token.updated_at = 1000
        self.assertTrue(self.token.is_stale(1031, 1))
        self.assertFalse(self.token.is_stale(1200, 120))
        self.token.resolved_source = "CoinGecko"
        self.assertFalse(self.token.is_stale(1100, 1))
        self.assertTrue(self.token.is_stale(1181, 1))


@unittest.skipUnless(sys.platform == "win32", "Windows desktop integration")
class DesktopTests(unittest.TestCase):
    def test_window_alert_controls_and_export(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(cm, "APP_DIR", Path(folder)), \
                patch.object(cm, "CONFIG_PATH", Path(folder) / "config.json"):
            app = cm.CryptoMonitorApp()
            self.addCleanup(app.root.destroy)
            for name, price, pct in [("BTCUSDT", 84321.55, 2.13), ("ETH-USDT", 2874.29, -1.48)]:
                token = cm.TokenSpec(cm.make_uid("Auto", name, "auto"), "Auto", name, price=price,
                                     change_pct=pct, updated_at=time.time(), status="正常")
                token.history = [price * (1 + pct * (i + 3 * math.sin(i) - 22) / 1800) for i in range(22)] + [price]
                app.tokens.append(token)
            with patch.object(cm, "LimitDialog", return_value=Mock(result=(80000, 90000))):
                app.edit_limits(app.tokens[0])
            app.root.update()
            self.assertEqual(len(app.rows), 2)
            self.assertTrue(app.file_buttons.winfo_ismapped())
            output = Path(folder) / "backup.json"
            with patch.object(cm.filedialog, "asksaveasfilename", return_value=str(output)):
                app.export_settings()
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["tokens"][0]["low"], 80000)
            app.status_var.set("示例数据  ·  2 个监控项")
            app.root.update()
            if os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("MONITOR_PREVIEW") == "1":
                from PIL import ImageGrab
                ImageGrab.grab(window=app.root.winfo_id()).save("preview.png")
            app.root.geometry("300x180")
            app.root.minsize(300, 140)
            app.control_frame.pack_forget()
            app.locked = True
            # Let the same age check as live polling derive the status.
            app.tokens[0].updated_at = time.time() - 300
            app.last_age_check = 0
            app.process_queue()
            app.render_tokens()
            app.root.update()
            change = app.rows[app.tokens[0].uid]["change"]
            self.assertEqual(change.cget("text"), "已过期")
            self.assertTrue(change.winfo_ismapped())
            self.assertGreaterEqual(change.winfo_width(), change.winfo_reqwidth())
