package com.picoforge.linkdesk.companion;

final class WirelessSettings {
    enum Badge {
        SUCCESS(0xff106839, 0xffd8f6e4), WAITING(0xff795000, 0xffffe9a0), OFF(0xffae202d, 0xffffe1e4);
        final int ink, fill;
        Badge(int ink, int fill) { this.ink = ink; this.fill = fill; }
    }

    static Badge badge(String value) {
        switch (value) {
            case "已配对": case "已连接": case "已开启": return Badge.SUCCESS;
            case "状态未知": case "需要授权": case "需要配对准备": case "可连接":
                return Badge.WAITING;
            default:
                return value.startsWith("等待") || value.startsWith("正在") || value.startsWith("待")
                        ? Badge.WAITING : Badge.OFF;
        }
    }
    static final String AUTOMATIC_HINT = "头显重启后，打开助手并连上 Wi-Fi，即可自动尝试开启无线调试。";
    static final String FILE_HINT = "通过此文件夹在电脑和头显之间传输文件。";
    static final String COMPUTER_HINT = "在这里查看连接状态，管理配对请到电脑端。";

    static String brief(WirelessFlow.View view) {
        if (view.unsupported) return "此系统暂不支持";
        if (!view.supported) return "请先完成电脑第 2 步";
        if (view.showGuide) return "请查看授权说明";
        if (view.ready) return view.detail.contains("已连接电脑") ? "已连接电脑" : "请在电脑端连接 Wi-Fi";
        if (view.waiting) return "请稍候";
        return view.actionEnabled ? "头显端操作" : "请稍后重试";
    }

    static String automaticNotice(boolean enabled) {
        return enabled ? "已启用自动开启。无线调试是否就绪请查看上方状态。" : "已停用自动开启，当前连接不受影响。";
    }

    static final String INSTRUCTIONS = "开启后，电脑可通过 Wi-Fi 连接头显，无需插线。";
    static final String PERMISSION = WirelessFlow.PERMISSION;
    static final String GUIDE = WirelessFlow.GUIDE;
    static final String SERVICE_NOT_READY = WirelessFlow.SERVICE_NOT_READY;
    static final String READY = WirelessFlow.READY;
}
