package com.picoforge.linkdesk.companion;

final class WirelessSupport {
    enum State { READY, PERMISSION_REQUIRED, UNSUPPORTED }

    static State state(String model, int sdk, boolean granted) {
        if (sdk < 30) return State.UNSUPPORTED;
        return granted ? State.READY : State.PERMISSION_REQUIRED;
    }
}
