package com.picoforge.linkdesk.companion;

import android.content.Context;
import android.content.SharedPreferences;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import org.json.JSONArray;

/** The pairing job ID changes on replacement, even for a re-paired computer. */
final class HeadsetLogQueue {
    private static final int LIMIT = 300, BATCH = 32;

    private HeadsetLogQueue() {}

    static void install(Context context) {
        HeadsetOperation.recorder = (op, step) -> {
            synchronized (Pairing.class) {
                Pairing peer = Pairing.current(context);
                String line = HeadsetOperation.emit(op, step, peer == null ? 0 : peer.jobId);
                if (peer == null) return;
                List<String> rows = read(context, peer);
                rows.add(line);
                save(context, peer, rows.subList(Math.max(0, rows.size() - LIMIT), rows.size()));
            }
        };
    }

    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("headset_operations", Context.MODE_PRIVATE);
    }

    private static List<String> read(Context context, Pairing peer) {
        SharedPreferences store = prefs(context);
        String lines = store.getInt("owner", -1) == peer.jobId ? store.getString("lines", "") : "";
        return lines.isEmpty() ? new ArrayList<>() : new ArrayList<>(Arrays.asList(lines.split("\n")));
    }

    private static void save(Context context, Pairing peer, List<String> rows) {
        prefs(context).edit().putInt("owner", peer.jobId).putString("lines", String.join("\n", rows)).apply();
    }

    static List<String> batch(Context context, Pairing peer) {
        synchronized (Pairing.class) {
            if (!peer.isActive(context)) return new ArrayList<>();
            List<String> rows = read(context, peer);
            return rows.subList(0, Math.min(rows.size(), BATCH));
        }
    }

    static void ack(Context context, Pairing peer, List<String> sent, JSONArray ids) {
        if (ids == null || ids.length() > BATCH || sent.isEmpty()) return;
        HashSet<String> confirmed = new HashSet<>();
        for (int i = 0; i < ids.length(); i++) confirmed.add(ids.optString(i, ""));
        synchronized (Pairing.class) {
            if (!peer.isActive(context)) return;
            List<String> rows = read(context, peer);
            if (rows.removeIf(line -> sent.contains(line) && line.startsWith("v=1 id=")
                    && line.length() >= 43 && confirmed.contains(line.substring(7, 43)))) {
                save(context, peer, rows);
            }
        }
    }
}
