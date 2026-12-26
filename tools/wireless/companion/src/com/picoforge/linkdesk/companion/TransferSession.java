package com.picoforge.linkdesk.companion;

import static com.picoforge.linkdesk.companion.HeadsetOperation.Op.*;
import static com.picoforge.linkdesk.companion.HeadsetOperation.Step.*;
import static com.picoforge.linkdesk.companion.HeadsetOperation.record;

import android.content.Context;
import android.net.Network;
import android.os.SystemClock;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.List;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONException;
import org.json.JSONObject;

final class TransferSession {
    static final long MAX_RUNTIME_MS = 5 * 60_000;
    private final Context context;
    private final Pairing pairing;
    private final PinnedConnection client;
    private final long deadline = SystemClock.elapsedRealtime() + MAX_RUNTIME_MS;

    TransferSession(Context context, Pairing pairing, Network network) throws GeneralSecurityException {
        this.context = context;
        this.pairing = pairing;
        client = new PinnedConnection(pairing, network);
    }

    boolean current() {
        return pairing.isActive(context);
    }

    boolean canPoll() {
        return !Thread.currentThread().isInterrupted() && current()
                && SystemClock.elapsedRealtime() + 18_000 < deadline;
    }

    void requireCurrent() throws IOException {
        if (Thread.currentThread().isInterrupted() || SystemClock.elapsedRealtime() >= deadline || !current()) {
            throw new IOException("传输已停止");
        }
    }

    void cancel() {
        client.cancel();
    }

    void poll() throws IOException, JSONException {
        requireCurrent();
        TransferFolder folder = new TransferFolder(context);
        List<TransferFolder.Entry> entries = folder.transferEntries();
        requireCurrent();
        Boolean wirelessEnabled = Wireless.readEnabled(context);
        boolean wirelessReady = Wireless.refreshService(wirelessEnabled, false);
        JSONObject response;
        List<String> logs = HeadsetLogQueue.batch(context, pairing);
        HttpsURLConnection poll = client.post("/v1/poll", TransferFolder.manifest(folder.folder(), entries)
                .put("headsetLogs", new org.json.JSONArray(logs))
                .put("companionVersion", CompanionUpdate.current(context))
                .put("awakeRevision", WirelessHeartbeat.awakeRevision)
                .put("wirelessAutomatic", Wireless.automaticPreference(context))
                .put("wirelessEnabled", wirelessEnabled)
                .put("wirelessReady", wirelessReady)
                .put("usbDebuggingEnabled", Wireless.usbDebuggingEnabled(context))
                .put("wirelessStopNonce", Wireless.confirmedStop(context, pairing.pin))
                .put("wirelessSupported", Wireless.supported(context)));
        try {
            expectSuccess(poll);
            response = readJson(poll);
        } finally {
            client.finish(poll);
        }
        requireCurrent();
        HeadsetLogQueue.ack(context, pairing, logs, response.optJSONArray("headsetLogAck"));
        boolean wasConnected = "已连接".equals(pairing.status(context));
        pairing.contact(context, true, response.optString("computerName", ""),
                response.optString("computerSystem", ""), usbConnected(response));
        if (!wasConnected && "已连接".equals(pairing.status(context))) record(ASSISTANT_CONNECT, CONNECTED);
        JSONObject job = response.optJSONObject("job");
        if (job == null) {
            return;
        }
        String id = job.optString("id", "");
        if (!id.matches("[0-9a-f]{16,64}")) {
            throw new IOException("无效的传输任务编号");
        }
        Object rawName = job.opt("name");
        String name = rawName instanceof String ? (String) rawName : null;
        String kind = job.optString("kind", "");
        Object rawSize = job.opt("size");
        long size = rawSize instanceof Integer || rawSize instanceof Long ? ((Number) rawSize).longValue() : -1;
        String path = "/v1/jobs/" + id;
        if (!TransferFolder.validName(name) || size < 0 || size > TransferFolder.MAX_SIZE
                || !("send".equals(kind) || "receive".equals(kind) || "delete".equals(kind))) {
            result(path, false);
            return;
        }
        HeadsetOperation.Op operation = "receive".equals(kind) ? FILE_SEND :
                "delete".equals(kind) ? FILE_REMOTE_DELETE : FILE_RECEIVE;
        record(operation, REQUESTED);
        try {
            Object rawMkdir = job.opt("mkdir");
            if (job.has("mkdir") && !(rawMkdir instanceof Boolean)) throw new IOException("无效的目录任务");
            boolean mkdir = Boolean.TRUE.equals(rawMkdir);
            List<String> directories = TransferFolder.directories(job);
            if (mkdir && size != 0) throw new IOException("目录任务大小必须为零");
            if ("receive".equals(kind)) {
                if (mkdir || !directories.isEmpty()) throw new IOException("不支持从子目录读取文件");
                upload(path, find(entries, job.optString("fileId"), name, size));
                record(operation, COMPLETED);
                return;
            }
            if (!pairing.received(context, id)) {
                if ("delete".equals(kind)) {
                    if (mkdir || !directories.isEmpty()) throw new IOException("删除仅支持清单内的单个文件");
                    TransferFolder.Entry file = find(entries, job.optString("fileId"), name, size);
                    synchronized (Pairing.class) {
                        requireCurrent();
                        file.remove(context);
                    }
                } else {
                    download(folder, path, directories, name, size, mkdir);
                }
                requireCurrent();
                pairing.markReceived(context, id);
            }
        } catch (IOException | RuntimeException error) {
            record(operation, FAILED);
            requireCurrent();
            result(path, false);
            return;
        }
        result(path, true);
        record(operation, COMPLETED);
    }

    static boolean usbConnected(JSONObject response) {
        return Boolean.TRUE.equals(response.opt("usbConnected"));
    }

    private static TransferFolder.Entry find(List<TransferFolder.Entry> entries, String id, String name, long size)
            throws IOException {
        for (TransferFolder.Entry file : entries) {
            if (file.id.equals(id) && file.name.equals(name) && file.size == size) {
                return file;
            }
        }
        throw new IOException("文件不在已授权目录内，或传输前已变动");
    }

    private void download(TransferFolder folder, String path, List<String> directories, String name, long size,
                          boolean mkdir) throws IOException {
        if (size > folder.usableSpace()) {
            throw new IOException("头显可用空间不足");
        }
        File temporary = folder.temporary();
        try {
            HttpsURLConnection connection = client.open("GET", path + "/file");
            try {
                expectSuccess(connection);
                if (connection.getContentLengthLong() != size) {
                    throw new IOException("文件长度不符");
                }
                try (InputStream input = connection.getInputStream();
                     FileOutputStream output = new FileOutputStream(temporary)) {
                    copy(input, output, size);
                    output.getFD().sync();
                }
            } finally {
                client.finish(connection);
            }
            folder.publish(temporary, directories, name, mkdir, this);
        } finally {
            temporary.delete();
        }
    }

    private void upload(String path, TransferFolder.Entry file) throws IOException {
        requireCurrent();
        HttpsURLConnection connection = client.open("PUT", path + "/file");
        try {
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/octet-stream");
            connection.setFixedLengthStreamingMode(file.size);
            try (InputStream input = file.open(context);
                 OutputStream output = connection.getOutputStream()) {
                copy(input, output, file.size);
            }
            requireCurrent();
            expectSuccess(connection);
        } finally {
            client.finish(connection);
        }
    }

    private void result(String path, boolean ok) throws IOException, JSONException {
        requireCurrent();
        JSONObject answer = new JSONObject().put("ok", ok);
        if (ok) {
            try {
                TransferFolder current = new TransferFolder(context);
                answer.put("manifest", TransferFolder.manifest(current.folder(), current.transferEntries()));
            } catch (IOException ignored) {
                // The job is already committed. The next poll can supply the updated list.
            }
        } else {
            answer.put("error", "传输未完成，请检查头显目录权限、可用空间及同名文件。");
        }
        HttpsURLConnection report = client.post(path + "/result", answer);
        try {
            expectSuccess(report);
        } finally {
            client.finish(report);
        }
    }

    void copy(InputStream source, OutputStream destination, long amount) throws IOException {
        byte[] buffer = new byte[64 * 1024];
        long left = amount;
        while (left > 0) {
            requireCurrent();
            int count = source.read(buffer, 0, (int) Math.min(buffer.length, left));
            if (count < 0) {
                throw new IOException("文件传输不完整");
            }
            destination.write(buffer, 0, count);
            left -= count;
        }
        if (source.read() != -1) {
            throw new IOException("文件大小已变化");
        }
        requireCurrent();
    }

    private static void expectSuccess(HttpsURLConnection connection) throws IOException {
        int status = connection.getResponseCode();
        if (status < 200 || status >= 300) {
            throw new IOException("HTTPS request failed: " + status);
        }
    }

    static JSONObject readJson(HttpsURLConnection response) throws IOException, JSONException {
        try (InputStream input = response.getInputStream()) {
            ByteArrayOutputStream output = new ByteArrayOutputStream();
            byte[] bytes = new byte[1024];
            int count;
            while ((count = input.read(bytes)) != -1) {
                if (output.size() + count > 32 * 1024) {
                    throw new IOException("连接响应太大");
                }
                output.write(bytes, 0, count);
            }
            return new JSONObject(new String(output.toByteArray(), StandardCharsets.UTF_8));
        }
    }
}
