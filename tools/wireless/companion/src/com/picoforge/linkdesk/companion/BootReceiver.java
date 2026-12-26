package com.picoforge.linkdesk.companion;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public final class BootReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())
                || Intent.ACTION_MY_PACKAGE_REPLACED.equals(intent.getAction())) {
            Wireless.setRefusedNetwork(context, 0);
            WirelessKeepOnJob.start(context);
            if (Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) return;
            Pairing.clearContacts(context);
            DirectJob.start(context);
            if (ReminderJob.enabled(context)) {
                ReminderJob.waitForWifi(context);
            }
        }
    }
}
