package com.picoforge.linkdesk.companion;

import android.content.Context;
import android.content.pm.PackageManager;
import android.provider.Settings;
import android.net.ConnectivityManager;
import android.net.NetworkCapabilities;

final class Wireless {
    private static final String KEY = "adb_wifi_enabled";

    static boolean supported(Context c) {
        return state(c) == WirelessSupport.State.READY;
    }

    static WirelessSupport.State state(Context c) {
        return WirelessSupport.state(android.os.Build.MODEL, android.os.Build.VERSION.SDK_INT,
                c.checkSelfPermission("android.permission.WRITE_SECURE_SETTINGS") == PackageManager.PERMISSION_GRANTED);
    }

    static boolean enabled(Context c) {
        return Settings.Global.getInt(c.getContentResolver(), KEY, 0) == 1;
    }

    static boolean automatic(Context c) {
        return supported(c) && automaticPreference(c);
    }

    static boolean automaticPreference(Context c) {
        return c.getSharedPreferences("wireless", 0).getBoolean("automatic", true);
    }

    static void setAutomatic(Context c, boolean value) {
        if (!supported(c)) throw new IllegalStateException("请通过 USB 在电脑上设置自动重连。");
        c.getSharedPreferences("wireless", 0).edit().putBoolean("automatic", value).apply();
        if (value) resume(c);
    }

    static void setEnabled(Context c, boolean value) {
        if (!supported(c)) throw new IllegalStateException("请通过 USB 在电脑上设置自动重连。");
        if (value) {
            ConnectivityManager cm = c.getSystemService(ConnectivityManager.class);
            NetworkCapabilities net = cm.getNetworkCapabilities(cm.getActiveNetwork());
            if (net == null || !net.hasTransport(NetworkCapabilities.TRANSPORT_WIFI))
                throw new IllegalStateException("请先连接 Wi-Fi，再按头显系统提示允许无线调试。");
        } else {
            setAutomatic(c, false);
        }
        try {
            if (!Settings.Global.putInt(c.getContentResolver(), KEY, value ? 1 : 0))
                throw new IllegalStateException("系统未接受无线调试设置。");
            if (enabled(c) != value)
                throw new IllegalStateException(value
                        ? "系统尚未确认无线调试，请在头显系统设置中开启无线调试，并允许当前 Wi-Fi 网络后重试。"
                        : "系统尚未确认关闭无线调试，请在头显系统设置中检查。");
        } catch (SecurityException e) {
            throw new IllegalStateException("请重新通过 USB 授权无线调试。");
        }
    }

    static void resume(Context c) {
        if (automatic(c) && !enabled(c)) setEnabled(c, true);
    }
}
