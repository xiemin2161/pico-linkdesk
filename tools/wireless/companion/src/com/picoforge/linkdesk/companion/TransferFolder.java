package com.picoforge.linkdesk.companion;

import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import java.io.DataInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Objects;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

final class TransferFolder {
    static final long MAX_SIZE = 16L * 1024 * 1024 * 1024;
    private static final int MAX_ENTRIES = 2000;
    private static final int MAX_PARENT_SEGMENTS = 31;
    private static final String PART_PREFIX = ".linkdesk-part-";
    private static final int GRANTS = Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION;
    static final String NAME = "VR LinkDesk";
    private final File inbox;

    TransferFolder(Context context) throws IOException {
        inbox = prepare(context);
    }

    static File inbox(Context context) throws IOException {
        File[] dirs = context.getExternalMediaDirs();
        if (dirs.length == 0 || dirs[0] == null) throw new IOException("头显存储不可用");
        File dir = new File(dirs[0], NAME);
        if (Files.isSymbolicLink(dir.toPath()) || (!dir.isDirectory() && !dir.mkdirs() && !dir.isDirectory()))
            throw new IOException("无法创建 VR LinkDesk 文件夹");
        return dir;
    }

    static synchronized File prepare(Context context) throws IOException {
        File dir = inbox(context);
        android.content.SharedPreferences prefs = Pairing.settings(context);
        String old = prefs.getString("folder", null);
        if (old != null) {
            try { context.getContentResolver().releasePersistableUriPermission(Uri.parse(old), GRANTS); }
            catch (SecurityException | IllegalArgumentException ignored) {}
            prefs.edit().remove("folder").remove("received_job").apply();
        }
        if (!prefs.getBoolean("mediaMigrated", false)) {
            File legacy = new File(context.getFilesDir(), "inbox");
            File[] files = legacy.listFiles();
            if (files == null && legacy.isDirectory()) throw new IOException("旧版 VR LinkDesk 文件夹暂不可读");
            if (files != null) for (File source : files) {
                if (!source.isFile() || Files.isSymbolicLink(source.toPath()) || !validName(source.getName())) continue;
                File target = new File(dir, source.getName());
                if (target.exists()) continue;
                File part = File.createTempFile(PART_PREFIX, ".tmp", dir);
                try {
                    Files.copy(source.toPath(), part.toPath(), java.nio.file.StandardCopyOption.REPLACE_EXISTING);
                    Files.move(part.toPath(), target.toPath());
                } finally { part.delete(); }
            }
            prefs.edit().putBoolean("mediaMigrated", true).apply();
        }
        return dir;
    }

    static void initialize(Context context) {
        new Thread(() -> {
            try { prepare(context); }
            catch (IOException | RuntimeException ignored) { /* Retried when opening or syncing the folder. */ }
        }, "linkdesk-folder").start();
    }

    File temporary() throws IOException { return File.createTempFile(PART_PREFIX, ".tmp", inbox); }
    String folder() { return NAME; }

    static boolean validName(String name) {
        if (name == null || name.isEmpty() || name.equals(".") || name.equals("..")
                || name.startsWith(PART_PREFIX) || !StandardCharsets.UTF_8.newEncoder().canEncode(name)
                || name.getBytes(StandardCharsets.UTF_8).length > 255) {
            return false;
        }
        for (int i = 0; i < name.length(); ++i) {
            char value = name.charAt(i);
            if (value == '/' || value == '\\' || value == ':' || Character.isISOControl(value)) {
                return false;
            }
        }
        return true;
    }

    List<Entry> entries() throws IOException {
        List<Entry> result = new ArrayList<>();
        File[] files = inbox.listFiles();
        if (files == null) throw new IOException("无法读取 VR LinkDesk 文件夹");
        for (File file : files) {
            if (file.isFile() && !Files.isSymbolicLink(file.toPath()) && validEntry(file.getName(), file.length())) {
                result.add(new Entry(file.getName(), file.length(), file));
                if (result.size() == MAX_ENTRIES) break;
            }
        }
        result.sort(Comparator.comparing(entry -> entry.name));
        return result;
    }

    List<Entry> transferEntries() throws IOException {
        return transferEntries(inbox);
    }

    static List<Entry> transferEntries(File root) throws IOException {
        List<Entry> files = new ArrayList<>();
        collect(root, new ArrayList<>(), files);
        return files;
    }

    private static void collect(File dir, List<String> parents, List<Entry> files) throws IOException {
        if (!Files.isDirectory(dir.toPath(), LinkOption.NOFOLLOW_LINKS)) throw new IOException("目录不可用");
        File[] children = dir.listFiles();
        if (children == null) throw new IOException("无法读取互传目录");
        java.util.Arrays.sort(children, Comparator.comparing(File::getName));
        for (File child : children) {
            if (files.size() >= MAX_ENTRIES) break;
            String name = child.getName();
            if (!validName(name) || Files.isSymbolicLink(child.toPath())) continue;
            if (child.isFile() && validEntry(name, child.length())) {
                files.add(new Entry(name, child.length(), child, parents));
            } else if (child.isDirectory() && parents.size() < MAX_PARENT_SEGMENTS) {
                parents.add(name);
                collect(child, parents, files);
                parents.remove(parents.size() - 1);
            }
        }
    }

    static JSONObject manifest(String folder, List<Entry> entries) throws JSONException {
        JSONArray files = new JSONArray();
        for (Entry entry : entries) {
            files.put(new JSONObject().put("id", entry.id).put("name", entry.name).put("size", entry.size)
                    .put("modified", entry.modified).put("directories", new JSONArray(entry.parents)));
        }
        return new JSONObject().put("folder", folder).put("files", files).put("folders", true).put("canDelete", true);
    }

    private static boolean validEntry(String name, long size) {
        return validName(name) && size >= 0 && size <= MAX_SIZE;
    }

    static List<String> directories(JSONObject job) throws IOException {
        if (!job.has("directories")) return java.util.Collections.emptyList();
        Object raw = job.opt("directories");
        if (!(raw instanceof JSONArray) || ((JSONArray) raw).length() > MAX_PARENT_SEGMENTS) {
            throw new IOException("目录路径无效");
        }
        JSONArray segments = (JSONArray) raw;
        List<String> path = new ArrayList<>(segments.length());
        for (int i = 0; i < segments.length(); i++) {
            Object segment = segments.opt(i);
            if (!(segment instanceof String) || !validName((String) segment)) {
                throw new IOException("目录名无效");
            }
            path.add((String) segment);
        }
        return path;
    }

    long usableSpace() { return inbox.getUsableSpace(); }

    void publish(File temporary, List<String> directories, String name, boolean mkdir, TransferSession session)
            throws IOException {
        store(inbox.toPath(), temporary.toPath(), directories, name, mkdir, session::requireCurrent);
    }

    static void store(Path inbox, Path temporary, List<String> directories, String name, boolean mkdir)
            throws IOException {
        store(inbox, temporary, directories, name, mkdir, () -> {});
    }

    private interface WriteGuard {
        void check() throws IOException;
    }

    private static void store(Path inbox, Path temporary, List<String> directories, String name, boolean mkdir,
                              WriteGuard guard) throws IOException {
        if (!validName(name) || directories.size() > MAX_PARENT_SEGMENTS) throw new IOException("目标路径无效");
        for (String directory : directories) {
            if (!validName(directory)) throw new IOException("目录名无效");
        }
        Path target;
        FileAlreadyExistsException conflict;
        synchronized (Pairing.class) {
            guard.check();
            if (!Files.isDirectory(inbox, LinkOption.NOFOLLOW_LINKS)) throw new IOException("VR LinkDesk 文件夹路径无效");
            Path parent = inbox;
            for (String directory : directories) {
                parent = parent.resolve(directory);
                createDirectory(parent);
            }
            target = parent.resolve(name);
            if (mkdir) {
                createDirectory(target);
                return;
            }
            try {
                Files.move(temporary, target);
                return;
            } catch (FileAlreadyExistsException existing) {
                if (directories.isEmpty()) throw existing;
                conflict = existing;
            }
        }

        BasicFileAttributes existing = Files.readAttributes(target, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
        if (!existing.isRegularFile() || existing.size() != Files.size(temporary)
                || !sameContents(temporary, target, existing.size(), guard)) throw conflict;

        synchronized (Pairing.class) {
            guard.check();
            BasicFileAttributes now = Files.readAttributes(target, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
            if (!now.isRegularFile() || now.size() != existing.size()
                    || !now.lastModifiedTime().equals(existing.lastModifiedTime())
                    || !Objects.equals(now.fileKey(), existing.fileKey())) throw conflict;
            Files.delete(temporary);
        }
    }

    private static boolean sameContents(Path incoming, Path existing, long size, WriteGuard guard) throws IOException {
        try (DataInputStream first = new DataInputStream(Files.newInputStream(incoming, LinkOption.NOFOLLOW_LINKS));
             DataInputStream second = new DataInputStream(Files.newInputStream(existing, LinkOption.NOFOLLOW_LINKS))) {
            byte[] a = new byte[64 * 1024];
            byte[] b = new byte[a.length];
            for (long remaining = size; remaining > 0;) {
                guard.check();
                int count = (int) Math.min(remaining, a.length);
                first.readFully(a, 0, count);
                second.readFully(b, 0, count);
                for (int i = 0; i < count; i++) {
                    if (a[i] != b[i]) return false;
                }
                remaining -= count;
            }
            return first.read() == -1 && second.read() == -1;
        }
    }

    private static void createDirectory(Path path) throws IOException {
        try {
            Files.createDirectory(path);
        } catch (FileAlreadyExistsException existing) {
            if (!Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS)) throw existing;
        }
    }

    static final class Entry {
        final String name;
        final long size;
        final File local;
        private final long modified;
        final List<String> parents;

        private void validate(File root) throws IOException {
            File parent = root;
            for (String segment : parents) {
                if (!validName(segment)) throw new IOException("目录名无效");
                parent = new File(parent, segment);
                if (!Files.isDirectory(parent.toPath(), LinkOption.NOFOLLOW_LINKS)) throw new IOException("目录已变化");
            }
            if (!validName(name) || !new File(parent, name).equals(local) || Files.isSymbolicLink(local.toPath())
                    || !local.isFile() || local.length() != size || local.lastModified() != modified)
                throw new IOException("文件已变化");
        }
        void remove(Context context) throws IOException {
            removeFrom(inbox(context));
        }
        void removeFrom(File root) throws IOException {
            validate(root);
            Files.delete(local.toPath());
        }
        final String id;

        Entry(String name, long size, File local) {
            this(name, size, local, java.util.Collections.emptyList());
        }

        private Entry(String name, long size, File local, List<String> parents) {
            this.parents = new ArrayList<>(parents);
            this.name = name;
            this.size = size;
            this.local = local;
            modified = local.lastModified();
            try {
                String key = "media:" + String.join("/", parents) + "/" + name + ":" + size + ":" + modified;
                byte[] hash = MessageDigest.getInstance("SHA-256").digest(key.getBytes(StandardCharsets.UTF_8));
                StringBuilder hex = new StringBuilder(hash.length * 2);
                for (byte value : hash) {
                    hex.append(Character.forDigit((value >> 4) & 15, 16))
                            .append(Character.forDigit(value & 15, 16));
                }
                this.id = hex.toString();
            } catch (NoSuchAlgorithmException unavailable) {
                throw new AssertionError(unavailable);
            }
        }

        InputStream open(Context context) throws IOException {
            validate(inbox(context));
            InputStream input = new FileInputStream(local);
            return input;
        }
    }
}
