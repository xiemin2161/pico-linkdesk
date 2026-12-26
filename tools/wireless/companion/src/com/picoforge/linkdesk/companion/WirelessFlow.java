package com.picoforge.linkdesk.companion;

/** 普通版与空间版共用的无线调试界面状态机。 */
public final class WirelessFlow {
    static final String PERMISSION =
            "头显助手尚未完成授权，请用 USB 连接电脑完成第 2 步配对准备后重试。";
    static final String GUIDE =
            "当前 Wi-Fi 尚未获系统允许，请用 USB 连接电脑完成配对准备后重试。";
    static final String WIFI_REQUIRED = "请先将头显连接到 Wi-Fi，再开启无线调试。";
    static final String SERVICE_NOT_READY =
            "无线调试服务未启动，请重试；若仍失败，请重新连接 USB 完成准备。";
    static final String READY = "无线调试已开启，可以在电脑端连接 Wi-Fi。";
    static final String CLOSED = "无线调试已关闭。";
    static final String STARTING = "正在开启无线调试。";
    static final String UNSUPPORTED = "此设备或系统暂不支持助手控制无线调试";

    private WirelessFlow() {}

    public static final class Input {
        public boolean supported;
        public boolean unsupported;
        public Boolean rawEnabled;
        public boolean serviceReady;
        public boolean confirming;
        public boolean connected;
        public boolean rolledBack;
        public boolean serviceProbePending;
        public boolean lastKnownReady;
    }

    public static final class View {
        public final String badge;
        public final String detail;
        public final String actionLabel;
        public final String completionNotice;
        public final boolean actionEnabled;
        public final boolean ready;
        public final boolean waiting;
        public final boolean showGuide;
        public final boolean active;
        public final boolean rememberReady;
        public final boolean clearMemory;
        public final boolean supported;
        public final boolean unsupported;

        private View(String badge, String detail, String actionLabel, String completionNotice,
                     boolean actionEnabled, boolean ready, boolean waiting, boolean showGuide,
                     boolean active, boolean rememberReady, boolean clearMemory,
                     boolean supported, boolean unsupported) {
            this.badge = badge;
            this.detail = detail;
            this.actionLabel = actionLabel;
            this.completionNotice = completionNotice;
            this.actionEnabled = actionEnabled;
            this.ready = ready;
            this.waiting = waiting;
            this.showGuide = showGuide;
            this.active = active;
            this.rememberReady = rememberReady;
            this.clearMemory = clearMemory;
            this.supported = supported;
            this.unsupported = unsupported;
        }
    }

    public static View initial() {
        return new View("正在确认", "正在读取头显无线调试状态。", "开启无线调试", "",
                false, false, false, false, false, false, false, false, false);
    }

    public static View resolve(Input input) {
        boolean supported = input.supported && !input.unsupported;
        boolean waiting = supported && input.confirming;
        boolean rolledBack = !waiting && supported && input.rolledBack;
        boolean rawOn = Boolean.TRUE.equals(input.rawEnabled);
        boolean remembered = supported && !waiting && !rolledBack
                && input.rawEnabled != Boolean.FALSE && input.lastKnownReady
                && (input.rawEnabled == null || input.serviceProbePending);
        boolean ready = supported && !waiting && !rolledBack
                && (input.serviceReady || (rawOn && remembered));
        if (input.unsupported) {
            return new View("暂不支持", UNSUPPORTED, "开启无线调试", "",
                    false, false, false, false, false, false, true, false, true);
        }
        if (!supported) {
            return new View("需要配对准备", PERMISSION, "开启无线调试", "",
                    false, false, false, true, false, false, false, false, false);
        }
        if (waiting) {
            return new View("正在开启", "正在开启，请稍候", "开启无线调试", "",
                    false, false, true, false, false, false, false, true, false);
        }
        if (ready) {
            String detail = input.connected
                    ? "无线调试已连接电脑"
                    : "无线调试服务已就绪，可以在电脑端连接 Wi-Fi";
            return new View("已开启", detail, "关闭无线调试", READY,
                    true, true, false, false, true, input.serviceReady, false, true, false);
        }
        if (rolledBack) {
            return new View("未就绪", GUIDE, "开启无线调试", GUIDE,
                    true, false, false, true, false, false, true, true, false);
        }
        if (rawOn) {
            boolean probeFailed = !input.serviceProbePending && input.lastKnownReady;
            return new View("正在确认", "正在确认无线调试服务", "开启无线调试", "",
                    false, false, false, false, false, false, probeFailed, true, false);
        }
        if (remembered) {
            return new View("已开启", "无线调试服务已就绪，可以在电脑端连接 Wi-Fi", "关闭无线调试", READY,
                    true, true, false, false, true, false, false, true, false);
        }
        if (input.rawEnabled == null && !input.serviceProbePending && input.lastKnownReady) {
            return new View("正在确认", "正在确认无线调试服务", "开启无线调试", "",
                    false, false, false, false, false, false, false, true, false);
        }
        if (input.rawEnabled == null) {
            return new View(input.serviceProbePending ? "正在确认" : "状态未知",
                    input.serviceProbePending ? "正在确认无线调试服务" : "未能读取头显无线调试状态，请稍后重试。",
                    "开启无线调试", "", false, false, false, false, false, false, false, true, false);
        }
        return new View("未开启", "在电脑端完成第 2 步配对准备后，点击开启即可连接",
                "开启无线调试", READY, true, false, false, false, false, false, true, true, false);
    }

    public static String failureMessage(IllegalStateException error) {
        String message = error == null ? null : error.getMessage();
        if (message == null || message.trim().isEmpty()) return SERVICE_NOT_READY;
        if (message.contains("尚未完成授权") || message.contains("没有无线调试权限")) {
            return PERMISSION;
        }
        if (message.contains("Wi-Fi") && message.contains("连接")) return WIFI_REQUIRED;
        return message.trim();
    }
}
