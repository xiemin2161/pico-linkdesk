package com.picoforge.linkdesk.companion;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import java.util.concurrent.TimeUnit;

public final class ReminderJob extends JobService {
    private static final String CHANNEL = "wireless_reminder";
    private static final int NOTICE = 1;
    private static final int CHECK = 1;
    private static final int WAIT_FOR_WIFI = 2;

    private static SharedPreferences preferences(Context context) {
        return context.getSharedPreferences("reminders", MODE_PRIVATE);
    }

    static boolean enabled(Context context) {
        return preferences(context).getBoolean("enabled", false);
    }

    static boolean notificationsAvailable(Context context) {
        NotificationManager notifications = context.getSystemService(NotificationManager.class);
        NotificationChannel channel = notifications.getNotificationChannel(CHANNEL);
        return notifications.areNotificationsEnabled()
                && (channel == null || channel.getImportance() != NotificationManager.IMPORTANCE_NONE);
    }

    static boolean setEnabled(Context context, boolean enabled) {
        if (!enabled) {
            preferences(context).edit().putBoolean("enabled", false).apply();
            JobScheduler scheduler = context.getSystemService(JobScheduler.class);
            scheduler.cancel(CHECK);
            scheduler.cancel(WAIT_FOR_WIFI);
            context.getSystemService(NotificationManager.class).cancel(NOTICE);
            return true;
        }
        if (!scheduleCheck(context)) {
            return false;
        }
        boolean connected = wifiConnected(context);
        preferences(context).edit().putBoolean("enabled", true)
                .putBoolean("wifi_connected", connected).apply();
        if (!connected && !waitForWifi(context)) {
            setEnabled(context, false);
            return false;
        }
        return true;
    }

    private static JobInfo.Builder job(Context context, int id) {
        return new JobInfo.Builder(id, new ComponentName(context, ReminderJob.class))
                .setPersisted(true);
    }

    private static boolean scheduleCheck(Context context) {
        JobInfo info = job(context, CHECK)
                .setPeriodic(TimeUnit.MINUTES.toMillis(15))
                .build();
        return context.getSystemService(JobScheduler.class).schedule(info) == JobScheduler.RESULT_SUCCESS;
    }

    static boolean waitForWifi(Context context) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        if (scheduler.getPendingJob(WAIT_FOR_WIFI) != null) {
            return true;
        }
        NetworkRequest wifi = new NetworkRequest.Builder()
                .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                .build();
        JobInfo info = job(context, WAIT_FOR_WIFI).setRequiredNetwork(wifi).build();
        return scheduler.schedule(info) == JobScheduler.RESULT_SUCCESS;
    }

    private static boolean wifiConnected(Context context) {
        ConnectivityManager connectivity = context.getSystemService(ConnectivityManager.class);
        // The default route can belong to another transport even while Wi-Fi is connected.
        for (Network network : connectivity.getAllNetworks()) {
            NetworkCapabilities capabilities = connectivity.getNetworkCapabilities(network);
            if (capabilities != null && capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                return true;
            }
        }
        return false;
    }

    private static void rememberWifi(Context context, boolean connected) {
        preferences(context).edit().putBoolean("wifi_connected", connected).apply();
    }

    @Override
    public boolean onStartJob(JobParameters parameters) {
        if (!enabled(this)) {
            return false;
        }
        if (parameters.getJobId() == WAIT_FOR_WIFI) {
            if (parameters.getNetwork() == null || !wifiConnected(this)) {
                jobFinished(parameters, true);
                return true;
            }
            rememberWifi(this, true);
            notifyToCheck();
            return false;
        }
        boolean connected = wifiConnected(this);
        if (!connected) {
            waitForWifi(this);
        } else if (!preferences(this).getBoolean("wifi_connected", true)) {
            getSystemService(JobScheduler.class).cancel(WAIT_FOR_WIFI);
            notifyToCheck();
        }
        rememberWifi(this, connected);
        return false;
    }

    @Override
    public boolean onStopJob(JobParameters parameters) {
        return enabled(this);
    }

    private void notifyToCheck() {
        NotificationManager notifications = getSystemService(NotificationManager.class);
        notifications.createNotificationChannel(new NotificationChannel(
                CHANNEL, "无线调试提醒", NotificationManager.IMPORTANCE_DEFAULT));
        if (!notificationsAvailable(this)) {
            return;
        }
        Intent launch = getPackageManager().getLaunchIntentForPackage(getPackageName());
        if (launch == null) return;
        PendingIntent action = PendingIntent.getActivity(this, 0, launch, PendingIntent.FLAG_IMMUTABLE);
        Notification notification = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.stat_notify_sync)
                .setContentTitle("检查头显无线调试")
                .setContentText("在头显系统设置检查无线调试，再到 VR LinkDesk 连接。")
                .setContentIntent(action)
                .setOnlyAlertOnce(true)
                .setAutoCancel(true)
                .build();
        notifications.notify(NOTICE, notification);
    }
}
