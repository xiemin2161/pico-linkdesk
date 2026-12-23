package com.picoforge.linkdesk.companion;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.SystemClock;
import java.util.HashMap;

public final class WirelessHeartbeat extends BroadcastReceiver {
    // Receiver and Spatial panel both run on the main thread. Never persist across boots.
    private static final HashMap<String, Long> contacts = new HashMap<>();

    static volatile String awakeRevision = "";

    @Override public void onReceive(Context context, Intent intent) {
        if ("com.picoforge.linkdesk.companion.PAIRING_CONFIRMATION".equals(intent.getAction())) {
            if (isOrderedBroadcast() && Pairing.confirmsPairing(context, intent.getStringExtra("pin"),
                    intent.getStringExtra("nonce"), intent.getStringExtra("proof"))) setResultCode(1);
            return;
        }
        // Only invalidate cached state. Never take a setting value from a broadcast.
        if ("com.picoforge.linkdesk.companion.AWAKE_CHANGED".equals(intent.getAction())) {
            awakeRevision = java.util.UUID.randomUUID().toString();
            return;
        }
        String pin = intent.getStringExtra("pin");
        String proof = intent.getStringExtra("proof");
        String stamp = intent.getStringExtra("timestamp");
        if (stamp == null || !stamp.matches("[0-9]{13}") || !intent.hasExtra("online")) return;
        long timestamp = Long.parseLong(stamp);
        boolean online = intent.getBooleanExtra("online", false);
        if (!Pairing.acceptHeartbeat(context, pin, timestamp, online, proof,
                intent.getStringExtra("computerName"), intent.getStringExtra("nameProof"))) return;
        if (online && Wireless.enabled(context)) {
            contacts.put(pin, SystemClock.elapsedRealtime());
        } else contacts.remove(pin);
        if (isOrderedBroadcast()) setResultCode(1);
    }

    static void clear(String pin) { contacts.remove(pin); }

    static boolean connected(String pin) {
        Long last = contacts.get(pin);
        return last != null && SystemClock.elapsedRealtime() - last < 30_000;
    }

    static void reset() { contacts.clear(); }
}
