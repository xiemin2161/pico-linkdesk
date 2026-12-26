package com.picoforge.linkdesk.companion;

import android.util.Log;
import java.util.Locale;
import java.util.UUID;
import java.util.EnumMap;
import java.util.function.BiConsumer;

final class HeadsetOperation {
    enum Op {
        WIRELESS_MANUAL_ENABLE, WIRELESS_MANUAL_DISABLE, WIRELESS_AUTOMATIC_ENABLE,
        WIRELESS_AUTO_PREFERENCE_ON, WIRELESS_AUTO_PREFERENCE_OFF, WIRELESS_DESKTOP_PAUSE,
        WIRELESS_OPEN_SETTINGS, WIRELESS_DISCONNECT, PAIR, PAIR_REMOVE, PAIR_MIGRATION, PAIR_KEEP,
        COMPUTER_LIST, COMPUTER_RENAME, COMPUTER_RESET_NAME, ASSISTANT_CONNECT, ASSISTANT_DISCONNECT, ASSISTANT_STOP_RETRY,
        AWAKE_ENABLE, AWAKE_DISABLE, HELP, FILE_LIST, FILE_DETAILS, FILE_DELETE, FILE_INSTALL,
        FILE_RECEIVE, FILE_SEND, FILE_REMOTE_DELETE, UPDATE_CHECK, UPDATE_DOWNLOAD, UPDATE_INSTALL, PAGE_BACK
    }

    enum Step {
        REQUESTED, PERMISSION_REQUIRED, WIFI_REQUIRED, WRITE_ACCEPTED, WRITE_REJECTED, WAITING,
        SERVICE_READY, SERVICE_UNVERIFIED, ROLLED_BACK, SWITCH_OFF, SWITCH_UNVERIFIED, SAVED,
        FAILED, OPENED, APPROVED, CANCELED, REJECTED, EXPIRED, STARTED, CONNECTED, COMPLETED,
        AVAILABLE, CURRENT, SETTINGS_OPENED
    }

    private HeadsetOperation() {}

    private static final class Group {
        final String id = UUID.randomUUID().toString();
        final long start = System.currentTimeMillis();
        final int owner;
        Step last;
        Group(int owner) { this.owner = owner; }
    }

    private static final EnumMap<Op, Group> pending = new EnumMap<>(Op.class);
    static volatile BiConsumer<Op, Step> recorder;

    static void record(Op operation, Step step) {
        BiConsumer<Op, Step> sink = recorder;
        if (sink == null) emit(operation, step, 0);
        else sink.accept(operation, step);
    }

    static synchronized String emit(Op operation, Step step, int owner) {
        long now = System.currentTimeMillis();
        Group group = pending.get(operation);
        // Saving/removing the binding changes its owner before the final event is logged.
        boolean bindingTransition = operation == Op.PAIR && step == Step.SAVED
                || operation == Op.PAIR_REMOVE && step == Step.COMPLETED;
        if (group == null || (group.owner != owner && !bindingTransition) || now - group.start > 900_000L
                || step == Step.REQUESTED && group.last != Step.APPROVED && group.last != Step.OPENED
                || step == Step.STARTED && group.last != Step.REQUESTED) group = new Group(owner);
        boolean installing = operation == Op.UPDATE_INSTALL || operation == Op.FILE_INSTALL;
        boolean done = step != Step.REQUESTED && step != Step.APPROVED && step != Step.STARTED
                && step != Step.WAITING && step != Step.WRITE_ACCEPTED
                && !(installing && step == Step.PERMISSION_REQUIRED)
                && (step != Step.OPENED || installing);
        group.last = step;
        if (done) pending.remove(operation);
        else pending.put(operation, group);
        String line = "v=1 id=" + UUID.randomUUID()
                + " ts=" + Math.max(now, group.start)
                + " op=" + operation.name().toLowerCase(Locale.ROOT)
                + " step=" + step.name().toLowerCase(Locale.ROOT)
                + " group=" + group.id + " final=" + (done ? 1 : 0) + " start=" + group.start;
        Log.i("LinkDeskHeadsetOps", line);
        return line;
    }
}
