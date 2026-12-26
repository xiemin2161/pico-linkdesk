package com.picoforge.linkdesk.companion;

public final class WirelessSupportTest {
    public static void main(String[] args) {
        if (WirelessSupport.state("B3110", 36, false) != WirelessSupport.State.PERMISSION_REQUIRED) throw new AssertionError("missing permission");
        if (WirelessSupport.state("B3110", 36, true) != WirelessSupport.State.READY) throw new AssertionError("permission restored");
        if (WirelessSupport.state("B3110", 35, false) != WirelessSupport.State.PERMISSION_REQUIRED) throw new AssertionError("other system permission");
        if (WirelessSupport.state("other", 36, true) != WirelessSupport.State.READY) throw new AssertionError("other model granted permission");
        if (WirelessSupport.state("B3110", 29, true) != WirelessSupport.State.UNSUPPORTED) throw new AssertionError("minimum API");
        if (WirelessSupport.nextRetryDelay(false, 15_000) != 30_000) throw new AssertionError("first retry backoff");
        if (WirelessSupport.nextRetryDelay(false, 30_000) != 60_000) throw new AssertionError("second retry backoff");
        if (WirelessSupport.nextRetryDelay(false, 300_000) != 300_000) throw new AssertionError("retry cap");
        if (WirelessSupport.nextRetryDelay(true, 300_000) != 15_000) throw new AssertionError("successful retry reset");
        if (WirelessSupport.nextRetryDelay(false, 0) != 30_000) throw new AssertionError("minimum backoff");
    }
}
