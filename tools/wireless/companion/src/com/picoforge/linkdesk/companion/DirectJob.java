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
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import java.io.EOFException;
import java.io.IOException;
import java.net.SocketException;
import java.net.SocketTimeoutException;
import java.security.GeneralSecurityException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import org.json.JSONException;

public final class DirectJob extends JobService {
    private static final long DEADLINE_MS = 25_000;
    private static final long APPROVED_DEADLINE_MS = 5_000;
    private static final long RENEW_DELAY_MS = 5_000;
    private static final long RETRY_DELAY_MS = 45_000;
    // Updated by the visible panel only. Keep background retries at their normal cadence.
    private static long lastForegroundCheck = -1;
    private static int foregroundRetryId;
    private static long lastForegroundRetry = -1;
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static final ExecutorService WORKER = Executors.newCachedThreadPool();
    private Running running;
    private final java.util.Map<Integer, Revocation> revoking = new java.util.HashMap<>();

    private static final class Revocation { Future<?> task; }

    private static final class Running {
        final JobParameters parameters;
        final TransferSession session;
        final Runnable timeout;
        Future<?> task;

        Running(JobParameters parameters, TransferSession session, Runnable timeout) {
            this.parameters = parameters;
            this.session = session;
            this.timeout = timeout;
        }

        void stop() {
            MAIN.removeCallbacks(timeout);
            if (task != null) task.cancel(true);
            new Thread(session::cancel, "linkdesk-direct-close").start();
        }
    }

    static boolean start(Context context) {
        startRevocations(context);
        Pairing peer = Pairing.current(context);
        return peer != null && start(context, peer);
    }

    static void startRevocations(Context context) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        for (Pairing peer : Pairing.revocations(context)) {
            if (scheduler.getPendingJob(peer.jobId) == null) schedule(context, peer.jobId, 0);
        }
    }

    static void resume(Context context) {
        long now = SystemClock.elapsedRealtime();
        if (lastForegroundCheck >= 0 && now - lastForegroundCheck < 5_000) return;
        lastForegroundCheck = now;
        if (Build.VERSION.SDK_INT < 34) {
            start(context);
            return;
        }
        startRevocations(context);
        Pairing peer = Pairing.current(context);
        if (peer == null || !peer.isActive(context)) return;

        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        int id = peer.jobId;
        JobInfo pending = scheduler.getPendingJob(id);
        if (pending == null) pending = scheduler.getPendingJob(id + 1);
        if (pending == null) {
            if (start(context, peer)) recordForegroundRetry(id, now);
            return;
        }
        if (!"等待连接".equals(peer.status(context))) return;
        long previous = foregroundRetryId == id ? lastForegroundRetry : -1;
        // Allow the existing immediate request time to start before replacing it.
        if (previous >= 0 && now - previous < 30_000) return;
        int primary = scheduler.getPendingJobReason(id);
        int alternate = scheduler.getPendingJobReason(id + 1);
        if (primary == JobScheduler.PENDING_JOB_REASON_EXECUTING
                || alternate == JobScheduler.PENDING_JOB_REASON_EXECUTING) return;
        int reason = pending.getId() == id ? primary : alternate;
        if (reason == JobScheduler.PENDING_JOB_REASON_CONSTRAINT_CONNECTIVITY) return;
        if (pending.getMaxExecutionDelayMillis() == DEADLINE_MS || pending.getMaxExecutionDelayMillis() == APPROVED_DEADLINE_MS) {
            // A bounded job already has a wake-up scheduled. Only intervene if overdue.
            if (previous < 0) {
                recordForegroundRetry(id, now);
                return;
            }
            if (reason == JobScheduler.PENDING_JOB_REASON_CONSTRAINT_MINIMUM_LATENCY) return;
        }
        recordForegroundRetry(id, now);
        schedule(context, pending.getId(), 0);
    }

    private static void recordForegroundRetry(int id, long now) {
        foregroundRetryId = id;
        lastForegroundRetry = now;
    }

    static boolean start(Context context, Pairing peer) {
        return start(context, peer, false);
    }

    static boolean startApproved(Context context, Pairing peer) {
        return start(context, peer, true);
    }

    private static boolean start(Context context, Pairing peer, boolean approved) {
        if (!peer.isActive(context)) return false;
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        return scheduler.getPendingJob(peer.jobId) != null
                || scheduler.getPendingJob(peer.jobId + 1) != null
                || schedule(context, peer.jobId, 0, approved);
    }

    static void stop(Context context, Pairing peer) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        if (foregroundRetryId == peer.jobId) lastForegroundRetry = -1;
        scheduler.cancel(peer.jobId);
        scheduler.cancel(peer.jobId + 1);
    }

    private static Pairing find(Context context, int id) {
        Pairing peer = Pairing.current(context);
        return peer != null && (id == peer.jobId || id == peer.jobId + 1) ? peer : null;
    }

    private static boolean schedule(Context context, int id, long delay) {
        return schedule(context, id, delay, false);
    }

    private static boolean schedule(Context context, int id, long delay, boolean approved) {
        NetworkRequest wifi = new NetworkRequest.Builder()
                .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                .build();
        JobInfo.Builder job = new JobInfo.Builder(id, new ComponentName(context, DirectJob.class))
                .setRequiredNetwork(wifi)
                .setPersisted(true)
                .setMinimumLatency(delay);
        if (delay != RETRY_DELAY_MS) job.setOverrideDeadline(approved ? APPROVED_DEADLINE_MS : DEADLINE_MS);
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        boolean scheduled = scheduler.schedule(job.build()) == JobScheduler.RESULT_SUCCESS;
        if (approved) android.util.Log.i("LinkDeskDirect", "approved job scheduled=" + scheduled + " elapsedMs=" + SystemClock.elapsedRealtime());
        return scheduled;
    }

    @Override
    public boolean onStartJob(JobParameters parameters) {
        android.util.Log.i("LinkDeskDirect", "job started elapsedMs=" + SystemClock.elapsedRealtime());
        int id = parameters.getJobId();
        Pairing pair = find(this, id);
        if (pair == null) {
            Pairing revoked = null;
            for (Pairing pending : Pairing.revocations(this)) if (pending.jobId == id) revoked = pending;
            if (revoked == null) return false;
            Network network = parameters.getNetwork();
            NetworkCapabilities caps = network == null ? null : getSystemService(ConnectivityManager.class).getNetworkCapabilities(network);
            if (caps == null || !caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                schedule(this, id, RETRY_DELAY_MS);
                return false;
            }
            final Pairing pending = revoked;
            Revocation job = new Revocation();
            revoking.put(id, job);
            job.task = WORKER.submit(() -> {
                boolean delivered = deliverRevocation(pending, network);
                MAIN.post(() -> {
                    if (revoking.get(id) != job) return;
                    revoking.remove(id);
                    boolean completed = delivered && Pairing.finishRevocation(this, pending);
                    jobFinished(parameters, !completed);
                });
            });
            return true;
        }
        if (!pair.isActive(this)) return false;
        int alternate = id == pair.jobId ? id + 1 : pair.jobId;
        if (running != null) {
            if (running.session.current()) {
                MAIN.post(() -> jobFinished(parameters, true));
                return true;
            }
            running.stop();
            jobFinished(running.parameters, false);
            running = null;
        }
        Network network = parameters.getNetwork();
        ConnectivityManager connectivity = getSystemService(ConnectivityManager.class);
        NetworkCapabilities capabilities = network == null ? null : connectivity.getNetworkCapabilities(network);
        if (capabilities == null || !capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
            // Initial and renewal deadlines can wake us without Wi-Fi. The fallback has no deadline.
            if (parameters.isOverrideDeadlineExpired()) schedule(this, alternate, RETRY_DELAY_MS);
            else MAIN.post(() -> jobFinished(parameters, true));
            return !parameters.isOverrideDeadlineExpired();
        }
        try {
            TransferSession worker = new TransferSession(this, pair, network);
            Running job = new Running(parameters, worker, () -> complete(parameters, pair, worker, RETRY_DELAY_MS));
            running = job;
            MAIN.postDelayed(job.timeout, TransferSession.MAX_RUNTIME_MS);
            job.task = WORKER.submit(() -> {
                long nextDelay = pollSession(pair, worker);
                MAIN.post(() -> complete(parameters, pair, worker, nextDelay));
            });
        } catch (GeneralSecurityException unavailable) {
            MAIN.post(() -> jobFinished(parameters, true));
        }
        return true;
    }

    private boolean deliverRevocation(Pairing pair, Network network) {
        PinnedConnection client = null;
        javax.net.ssl.HttpsURLConnection connection = null;
        try {
            client = new PinnedConnection(pair, network);
            connection = client.post("/v1/revoke-pairing", new org.json.JSONObject());
            int status = connection.getResponseCode();
            if (status == 401) return true;
            if (status != 200) return false;
            try (java.io.InputStream input = connection.getInputStream()) {
                byte[] bytes = new byte[1025];
                int count = 0, n;
                while (count < bytes.length && (n = input.read(bytes, count, bytes.length - count)) != -1) count += n;
                return count <= 1024 && new org.json.JSONObject(new String(bytes, 0, count, java.nio.charset.StandardCharsets.UTF_8)).optBoolean("ok", false);
            }
        } catch (IOException | GeneralSecurityException | JSONException failure) {
            return false;
        } finally {
            if (client != null && connection != null) client.finish(connection);
        }
    }

    private long pollSession(Pairing pair, TransferSession worker) {
        boolean retried = false;
        while (worker.canPoll()) {
            try {
                worker.poll();
                android.util.Log.i("LinkDeskDirect", "poll completed elapsedMs=" + SystemClock.elapsedRealtime());
                retried = false;
            } catch (IOException failure) {
                android.util.Log.i("LinkDeskDirect", "poll failed elapsedMs=" + SystemClock.elapsedRealtime());
                pair.contact(this, false);
                if (retried || !isTransient(failure) || !worker.canPoll()) return RETRY_DELAY_MS;
                retried = true;
                // Poll for a new job. The desktop never reassigns an already-issued transfer.
                try {
                    Thread.sleep(8_000);
                } catch (InterruptedException stopped) {
                    Thread.currentThread().interrupt();
                    break;
                }
            } catch (JSONException | RuntimeException failure) {
                pair.contact(this, false);
                return RETRY_DELAY_MS;
            }
        }
        return retried ? RETRY_DELAY_MS : RENEW_DELAY_MS;
    }

    private static boolean isTransient(IOException failure) {
        for (Throwable cause = failure; cause != null; cause = cause.getCause()) {
            if (cause instanceof SocketException || cause instanceof SocketTimeoutException
                    || cause instanceof EOFException) {
                return true;
            }
        }
        return false;
    }

    private void complete(JobParameters parameters, Pairing pair, TransferSession worker, long delay) {
        int id = parameters.getJobId();
        Running job = running;
        if (job == null || job.session != worker) return;
        running = null;
        job.stop();
        long now = SystemClock.elapsedRealtime();
        if (delay == RETRY_DELAY_MS && lastForegroundCheck >= 0 && now - lastForegroundCheck < 12_000) {
            delay = 10_000;
        }
        recordForegroundRetry(pair.jobId, now);
        boolean retry = worker.current() && !schedule(this, id == pair.jobId ? id + 1 : pair.jobId, delay);
        jobFinished(parameters, retry);
    }

    @Override
    public boolean onStopJob(JobParameters parameters) {
        int id = parameters.getJobId();
        Running job = running;
        if (job != null && job.parameters.getJobId() == id) {
            running = null;
            job.stop();
            return job.session.current();
        }
        Revocation revocation = revoking.remove(id);
        if (revocation != null) {
            if (revocation.task != null) revocation.task.cancel(true);
            return true;
        }
        return false;
    }

    @Override
    public void onDestroy() {
        if (running != null) running.stop();
        running = null;
        for (Revocation task : revoking.values()) if (task.task != null) task.task.cancel(true);
        revoking.clear();
        super.onDestroy();
    }
}
