package com.picoforge.linkdesk.companion;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.provider.Settings;

/**
 * Reopens wireless debugging after Wi-Fi returns or Android resets the switch.
 * Mirrors Auto Wireless Debug for PSP: one retry cycle per Wi-Fi network.
 */
public final class WirelessKeepOnJob extends JobService {
    private static final int NOW = 41;
    private static final int LATER = 42;
    static synchronized void start(Context context) {
        stop(context);
        if (Wireless.automatic(context)) {
            context.getSystemService(JobScheduler.class).schedule(job(context, NOW).build());
        }
    }

    static synchronized void stop(Context context) {
        JobScheduler jobs = context.getSystemService(JobScheduler.class);
        jobs.cancel(NOW);
        jobs.cancel(LATER);
        jobs.cancel(43); // Retire the periodic job from 0.91.1 and 0.92.0 on upgrade.
    }

    private static void waitForChange(Context context) {
        if (!Wireless.automatic(context)) return;
        context.getSystemService(JobScheduler.class).schedule(job(context, LATER)
                .addTriggerContentUri(new JobInfo.TriggerContentUri(
                        Settings.Global.getUriFor("adb_wifi_enabled"), 0))
                .setTriggerContentUpdateDelay(1000)
                .setTriggerContentMaxDelay(5000)
                .build());
    }

    private static JobInfo.Builder job(Context context, int id) {
        NetworkRequest wifi = new NetworkRequest.Builder().clearCapabilities()
                .addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build();
        return new JobInfo.Builder(id, new ComponentName(context, WirelessKeepOnJob.class))
                .setRequiredNetwork(wifi);
    }

    @Override
    public boolean onStartJob(JobParameters parameters) {
        waitForChange(this);
        if (!Wireless.automatic(this) || Wireless.enabled(this) || Wireless.awaitingConfirmation()) {
            return false;
        }
        Network network = parameters.getNetwork();
        if (network == null) return false;
        NetworkCapabilities capabilities = getSystemService(ConnectivityManager.class)
                .getNetworkCapabilities(network);
        if (capabilities == null || !capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI))
            return false;
        long handle = network.getNetworkHandle();
        if (handle != 0 && handle == Wireless.refusedNetwork(this)) return false;
        new Thread(() -> {
            boolean enabled = Wireless.enableAutomatically(this);
            if (handle != 0 && (enabled || Wireless.settingsRequired()))
                Wireless.setRefusedNetwork(this, enabled ? 0 : handle);
            jobFinished(parameters, false);
        }, "linkdesk-wireless-keep-on").start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters parameters) {
        return true;
    }
}
