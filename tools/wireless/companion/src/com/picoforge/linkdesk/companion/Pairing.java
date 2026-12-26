package com.picoforge.linkdesk.companion;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.SystemClock;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.regex.Pattern;

final class Pairing {
    private static final Pattern HEX = Pattern.compile("[0-9a-f]{64}");
    private static final Pattern REVISION = Pattern.compile("[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}");
    private static final long REQUEST_LIFETIME_MS = 120_000;
    static final int REQUEST_READY = 0;
    static final int REQUEST_BOUND = 1;
    static final int REQUEST_MIGRATION = 2;
    static final int REQUEST_STALE = 3;
    static final int REQUEST_REPLACE = 4;
    private static final String BOUND_PIN = "binding_pin";
    private static final String BINDING_CONFLICT = "binding_conflict";
    private static final String BINDING_REVISION = "binding_revision";
    final String host;
    final String pin;
    final String token;
    final String name;
    final int jobId;
    private final String lease;
    private final String requestRevision;
    private final long receivedAt;
    private final boolean replaceExisting;

    private Pairing(String host, String pin, String token, String name, int jobId, String lease) {
        this(host, pin, token, name, jobId, lease, null, -1, false);
    }

    private Pairing(String host, String pin, String token, String name, int jobId, String lease,
                    String requestRevision, long receivedAt, boolean replaceExisting) {
        this.host = host;
        this.pin = pin;
        this.token = token;
        this.name = name;
        this.jobId = jobId;
        this.lease = lease;
        this.requestRevision = requestRevision;
        this.receivedAt = receivedAt;
        this.replaceExisting = replaceExisting;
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
        return readPeers(prefs);
    }

    private static List<Pairing> readPeers(SharedPreferences prefs) {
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
        if (prefs.contains(BINDING_REVISION)) return;
        List<Pairing> peers = readPeers(prefs);
        int nextId = prefs.getInt("next_job_id", FIRST_JOB);
        for (Pairing peer : peers) nextId = Math.max(nextId, peer.jobId + 2);
        for (String key : prefs.getAll().keySet()) {
            if (!key.startsWith("revoked.") || !key.endsWith(".host")) continue;
            try {
                nextId = Math.max(nextId, Integer.parseInt(key.substring(8, key.length() - 5)) + 2);
            } catch (NumberFormatException ignored) { }
        }

        SharedPreferences.Editor edit = prefs.edit();
        Pairing legacy = parse(prefs.getString("host", null), prefs.getString("pin", null),
                prefs.getString("token", null));
        if (legacy != null && stored(prefs, legacy.pin) == null) {
            legacy.write(edit, nextId, prefs.getBoolean("active", false));
            nextId += 2;
            String received = prefs.getString("received_job", null);
            if (received != null) edit.putString(legacy.key("received_job"), received);
            long contact = prefs.getLong("last_contact", -1);
            if (contact >= 0) edit.putLong(legacy.key("last_contact"), contact);
            peers.add(legacy);
        }
        edit.remove("host").remove("pin").remove("token").remove("lease")
                .remove("received_job").remove("last_contact").putInt("next_job_id", nextId);
        edit.putBoolean(BINDING_CONFLICT, peers.size() > 1);
        if (peers.size() == 1) edit.putString(BOUND_PIN, peers.get(0).pin);
        edit.putString(BINDING_REVISION, UUID.randomUUID().toString()).commit();
    }

    static SharedPreferences settings(Context context) {
        return context.getSharedPreferences("direct_link", Context.MODE_PRIVATE);
    }

    private static Pairing current(SharedPreferences prefs) {
        String pin = prefs.getString(BOUND_PIN, null);
        return pin == null ? null : stored(prefs, pin);
    }

    static synchronized Pairing current(Context context) {
        SharedPreferences prefs = settings(context);
        migrate(prefs);
        return current(prefs);
    }

    static synchronized boolean needsSelection(Context context) {
        SharedPreferences prefs = settings(context);
        migrate(prefs);
        return prefs.getBoolean(BINDING_CONFLICT, false);
    }

    static synchronized String revision(Context context) {
        SharedPreferences prefs = settings(context);
        migrate(prefs);
        return prefs.getString(BINDING_REVISION, "");
    }

    static Pairing from(Context context, Intent intent) {
        try {
            Pairing pair = parse(intent.getStringExtra("host"), intent.getStringExtra("pin"), intent.getStringExtra("token"));
            if (pair == null) return null;
            String name = cleanName(intent.getStringExtra("computerName"));
            String sentRevision = intent.getStringExtra("pairingRevision");
            String sentAt = intent.getStringExtra("pairingRequestedAt");
            boolean replaceExisting = intent.getBooleanExtra("replaceExisting", false);
            long received = SystemClock.elapsedRealtime();
            if (intent.hasExtra("pairingRevision") || intent.hasExtra("pairingRequestedAt")) {
                if (sentRevision == null || !REVISION.matcher(sentRevision).matches()
                        || sentAt == null || !sentAt.matches("[0-9]{13}")) return null;
                long age = System.currentTimeMillis() - Long.parseLong(sentAt);
                if (age < -30_000 || age >= REQUEST_LIFETIME_MS) return null;
                received -= Math.max(0, age);
            }
            return new Pairing(pair.host, pair.pin, pair.token, name, 0, null,
                    sentRevision == null ? revision(context) : sentRevision, received, replaceExisting);
        } catch (RuntimeException malformedIntent) {
            return null;
        } finally {
            intent.removeExtra("host");
            intent.removeExtra("pin");
            intent.removeExtra("token");
            intent.removeExtra("computerName");
            intent.removeExtra("pairingRevision");
            intent.removeExtra("pairingRequestedAt");
            intent.removeExtra("replaceExisting");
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
        Pairing peer = current(prefs);
        String key = "heartbeat." + pin;
        if (peer == null || !pin.equals(peer.pin) || !HeartbeatProof.valid(pin, peer.token, timestamp, online, proof,
                System.currentTimeMillis(), prefs.getLong(key, 0))) return false;
        String name = cleanName(HeartbeatProof.verifiedName(pin, peer.token, timestamp, online, encodedName, nameProof));
        SharedPreferences.Editor edit = prefs.edit().putLong(key, timestamp);
        if (!name.isEmpty() && !name.equals(peer.name)) edit.putString(peer.key("name"), name);
        edit.apply();
        return true;
    }

    static synchronized boolean confirmsPairing(Context context, String pin, String nonce, String proof, String host) {
        Pairing peer = current(context);
        return peer != null && peer.pin.equals(pin) && (host == null || peer.host.equals(host))
                && HeartbeatProof.confirmsPairing(pin, peer.token, nonce, proof);
    }

    static synchronized int pairingStatus(Context context, String pin, String nonce, String proof) {
        return pairingStatus(context, pin, nonce, proof, false);
    }

    static synchronized int releasePairing(Context context, String pin, String nonce, String proof) {
        return pairingStatus(context, pin, nonce, proof, true);
    }

    private static int pairingStatus(Context context, String pin, String nonce, String proof, boolean release) {
        if (pin == null || nonce == null || proof == null || !HEX.matcher(pin).matches()
                || !HEX.matcher(nonce).matches() || !HEX.matcher(proof).matches()) return 0;
        if (needsSelection(context)) return 5;
        Pairing current = current(context);
        if (current != null && pin.equals(current.pin) && verifies(current, nonce, proof, release)) {
            return !release || current.forget(context) ? 1 : 0;
        }
        for (Pairing revoked : revocations(context)) {
            if (pin.equals(revoked.pin) && verifies(revoked, nonce, proof, release)) return 2;
        }
        return current == null ? 3 : 4;
    }

    private static boolean verifies(Pairing peer, String nonce, String proof, boolean release) {
        return release ? HeartbeatProof.releasesPairing(peer.pin, peer.token, nonce, proof)
                : HeartbeatProof.confirmsPairing(peer.pin, peer.token, nonce, proof);
    }

    private static String revokedKey(int id, String field) { return "revoked." + id + "." + field; }

    static synchronized List<Pairing> revocations(Context context) {
        SharedPreferences prefs = settings(context);
        List<Pairing> result = new ArrayList<>();
        for (String key : prefs.getAll().keySet()) {
            if (!key.startsWith("revoked.") || !key.endsWith(".host")) continue;
            try {
                int id = Integer.parseInt(key.substring(8, key.length() - 5));
                Pairing pair = parse(prefs.getString(key, null), prefs.getString(revokedKey(id, "pin"), null),
                        prefs.getString(revokedKey(id, "token"), null));
                if (pair != null && id >= FIRST_JOB) result.add(new Pairing(pair.host, pair.pin, pair.token, "", id, null));
            } catch (NumberFormatException ignored) { }
        }
        return result;
    }

    static synchronized boolean finishRevocation(Context context, Pairing pair) {
        SharedPreferences prefs = settings(context);
        if (!pair.token.equals(prefs.getString(revokedKey(pair.jobId, "token"), null))) return true;
        SharedPreferences.Editor edit = prefs.edit();
        for (String field : new String[]{"host", "pin", "token"}) edit.remove(revokedKey(pair.jobId, field));
        return edit.commit();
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
            if (!isBound(context)) return false;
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

    private void write(SharedPreferences.Editor edit, int id, boolean active) {
        edit.putString(key("host"), host).putString(key("token"), token).putString(key("name"), name)
                .putInt(key("job_id"), id).putString(key("lease"), UUID.randomUUID().toString())
                .putBoolean(key("active"), active);
    }

    private String retiredKey() {
        try {
            MessageDigest sha256 = MessageDigest.getInstance("SHA-256");
            byte[] digest = sha256.digest((pin + token).getBytes(StandardCharsets.UTF_8));
            return "retired." + java.util.Base64.getUrlEncoder().withoutPadding().encodeToString(digest);
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    int checkRequest(Context context) {
        synchronized (Pairing.class) {
            SharedPreferences prefs = settings(context);
            migrate(prefs);
            if (prefs.getBoolean(BINDING_CONFLICT, false)) return REQUEST_MIGRATION;
            Pairing prior = current(prefs);
            boolean replacing = prior != null && (!prior.pin.equals(pin) || !prior.token.equals(token));
            if (replacing && !replaceExisting) return REQUEST_BOUND;
            long age = SystemClock.elapsedRealtime() - receivedAt;
            if (!prefs.getString(BINDING_REVISION, "").equals(requestRevision)
                    || age < 0 || age >= REQUEST_LIFETIME_MS || prefs.contains(retiredKey())) return REQUEST_STALE;
            return replacing ? REQUEST_REPLACE : REQUEST_READY;
        }
    }

    boolean replacesCurrent(Context context) {
        synchronized (Pairing.class) {
            SharedPreferences prefs = settings(context);
            migrate(prefs);
            Pairing prior = current(prefs);
            return prior != null && (!prior.pin.equals(pin) || !prior.token.equals(token));
        }
    }

    Pairing save(Context context) {
        synchronized (Pairing.class) {
            int request = checkRequest(context);
            if (request != REQUEST_READY && request != REQUEST_REPLACE) return null;
            SharedPreferences prefs = settings(context);
            Pairing prior = current(prefs);
            boolean replacing = prior != null && (!prior.pin.equals(pin) || !prior.token.equals(token));
            if (prior != null && !replacing && host.equals(prior.host)) return prior;
            int id = prior == null || replacing ? prefs.getInt("next_job_id", FIRST_JOB) : prior.jobId;
            SharedPreferences.Editor edit = prefs.edit();
            if (replacing) prior.retire(edit);
            if (prior == null || replacing) edit.putInt("next_job_id", id + 2);
            write(edit, id, replacing || prior == null || prior.isActive(context));
            if (prior != null && !replacing && name.isEmpty()) edit.putString(key("name"), prior.name);
            edit.putString(BOUND_PIN, pin).putString(BINDING_REVISION, UUID.randomUUID().toString())
                    .remove(key("last_contact")).remove(key("usb_connected"));
            if (!edit.commit()) return null;
            return stored(prefs, pin);
        }
    }

    static boolean enabled(Context context) {
        Pairing peer = current(context);
        return peer != null && peer.isActive(context);
    }

    Pairing changeActive(Context context, boolean enabled) {
        synchronized (Pairing.class) {
            SharedPreferences prefs = settings(context);
            if (!isBound(context) || lease == null || !lease.equals(prefs.getString(key("lease"), null))) return null;
            prefs.edit().putBoolean(key("active"), enabled)
                    .putString(key("lease"), UUID.randomUUID().toString())
                    .remove(key("last_contact")).remove(key("usb_connected")).apply();
            return stored(prefs, pin);
        }
    }

    boolean isBound(Context context) {
        synchronized (Pairing.class) {
            SharedPreferences prefs = settings(context);
            migrate(prefs);
            return pin.equals(prefs.getString(BOUND_PIN, null))
                    && jobId == prefs.getInt(key("job_id"), 0) && token.equals(prefs.getString(key("token"), null));
        }
    }

    boolean isActive(Context context) {
        synchronized (Pairing.class) {
            SharedPreferences prefs = settings(context);
            return isBound(context) && prefs.getBoolean(key("active"), prefs.getBoolean("active", false))
                    && lease != null && lease.equals(prefs.getString(key("lease"), null));
        }
    }

    private void retire(SharedPreferences.Editor edit) {
        edit.putString(revokedKey(jobId, "host"), host)
                .putString(revokedKey(jobId, "pin"), pin)
                .putString(revokedKey(jobId, "token"), token)
                .putBoolean(retiredKey(), true)
                .remove("heartbeat." + pin);
        for (String field : new String[]{"host", "token", "name", "system", "alias", "job_id", "lease", "active",
                "last_contact", "usb_connected", "received_job"}) {
            edit.remove(key(field));
        }
    }

    boolean forget(Context context) {
        synchronized (Pairing.class) {
            if (!isBound(context)) return false;
            SharedPreferences.Editor edit = settings(context).edit();
            retire(edit);
            if (!edit.remove(BOUND_PIN).putString(BINDING_REVISION, UUID.randomUUID().toString()).commit()) return false;
            return true;
        }
    }

    Pairing keep(Context context) {
        synchronized (Pairing.class) {
            if (!needsSelection(context)) return null;
            SharedPreferences prefs = settings(context);
            Pairing selected = stored(prefs, pin);
            if (selected == null || !token.equals(selected.token) || jobId != selected.jobId
                    || !java.util.Objects.equals(lease, selected.lease)) return null;

            SharedPreferences.Editor edit = prefs.edit();
            for (Pairing peer : readPeers(prefs)) {
                if (!peer.pin.equals(pin)) peer.retire(edit);
            }
            edit.putString(BOUND_PIN, pin).remove(BINDING_CONFLICT)
                    .putString(BINDING_REVISION, UUID.randomUUID().toString())
                    .putString(key("lease"), UUID.randomUUID().toString())
                    .remove(key("last_contact")).remove(key("usb_connected"));
            return edit.commit() ? stored(prefs, pin) : null;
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
        Pairing pair = current(context);
        if (pair != null) edit.remove(pair.key("last_contact")).remove(pair.key("usb_connected"));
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
