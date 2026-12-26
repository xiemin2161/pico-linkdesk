"""五步设备流程状态模型测试。"""
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock

import device_flow_model as device_flow


TOKEN = "a" * 64


def status(**overrides):
    value = {
        "usb": True,
        "usbHint": "",
        "online": False,
        "token": TOKEN,
        "enrolled": False,
        "pairingVerified": False,
        "wifiPairingRevoked": False,
        "wirelessPrepared": False,
        "headsetWirelessReady": False,
        "headsetWifiEnabled": None,
        "autoEnabled": False,
        "autoPending": False,
        "autoToken": TOKEN,
    }
    value.update(overrides)
    return value


def by_id(flow, key):
    return next(step for step in flow["steps"] if step["id"] == key)


class DeviceFlowTests(TestCase):
    def test_every_step_has_both_desktop_and_headset_instructions(self):
        flow = device_flow.describe(status())
        self.assertEqual(flow["version"], 1)
        self.assertEqual([step["number"] for step in flow["steps"]], [1, 2, 3, 4, 5])
        self.assertEqual([step["id"] for step in flow["steps"]],
                         ["usb", "pair", "wireless", "connect", "auto"])
        for step in flow["steps"]:
            self.assertTrue(step["desktop"], step["id"])
            self.assertTrue(step["headset"], step["id"])

    def test_usb_only_allows_pairing_but_not_wifi_or_auto_connection(self):
        flow = device_flow.describe(status())
        self.assertEqual(by_id(flow, "usb")["label"], "已连接")
        pairing = by_id(flow, "pair")
        self.assertEqual((pairing["action"], pairing["button"], pairing["enabled"]),
                         ("pair", "配对", True))
        self.assertEqual(by_id(flow, "wireless")["label"], "等待第 2 步")
        self.assertFalse(by_id(flow, "connect")["enabled"])
        self.assertFalse(by_id(flow, "auto")["enabled"])

    def test_paired_but_unprepared_requires_prepare_before_headset_or_wifi(self):
        flow = device_flow.describe(status(pairingVerified=True), {"paired": True})
        pairing = by_id(flow, "pair")
        self.assertEqual(pairing["label"], "已配对，待准备")
        self.assertEqual((pairing["action"], pairing["button"], pairing["enabled"]),
                         ("prepare", "准备无线调试", True))
        self.assertEqual(by_id(flow, "wireless")["label"], "等待第 2 步")
        self.assertFalse(by_id(flow, "connect")["enabled"])

    def test_prepared_without_headset_wireless_does_not_enable_connect(self):
        flow = device_flow.describe(
            status(pairingVerified=True, wirelessPrepared=True, headsetWifiEnabled=False),
            {"paired": True},
        )
        self.assertEqual(by_id(flow, "pair")["button"], "已配对")
        self.assertEqual(by_id(flow, "wireless")["label"], "未开启")
        self.assertFalse(by_id(flow, "connect")["enabled"])
        self.assertIn("开启无线调试", by_id(flow, "wireless")["headset"])

    def test_already_enabled_headset_is_detected_without_reopening_wireless_debugging(self):
        for paired in (False, True):
            with self.subTest(paired=paired):
                flow = device_flow.describe(
                    status(
                        pairingVerified=paired,
                        wirelessPrepared=paired,
                        headsetWifiEnabled=True,
                        headsetWirelessReady=True,
                    ),
                    {"paired": paired},
                )
                wireless = by_id(flow, "wireless")
                self.assertEqual(wireless["label"], "已开启")
                self.assertTrue(wireless["active"])
                self.assertIn("保持头显无线调试为「已开启」", wireless["headset"])
                self.assertEqual(by_id(flow, "connect")["enabled"], paired)

    def test_switch_on_without_live_tls_service_is_not_reported_as_ready(self):
        flow = device_flow.describe(
            status(
                pairingVerified=True,
                wirelessPrepared=True,
                headsetWifiEnabled=True,
                headsetWirelessReady=False,
            ),
            {"paired": True},
        )
        self.assertEqual(by_id(flow, "wireless")["label"], "正在开启")
        self.assertFalse(by_id(flow, "wireless")["active"])
        self.assertFalse(by_id(flow, "connect")["enabled"])

    def test_ready_headset_enables_connect_only_after_pair_and_prepare(self):
        flow = device_flow.describe(
            status(pairingVerified=True, wirelessPrepared=True, headsetWirelessReady=True),
            {"paired": True},
        )
        connect = by_id(flow, "connect")
        self.assertEqual(connect["label"], "可连接")
        self.assertEqual((connect["action"], connect["button"], connect["enabled"]),
                         ("connect", "连接", True))
        self.assertFalse(by_id(flow, "auto")["enabled"])
        self.assertIn("同一个 Wi-Fi", connect["headset"])

    def test_connected_wifi_is_required_before_auto_reconnect(self):
        flow = device_flow.describe(
            status(
                online=True,
                pairingVerified=True,
                wirelessPrepared=True,
                headsetWirelessReady=True,
                autoToken="",
            ),
            {"paired": True},
        )
        connect = by_id(flow, "connect")
        self.assertEqual(connect["label"], "已连接")
        self.assertEqual((connect["action"], connect["button"], connect["enabled"]),
                         ("disconnect", "断开连接", True))
        auto = by_id(flow, "auto")
        self.assertEqual((auto["action"], auto["button"], auto["enabled"]),
                         ("auto-on", "开启自动重连", True))

    def test_auto_off_keeps_wifi_and_headset_rules_unchanged(self):
        flow = device_flow.describe(
            status(
                online=True,
                pairingVerified=True,
                wirelessPrepared=True,
                headsetWirelessReady=True,
                autoEnabled=True,
            ),
            {"paired": True},
        )
        auto = by_id(flow, "auto")
        self.assertEqual((auto["label"], auto["action"], auto["button"], auto["enabled"]),
                         ("已开启", "auto-off", "关闭自动重连", True))
        self.assertIn("不会断开当前 Wi-Fi", auto["desktop"])
        self.assertIn("手动打开头显助手", auto["headset"])
        self.assertEqual(by_id(flow, "connect")["action"], "disconnect")


    def test_awaiting_confirmation_disables_duplicate_pair_click(self):
        flow = device_flow.describe(status(), {"paired": False, "awaitingConfirmation": True})
        pairing = by_id(flow, "pair")
        self.assertEqual(pairing["label"], "等待确认")
        self.assertEqual((pairing["button"], pairing["enabled"], pairing["loading"]),
                         ("配对", False, True))
        self.assertIn("同意配对", pairing["headset"])

    def test_other_paired_headset_never_reuses_current_usb_permissions(self):
        flow = device_flow.describe(status(), {"paired": True, "headsetToken": "b" * 64})
        pairing = by_id(flow, "pair")
        self.assertEqual(pairing["label"], "未配对")
        self.assertEqual((pairing["action"], pairing["enabled"]), ("pair", True))
        self.assertFalse(by_id(flow, "connect")["enabled"])

    def test_revoked_pairing_allows_repair_but_disables_connective_actions(self):
        flow = device_flow.describe(
            status(
                pairingVerified=True,
                wifiPairingRevoked=True,
                wirelessPrepared=True,
                headsetWirelessReady=True,
                autoEnabled=True,
            ),
            {"paired": True},
        )
        pairing = by_id(flow, "pair")
        self.assertEqual(pairing["label"], "配对已失效")
        self.assertEqual((pairing["action"], pairing["button"], pairing["enabled"]),
                         ("pair", "重新配对", True))
        self.assertIn("重新配对", pairing["desktop"])
        self.assertIn("重新配对", pairing["headset"])
        for key in ("connect", "auto"):
            self.assertFalse(by_id(flow, key)["enabled"], key)

    def test_revoked_pairing_waits_while_headset_confirmation_is_pending(self):
        flow = device_flow.describe(
            status(wifiPairingRevoked=True),
            {"paired": False, "awaitingConfirmation": True},
        )
        pairing = by_id(flow, "pair")
        self.assertEqual(pairing["label"], "等待确认")
        self.assertEqual((pairing["button"], pairing["enabled"], pairing["loading"]),
                         ("重新配对", False, True))

    def test_in_flight_operation_sets_loading_and_blocks_duplicate_actions(self):
        combined = status(
            online=True,
            pairingVerified=True,
            wirelessPrepared=True,
            headsetWirelessReady=True,
        )
        for operation, key, label in (
            ("prepare", "pair", "已配对"),
            ("connect", "connect", "正在连接"),
            ("disconnect", "connect", "正在断开"),
            ("auto-on", "auto", "正在开启"),
        ):
            with self.subTest(operation=operation):
                flow = device_flow.describe(combined, {"paired": True}, operation)
                step = by_id(flow, key)
                self.assertEqual(step["label"], label)
                self.assertTrue(step["loading"])
                self.assertFalse(step["enabled"])

    def test_usb_authorization_problem_is_shown_without_claiming_connected(self):
        flow = device_flow.describe(status(usb=False, usbHint="USB 调试尚未授权。"))
        self.assertEqual(by_id(flow, "usb")["label"], "USB 调试尚未授权")
        self.assertEqual(by_id(flow, "usb")["usbDebuggingStatus"], "USB 调试待授权")
        self.assertFalse(by_id(flow, "pair")["enabled"])
        self.assertIn("允许这台电脑调试", by_id(flow, "usb")["headset"])

    def test_usb_debugging_status_and_device_specific_setup_guidance(self):
        space_pro = device_flow.describe(status(
            usb=False, model="PICO Space Pro", vendor="pico",
            usbDebuggingEnabled=False,
        ))
        step = by_id(space_pro, "usb")
        self.assertEqual(step["usbDebuggingStatus"], "USB 调试未开启")
        self.assertIn("设置 → 系统 → 关于本机", step["headset"])
        self.assertIn("软件版本号", step["headset"])
        self.assertIn("7 次", step["headset"])
        self.assertIn("USB 调试", step["headset"])

        quest = device_flow.describe(status(
            usb=False, model="Quest 3", vendor="quest",
            usbDebuggingEnabled=False,
        ))
        self.assertIn("Meta Horizon", by_id(quest, "usb")["headset"])
        self.assertIn("开发者模式", by_id(quest, "usb")["headset"])
        self.assertIn("设置 → 开发者", by_id(quest, "usb")["headset"])
        self.assertIn("MTP Notification", by_id(quest, "usb")["headset"])
        self.assertNotIn("设置 → 系统 → 开发者", by_id(quest, "usb")["headset"])

        enabled = device_flow.describe(status(
            model="PICO 4", usbDebuggingEnabled=True,
        ))
        self.assertEqual(by_id(enabled, "usb")["usbDebuggingStatus"], "USB 调试已开启")
        self.assertIn("无需重复设置", by_id(enabled, "usb")["headset"])

    def test_unreadable_usb_debugging_setting_is_unknown_not_assumed_enabled(self):
        flow = device_flow.describe(status(
            usb=True, model="PICO Space Pro", vendor="pico",
            usbDebuggingEnabled=None,
        ))
        step = by_id(flow, "usb")
        self.assertEqual(step["label"], "已连接")
        self.assertEqual(step["usbDebuggingStatus"], "USB 调试状态未知")
        self.assertIn("设置 → 系统 → 关于本机", step["headset"])
        self.assertIn("软件版本号", step["headset"])
        self.assertIn("7 次", step["headset"])

    def test_friendly_error_unifies_old_button_and_authorization_copy(self):
        self.assertEqual(
            device_flow.friendly_error("请先在头显助手点击「立即开启」后重试。"),
            "请先在头显助手点击「开启无线调试」后重试。",
        )
        self.assertEqual(
            device_flow.friendly_error("请先连接 Wi-Fi 后再开启无线调试。"),
            "请先将头显连接到 Wi-Fi，再开启无线调试。",
        )
        self.assertIn("第 2 步配对准备", device_flow.friendly_error("当前 Wi-Fi 尚未完成授权。"))
        self.assertIn("第 2 步配对准备", device_flow.friendly_error("当前没有无线调试权限。"))

    def test_desktop_cannot_start_headset_wireless_debugging(self):
        fake = SimpleNamespace(run_logged=Mock(), PairedTLSError=RuntimeError)
        for mode in ("enable", "on"):
            with self.assertRaises(RuntimeError) as raised:
                device_flow.run_action(mode, wireless_module=fake)
            self.assertIn("只能在头显端开启", str(raised.exception))
        fake.run_logged.assert_not_called()

    def test_action_facade_normalizes_low_level_error_and_keeps_advice(self):
        class PairedFailure(RuntimeError):
            def __init__(self, code, message, advice):
                super().__init__(message + advice)
                self.code, self.message, self.advice = code, message, advice

        fake = SimpleNamespace(PairedTLSError=PairedFailure)
        fake.run_logged = Mock(side_effect=PairedFailure(
            "WIFI_TEST", "请先连接 Wi-Fi 后再开启无线调试。", "请重试。"))
        with self.assertRaises(PairedFailure) as raised:
            device_flow.run_action("connect", wireless_module=fake)
        self.assertEqual(raised.exception.code, "WIFI_TEST")
        self.assertEqual(raised.exception.message, "请先将头显连接到 Wi-Fi，再开启无线调试。")
        self.assertEqual(raised.exception.advice, "请重试。")


if __name__ == "__main__":
    main()
