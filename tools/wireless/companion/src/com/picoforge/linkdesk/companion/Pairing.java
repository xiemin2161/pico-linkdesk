package com.picoforge.linkdesk.companion;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.regex.Pattern;

final class Pairing {
    private static final Pattern HEX = Pattern.compile("[0-9a-f]{64}");
    final String host;
    final String pin;
    final String token;
    final String name;
    final int jobId;
    private final String lease;

    private Pairing(String host, String pin, String token, String name, int jobId, String lease) {
        this.host = host;
        this.pin = pin;
        this.token = token;
        this.name = name;
        this.jobId = jobId;
        this.lease = lease;
    }

    static Pairing parse(String host, String pin, String token) {
        if (host == null || !host.matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}")
                || pin == null || token == null || !HEX.matcher(pin).matches() || !HEX.matcher(token).matches()) {
            return null;
        }
        String[] parts = host.split("\\.");
        for (String part : parts) {
            if (Integer.parseInt(part) > 255 || (part.length() > 1 && part.charAt(0) == '0')) {
                return null;
            }
        }
        int first = Integer.parseInt(parts[0]);
        int second = Integer.parseInt(parts[1]);
        boolean local = first == 10 || (first == 172 && second >= 16 && second <= 31)
                || (first == 192 && second == 168);
        return local ? new Pairing(host, pin, token, "", 0, null) : null;
    }

    private static final String PEER_PREFIX = "peer.";
    private static final int FIRST_JOB = 43821;

    private String key(String field) {
        return PEER_PREFIX + pin + "." + field;
    }

    static synchronized List<Pairing> all(Context context) {
        SharedPreferences prefs = settings(context);
        migrate(prefs);
        List<Pairing> peers = new ArrayList<>();
        for (String key : prefs.getAll().keySet()) {
            if (!key.startsWith(PEER_PREFIX) || !key.endsWith(".host")) continue;
            String pin = key.substring(PEER_PREFIX.length(), key.length() - ".host".length());
            Pairing pair = stored(prefs, pin);
            if (pair != null) peers.add(pair);
        }
        peers.sort(java.util.Comparator.comparing(Pairing::label).thenComparing(pair -> pair.pin));
        return peers;
    }

    private static Pairing stored(SharedPreferences prefs, String pin) {
        String prefix = PEER_PREFIX + pin + ".";
        Pairing pair = parse(prefs.getString(prefix + "host", null), pin, prefs.getString(prefix + "token", null));
        if (pair == null) return null;
        return new Pairing(pair.host, pair.pin, pair.token, prefs.getString(prefix + "name", ""),
                prefs.getInt(prefix + "job_id", 0), prefs.getString(prefix + "lease", null));
    }

    private static void migrate(SharedPreferences prefs) {
        if (!prefs.contains("host")) return;
        Pairing legacy = parse(prefs.getString("host", null), prefs.getString("pin", null),
                prefs.getString("token", null));
        SharedPreferences.Editor edit = prefs.edit();
        if (legacy != null && stored(prefs, legacy.pin) == null) {
            legacy.write(edit, FIRST_JOB);
            edit.putInt("next_job_id", FIRST_JOB + 2);
            String received = prefs.getString("received_job", null);
            if (received != null) edit.putString(legacy.key("received_job"), received);
            long contact = prefs.getLong("last_contact", -1);
            if (contact >= 0) edit.putLong(legacy.key("last_contact"), contact);
        }
        edit.remove("host").remove("pin").remove("token").remove("lease")
                .remove("received_job").remove("last_contact").apply();
    }

    static SharedPreferences settings(Context context) {
        return context.getSharedPreferences("direct_link", Context.MODE_PRIVATE);
    }

    static Pairing from(Intent intent) {
        try {
            Pairing pair = parse(intent.getStringExtra("host"), intent.getStringExtra("pin"), intent.getStringExtra("token"));
            if (pair == null) return null;
            String name = cleanName(intent.getStringExtra("computerName"));
            return new Pairing(pair.host, pair.pin, pair.token, name, 0, null);
        } catch (RuntimeException malformedIntent) {
            return null;
        } finally {
            intent.removeExtra("host");
            intent.removeExtra("pin");
            intent.removeExtra("token");
            intent.removeExtra("computerName");
        }
    }

    private static String cleanName(String input) {
        String name = input == null ? "" : input.replaceAll("[\\p{Cc}\\p{Cf}]", "").trim();
        return name.codePointCount(0, name.length()) > 64 ? name.substring(0, name.offsetByCodePoints(0, 64)) : name;
    }

    static synchronized boolean acceptHeartbeat(Context context, String pin, long timestamp, boolean online,
                                                String proof, String encodedName, String nameProof) {
        if (pin == null || !HEX.matcher(pin).matches()) return false;
        SharedPreferences prefs = settings(context);
        migrate(prefs);
        Pairing peer = stored(prefs, pin);
        String key = "heartbeat." + pin;
        if (peer == null || !HeartbeatProof.valid(pin, peer.token, timestamp, online, proof,
                System.currentTimeMillis(), prefs.getLong(key, 0))) return false;
        String name = cleanName(HeartbeatProof.verifiedName(pin, peer.token, timestamp, online, encodedName, nameProof));
        SharedPreferences.Editor edit = prefs.edit().putLong(key, timestamp);
        if (!name.isEmpty() && !name.equals(peer.name)) edit.putString(peer.key("name"), name);
        edit.apply();
        return true;
    }

    static synchronized boolean confirmsPairing(Context context, String pin, String nonce, String proof) {
        if (pin == null || !HEX.matcher(pin).matches()) return false;
        SharedPreferences prefs = settings(context);
        Pairing peer = stored(prefs, pin);
        if (peer == null && pin.equals(prefs.getString("pin", null))) {
            peer = parse(prefs.getString("host", null), pin, prefs.getString("token", null));
        }
        return peer != null && HeartbeatProof.confirmsPairing(pin, peer.token, nonce, proof);
    }

    boolean hasAlias(Context context) {
        return settings(context).contains(key("alias"));
    }

    String displayName(Context context) {
        String alias = settings(context).getString(key("alias"), "");
        if (!alias.isEmpty()) return alias;
        return name.equals(host) || name.matches("[0-9]+([.][0-9]+){3}") ? "" : name;
    }

    boolean rename(Context context, String input) {
        synchronized (Pairing.class) {
            SharedPreferences prefs = settings(context);
            if (!token.equals(prefs.getString(key("token"), null))) return false;
            String alias = cleanName(input);
            if (!input.isEmpty() && alias.isEmpty()) return false;
            SharedPreferences.Editor edit = prefs.edit();
            if (alias.isEmpty()) edit.remove(key("alias"));
            else edit.putString(key("alias"), alias);
            edit.apply();
            return true;
        }
    }

    String label() {
        return name.isEmpty() ? host : name + " · " + host;
    }

    private void write(SharedPreferences.Editor edit, int id) {
        edit.putString(key("host"), host).putString(key("token"), token).putString(key("name"), name)
                .putInt(key("job_id"), id).putString(key("lease"), UUID.randomUUID().toString());
    }

    Pairing save(Context context) {
        synchronized (Pairing.class) {
            SharedPreferences prefs = settings(context);
            migrate(prefs);
            Pairing prior = stored(prefs, pin);
            int id = prior == null ? prefs.getInt("next_job_id", FIRST_JOB) : prior.jobId;
            SharedPreferences.Editor edit = prefs.edit();
            if (prior == null) edit.putInt("next_job_id", id + 2);
            write(edit, id);
            edit.putBoolean(key("active"), true).remove(key("received_job")).remove(key("last_contact"))
                    .remove(key("usb_connected")).apply();
            return stored(prefs, pin);
        }
    }

    static boolean enabled(Context context) {
        for (Pairing peer : all(context)) {
            if (peer.isActive(context)) return true;
        }
        return false;
    }

    static synchronized void setActive(Context context, boolean enabled) {
        SharedPreferences.Editor edit = settings(context).edit();
        for (Pairing pair : all(context)) {
            edit.putBoolean(pair.key("active"), enabled)
                    .putString(pair.key("lease"), UUID.randomUUID().toString()).remove(pair.key("last_contact"))
                    .remove(pair.key("usb_connected"));
        }
        edit.apply();
    }

    Pairing changeActive(Context context, boolean enabled) {
        synchronized (Pairing.class) {
            SharedPreferences prefs = settings(context);
            if (lease == null || !lease.equals(prefs.getString(key("lease"), null))) return null;
            prefs.edit().putBoolean(key("active"), enabled)
                    .putString(key("lease"), UUID.randomUUID().toString())
                    .remove(key("last_contact")).remove(key("usb_connected")).apply();
            return stored(prefs, pin);
        }
    }

    boolean isActive(Context context) {
        synchronized (Pairing.class) {
            SharedPreferences prefs = settings(context);
            return prefs.getBoolean(key("active"), prefs.getBoolean("active", false))
                    && lease != null && lease.equals(prefs.getString(key("lease"), null));
        }
    }

    boolean forget(Context context) {
        synchronized (Pairing.class) {
            SharedPreferences prefs = settings(context);
            if (jobId != prefs.getInt(key("job_id"), 0) || !token.equals(prefs.getString(key("token"), null))) return false;
            SharedPreferences.Editor edit = prefs.edit();
            edit.remove("heartbeat." + pin);
            for (String field : new String[]{"host", "token", "name", "system", "alias", "job_id", "lease", "active", "last_contact", "usb_connected", "received_job"}) {
                edit.remove(key(field));
            }
            edit.apply();
            return true;
        }
    }

    String status(Context context) {
        synchronized (Pairing.class) {
            if (!isActive(context)) return "已断开";
            long contact = settings(context).getLong(key("last_contact"), -1);
            return recentContact(contact, android.os.SystemClock.elapsedRealtime()) ? "已连接" : "等待连接";
        }
    }

    boolean usbConnected(Context context) {
        synchronized (Pairing.class) {
            SharedPreferences prefs = settings(context);
            return isUsbConnected(isActive(context), prefs.getLong(key("last_contact"), -1),
                    android.os.SystemClock.elapsedRealtime(), prefs.getBoolean(key("usb_connected"), false));
        }
    }

    static boolean isUsbConnected(boolean active, long lastContact, long now, boolean reported) {
        return active && reported && recentContact(lastContact, now);
    }

    private static boolean recentContact(long lastContact, long now) {
        long elapsed = now - lastContact;
        return lastContact >= 0 && elapsed >= 0 && elapsed < 30_000;
    }

    static String transferStatusLabel(String status) {
        return "互传" + ("等待连接".equals(status) ? "未连接" : status);
    }

    void contact(Context context, boolean online) {
        contact(context, online, "", "");
    }

    String computerSystem(Context context) {
        return settings(context).getString(key("system"), "");
    }

    void contact(Context context, boolean online, String computerName, String system) {
        contact(context, online, computerName, system, null);
    }

    void contact(Context context, boolean online, String computerName, String system, Boolean usbConnected) {
        synchronized (Pairing.class) {
            if (!isActive(context)) return;
            SharedPreferences.Editor edit = settings(context).edit();
            if (online && ("macOS".equals(system) || "Windows".equals(system))
                    && !system.equals(computerSystem(context))) {
                edit.putString(key("system"), system);
            }
            String reported = cleanName(computerName);
            if (online && !reported.isEmpty() && !reported.equals(host)
                    && !reported.equals(settings(context).getString(key("name"), ""))) {
                edit.putString(key("name"), reported);
            }
            if (online) {
                edit.putLong(key("last_contact"), android.os.SystemClock.elapsedRealtime());
                if (usbConnected == null) edit.remove(key("usb_connected"));
                else edit.putBoolean(key("usb_connected"), usbConnected);
            } else {
                edit.remove(key("last_contact")).remove(key("usb_connected"));
            }
            edit.apply();
        }
    }

    static synchronized void clearContacts(Context context) {
        SharedPreferences.Editor edit = settings(context).edit();
        for (Pairing pair : all(context)) edit.remove(pair.key("last_contact")).remove(pair.key("usb_connected"));
        edit.apply();
    }

    boolean received(Context context, String id) {
        return id.equals(settings(context).getString(key("received_job"), ""));
    }

    void markReceived(Context context, String id) {
        synchronized (Pairing.class) {
            if (isActive(context)) settings(context).edit().putString(key("received_job"), id).commit();
        }
    }
}
