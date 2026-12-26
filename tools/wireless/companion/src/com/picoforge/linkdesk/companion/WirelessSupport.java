package com.picoforge.linkdesk.companion;

final class WirelessSupport {
    enum State { READY, PERMISSION_REQUIRED, UNSUPPORTED }
    private static final long RETRY_BASE_MS = 15_000;
    private static final long RETRY_MAX_MS = 300_000;

    static State state(String model, int sdk, boolean granted) {
        if (sdk < 30) return State.UNSUPPORTED;
        return granted ? State.READY : State.PERMISSION_REQUIRED;
    }

    static long nextRetryDelay(boolean kept, long current) {
        if (kept) return RETRY_BASE_MS;
        return Math.min(Math.max(current, RETRY_BASE_MS) * 2, RETRY_MAX_MS);
    }
}
