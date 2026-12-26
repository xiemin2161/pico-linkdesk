package com.picoforge.linkdesk.companion;

public final class WirelessFlowTest {
    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    private static WirelessFlow.Input input() {
        WirelessFlow.Input input = new WirelessFlow.Input();
        input.supported = true;
        return input;
    }

    public static void main(String[] args) {
        for (String label : new String[]{"已连接", "已配对", "已开启"})
            check(WirelessSettings.badge(label) == WirelessSettings.Badge.SUCCESS, label);
        for (String label : new String[]{"未连接", "未配对", "未开启", "已断开"})
            check(WirelessSettings.badge(label) == WirelessSettings.Badge.OFF, label);
        for (String label : new String[]{"等待连接", "正在开启", "待核验", "状态未知"})
            check(WirelessSettings.badge(label) == WirelessSettings.Badge.WAITING, label);
        WirelessFlow.View initial = WirelessFlow.initial();
        check("正在确认".equals(initial.badge), "初始加载不能误报状态未知");
        check(!initial.actionEnabled, "初始加载时按钮必须禁用");

        WirelessFlow.Input unsupported = input();
        unsupported.unsupported = true;
        WirelessFlow.View blocked = WirelessFlow.resolve(unsupported);
        check("暂不支持".equals(blocked.badge) && !blocked.actionEnabled, "不支持设备必须明确显示且禁用");

        WirelessFlow.Input unpaired = input();
        unpaired.supported = false;
        WirelessFlow.View prepare = WirelessFlow.resolve(unpaired);
        check("需要配对准备".equals(prepare.badge), "权限不足应显示需要配对准备");
        check(prepare.showGuide, "权限不足应提供授权说明");
        check(!prepare.actionEnabled, "权限不足不得继续开启");

        WirelessFlow.Input waiting = input();
        waiting.rawEnabled = Boolean.TRUE;
        waiting.confirming = true;
        WirelessFlow.View starting = WirelessFlow.resolve(waiting);
        check("正在开启".equals(starting.badge), "等待中应显示正在开启");
        check("开启无线调试".equals(starting.actionLabel), "等待中按钮仍显示开启无线调试");
        check(!starting.actionEnabled && starting.waiting, "等待中按钮必须禁用");

        WirelessFlow.Input ready = input();
        ready.rawEnabled = Boolean.TRUE;
        ready.serviceReady = true;
        ready.connected = true;
        WirelessFlow.View on = WirelessFlow.resolve(ready);
        check("已开启".equals(on.badge) && on.ready && on.active, "真实服务就绪后才显示已开启");
        check("关闭无线调试".equals(on.actionLabel) && on.actionEnabled, "已开启后只提供关闭动作");
        check(WirelessFlow.READY.equals(on.completionNotice), "等待完成后应提示已开启");

        WirelessFlow.Input rollback = input();
        rollback.rawEnabled = Boolean.TRUE;
        rollback.rolledBack = true;
        WirelessFlow.View guide = WirelessFlow.resolve(rollback);
        check("未就绪".equals(guide.badge) && guide.showGuide, "系统回滚应显示未就绪和授权说明");
        check(guide.actionEnabled && guide.clearMemory, "回滚后应允许重试并清除旧的已开启记忆");

        WirelessFlow.Input pending = input();
        pending.rawEnabled = Boolean.TRUE;
        pending.serviceProbePending = true;
        WirelessFlow.View confirming = WirelessFlow.resolve(pending);
        check("正在确认".equals(confirming.badge), "服务探测中不能显示状态未知");
        check(!confirming.actionEnabled, "确认服务期间不得重复提交开启");

        WirelessFlow.Input restored = input();
        restored.rawEnabled = Boolean.TRUE;
        restored.serviceProbePending = true;
        restored.lastKnownReady = true;
        WirelessFlow.View remembered = WirelessFlow.resolve(restored);
        check("已开启".equals(remembered.badge) && remembered.ready, "已确认开启后重开应先恢复已开启");
        check(remembered.actionEnabled && "关闭无线调试".equals(remembered.actionLabel),
                "恢复后的已开启状态应允许关闭");

        WirelessFlow.Input failedProbe = input();
        failedProbe.rawEnabled = Boolean.TRUE;
        failedProbe.lastKnownReady = true;
        WirelessFlow.View degraded = WirelessFlow.resolve(failedProbe);
        check("正在确认".equals(degraded.badge) && !degraded.ready, "服务探测失败后不能继续假报已开启");
        check(degraded.clearMemory && !degraded.actionEnabled, "服务探测失败后应清除旧记忆并阻止重复开启");

        WirelessFlow.Input unknownWithMemory = input();
        unknownWithMemory.rawEnabled = null;
        unknownWithMemory.lastKnownReady = true;
        WirelessFlow.View fallback = WirelessFlow.resolve(unknownWithMemory);
        check("已开启".equals(fallback.badge), "系统读取暂时为空时不得把已确认状态降成未知");

        WirelessFlow.Input off = input();
        off.rawEnabled = Boolean.FALSE;
        off.lastKnownReady = true;
        WirelessFlow.View disabled = WirelessFlow.resolve(off);
        check("未开启".equals(disabled.badge) && disabled.actionEnabled, "明确关闭状态应可重新开启");
        check(disabled.clearMemory, "明确关闭状态应清除旧的已开启记忆");

        check(WirelessFlow.PERMISSION.equals(
                WirelessFlow.failureMessage(new IllegalStateException("头显助手尚未完成授权"))),
                "权限不足提示应统一");
        check(WirelessFlow.WIFI_REQUIRED.equals(
                WirelessFlow.failureMessage(new IllegalStateException("请先将头显连接到 Wi-Fi，再开启无线调试。"))),
                "Wi-Fi 提示应统一");
        check(WirelessFlow.SERVICE_NOT_READY.equals(
                WirelessFlow.failureMessage(new IllegalStateException(""))),
                "空异常必须使用稳定的服务未就绪提示");
    }
}
