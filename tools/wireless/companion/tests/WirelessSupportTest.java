package com.picoforge.linkdesk.companion;

public final class WirelessSupportTest {
    public static void main(String[] args) {
        if (WirelessSupport.state("B3110", 36, false) != WirelessSupport.State.PERMISSION_REQUIRED) throw new AssertionError("missing permission");
        if (WirelessSupport.state("B3110", 36, true) != WirelessSupport.State.READY) throw new AssertionError("permission restored");
        if (WirelessSupport.state("B3110", 35, false) != WirelessSupport.State.PERMISSION_REQUIRED) throw new AssertionError("other system permission");
        if (WirelessSupport.state("other", 36, true) != WirelessSupport.State.READY) throw new AssertionError("other model granted permission");
        if (WirelessSupport.state("B3110", 29, true) != WirelessSupport.State.UNSUPPORTED) throw new AssertionError("minimum API");
    }
}
