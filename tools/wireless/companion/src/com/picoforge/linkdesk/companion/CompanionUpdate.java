package com.picoforge.linkdesk.companion;

import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import java.io.*;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONArray;
import org.json.JSONObject;

public final class CompanionUpdate {
    private static final String REPO = "xiemin2161/vr-linkdesk";
    private static final String API = "https://api.github.com/repos/" + REPO + "/releases/latest";
    public final String version;
    private final String url, digest;
    private final long size;

    private CompanionUpdate(String version, String url, String digest, long size) {
        this.version = version;
        this.url = url;
        this.digest = digest;
        this.size = size;
    }

    public static String current(Context context) {
        try {
            return context.getPackageManager().getPackageInfo(context.getPackageName(), 0).versionName;
        } catch (PackageManager.NameNotFoundException e) {
            throw new IllegalStateException(e);
        }
    }

    static int code(String version) throws IOException {
        if (!version.matches("(0|[1-9][0-9]{0,2})([.](0|[1-9][0-9]{0,2})){2}")) throw new IOException();
        int value = 0;
        for (String part : version.split("[.]")) value = value * 1000 + Integer.parseInt(part);
        return value;
    }

    static final class NoHeadsetPackage extends IOException {}

    static CompanionUpdate select(JSONObject release, String installed) throws Exception {
        if (release.getBoolean("draft") || release.getBoolean("prerelease")) return null;
        String tag = release.getString("tag_name");
        if (!tag.startsWith("v")) throw new IOException();
        String version = tag.substring(1);
        if (code(version) <= code(installed)) return null;
        String name = "VR-LinkDesk-PICO-arm64-" + version + ".apk";
        String url = "https://github.com/" + REPO + "/releases/download/" + tag + "/" + name;
        JSONArray assets = release.getJSONArray("assets");
        for (int i = 0; i < assets.length(); i++) {
            JSONObject asset = assets.getJSONObject(i);
            if (!name.equals(asset.getString("name"))) continue;
            long size = asset.getLong("size");
            String hash = asset.getString("digest");
            if (!url.equals(asset.getString("browser_download_url")) || size <= 0 || size > 256L*1024*1024
                    || !hash.matches("sha256:[a-fA-F0-9]{64}")) throw new IOException();
            return new CompanionUpdate(version, url, hash.substring(7), size);
        }
        throw new NoHeadsetPackage();
    }

    private static void fetch(String location, OutputStream out, long limit, MessageDigest hash) throws Exception {
        URL target = new URL(location);
        long until = System.nanoTime() + (hash == null ? 15L : 180L) * 1000000000L;
        for (int redirects = 0; redirects <= 3; redirects++) {
            String host = target.getHost();
            if (!"https".equals(target.getProtocol()) || target.getUserInfo() != null || target.getPort() != -1
                    || !(hash == null ? "api.github.com".equals(host) : "github.com".equals(host)
                    || "release-assets.githubusercontent.com".equals(host) || "objects.githubusercontent.com".equals(host))) {
                throw new IOException();
            }
            HttpsURLConnection conn = (HttpsURLConnection) target.openConnection();
            try {
                conn.setConnectTimeout(8000);
                conn.setReadTimeout(12000);
                conn.setInstanceFollowRedirects(false);
                conn.setRequestProperty("User-Agent", "VR-LinkDesk-PICO");
                conn.setRequestProperty("Accept-Encoding", "identity");
                int status = conn.getResponseCode();
                if (status == 301 || status == 302 || status == 307 || status == 308) {
                    target = new URL(target, conn.getHeaderField("Location"));
                    continue;
                }
                if (status != 200 || conn.getContentLengthLong() > limit) throw new IOException();
                try (InputStream input = conn.getInputStream()) {
                    long count = 0;
                    byte[] buffer = new byte[65536];
                    for (int n; (n = input.read(buffer)) != -1;) {
                        count += n;
                        if (count > limit || System.nanoTime() > until || Thread.currentThread().isInterrupted())
                            throw new IOException();
                        if (hash != null) hash.update(buffer, 0, n);
                        out.write(buffer, 0, n);
                    }
                    if (hash != null && count != limit) throw new IOException();
                    return;
                }
            } finally {
                conn.disconnect();
            }
        }
        throw new IOException();
    }

    public static CompanionUpdate check(Context context) throws Exception {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        fetch(API, bytes, 2097152, null);
        return select(new JSONObject(bytes.toString(StandardCharsets.UTF_8.name())), current(context));
    }

    private static Signature signer(PackageInfo info) throws IOException {
        if (info == null || info.signingInfo == null) throw new IOException();
        Signature[] signers = info.signingInfo.getApkContentsSigners();
        if (signers == null || signers.length != 1) throw new IOException();
        return signers[0];
    }

    public File download(Context context) throws Exception {
        File folder = new File(context.getCacheDir(), "updates");
        Files.createDirectories(folder.toPath());
        File temp = File.createTempFile("release-", ".apk", folder);
        try {
            MessageDigest hash = MessageDigest.getInstance("SHA-256");
            try (OutputStream stream = new FileOutputStream(temp)) {
                fetch(url, stream, size, hash);
            }
            String actual = String.format(java.util.Locale.ROOT, "%064x", new java.math.BigInteger(1, hash.digest()));
            if (!digest.equalsIgnoreCase(actual)) throw new IOException();
            PackageManager pm = context.getPackageManager();
            PackageInfo installed = pm.getPackageInfo(context.getPackageName(), PackageManager.GET_SIGNING_CERTIFICATES);
            PackageInfo next = pm.getPackageArchiveInfo(temp.getPath(),
                    PackageManager.GET_SIGNING_CERTIFICATES | PackageManager.GET_ACTIVITIES);
            if (next == null || !installed.packageName.equals(next.packageName) || !version.equals(next.versionName)
                    || next.getLongVersionCode() != code(version) || next.getLongVersionCode() <= installed.getLongVersionCode()
                    || !signer(installed).equals(signer(next)) || next.activities == null) throw new IOException();
            boolean spatial = false;
            for (android.content.pm.ActivityInfo activity : next.activities)
                if ((installed.packageName + ".SpatialActivity").equals(activity.name)) spatial = true;
            if (!spatial) throw new IOException();
            File apk = new File(folder, "LinkDesk.apk");
            Files.move(temp.toPath(), apk.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            return apk;
        } finally {
            Files.deleteIfExists(temp.toPath());
        }
    }
}
