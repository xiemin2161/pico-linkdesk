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
    private static final java.util.Map<Integer, Long> foregroundRetries = new java.util.HashMap<>();
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static final ExecutorService WORKER = Executors.newCachedThreadPool();
    private final java.util.Map<Integer, Running> running = new java.util.HashMap<>();

    private static final class Running {
        final TransferSession session;
        final Runnable timeout;
        Future<?> task;

        Running(TransferSession session, Runnable timeout) {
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
        boolean started = false;
        for (Pairing peer : Pairing.all(context)) {
            started |= start(context, peer);
        }
        return started;
    }

    static void resume(Context context) {
        long now = SystemClock.elapsedRealtime();
        if (lastForegroundCheck >= 0 && now - lastForegroundCheck < 5_000) return;
        lastForegroundCheck = now;
        if (Build.VERSION.SDK_INT < 34) {
            start(context);
            return;
        }
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        for (Pairing peer : Pairing.all(context)) {
            if (!peer.isActive(context)) continue;
            int id = peer.jobId;
            JobInfo pending = scheduler.getPendingJob(id);
            if (pending == null) pending = scheduler.getPendingJob(id + 1);
            if (pending == null) {
                if (start(context, peer)) foregroundRetries.put(id, now);
                continue;
            }
            if (!"等待连接".equals(peer.status(context))) continue;
            Long previous = foregroundRetries.get(id);
            // Allow the existing immediate request time to start before replacing it.
            if (previous != null && now - previous < 30_000) continue;
            int primary = scheduler.getPendingJobReason(id);
            int alternate = scheduler.getPendingJobReason(id + 1);
            if (primary == JobScheduler.PENDING_JOB_REASON_EXECUTING
                    || alternate == JobScheduler.PENDING_JOB_REASON_EXECUTING) continue;
            int reason = pending.getId() == id ? primary : alternate;
            if (reason == JobScheduler.PENDING_JOB_REASON_CONSTRAINT_CONNECTIVITY) continue;
            if (pending.getMaxExecutionDelayMillis() == DEADLINE_MS || pending.getMaxExecutionDelayMillis() == APPROVED_DEADLINE_MS) {
                // A bounded job already has a wake-up scheduled. Only intervene if overdue.
                if (previous == null) {
                    foregroundRetries.put(id, now);
                    continue;
                }
                if (reason == JobScheduler.PENDING_JOB_REASON_CONSTRAINT_MINIMUM_LATENCY) continue;
            }
            // Replace the same pending ID, never enqueue a second poll for this computer.
            foregroundRetries.put(id, now);
            schedule(context, pending.getId(), 0);
        }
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

    static void stop(Context context) {
        for (Pairing peer : Pairing.all(context)) stop(context, peer);
    }

    static void stop(Context context, Pairing peer) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        foregroundRetries.remove(peer.jobId);
        scheduler.cancel(peer.jobId);
        scheduler.cancel(peer.jobId + 1);
    }

    private static Pairing find(Context context, int id) {
        for (Pairing peer : Pairing.all(context)) {
            if (id == peer.jobId || id == peer.jobId + 1) return peer;
        }
        return null;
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
        if (pair == null || !pair.isActive(this)) return false;
        int alternate = id == pair.jobId ? id + 1 : pair.jobId;
        if (running.containsKey(id) || running.containsKey(alternate)) {
            MAIN.post(() -> jobFinished(parameters, true));
            return true;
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
            Running job = new Running(worker, () -> complete(parameters, pair, worker, RETRY_DELAY_MS));
            running.put(id, job);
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
        Running job = running.get(id);
        if (job == null || job.session != worker) return;
        running.remove(id);
        job.stop();
        long now = SystemClock.elapsedRealtime();
        if (delay == RETRY_DELAY_MS && lastForegroundCheck >= 0 && now - lastForegroundCheck < 12_000) {
            delay = 10_000;
        }
        foregroundRetries.put(pair.jobId, now);
        boolean retry = worker.current() && !schedule(this, id == pair.jobId ? id + 1 : pair.jobId, delay);
        jobFinished(parameters, retry);
    }

    @Override
    public boolean onStopJob(JobParameters parameters) {
        int id = parameters.getJobId();
        Running job = running.remove(id);
        if (job != null) job.stop();
        Pairing pair = find(this, id);
        return pair != null && pair.isActive(this);
    }

    @Override
    public void onDestroy() {
        for (Running job : running.values()) job.stop();
        running.clear();
        super.onDestroy();
    }
}
