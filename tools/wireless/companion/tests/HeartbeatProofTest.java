package com.picoforge.linkdesk.companion;

public final class HeartbeatProofTest {
    public static void main(String[] args) {
        String pin = "a".repeat(64), token = "b".repeat(64);
        String nonce = "c".repeat(64);
        String confirmation = "c3917e4fc0158c3fabf02f845ed8f219260c290cdfec2074a6754f1ec75d7ab3";
        if (!HeartbeatProof.confirmsPairing(pin, token, nonce, confirmation)
                || HeartbeatProof.confirmsPairing(token, token, nonce, confirmation)
                || HeartbeatProof.confirmsPairing(pin, pin, nonce, confirmation)
                || HeartbeatProof.confirmsPairing(pin, token, "d".repeat(64), confirmation)
                || HeartbeatProof.confirmsPairing(pin, token, nonce, "0".repeat(64))
                || HeartbeatProof.confirmsPairing(pin, token, "c", confirmation)
                || HeartbeatProof.confirmsPairing(pin, token, null, confirmation))
            throw new AssertionError("Pairing confirmation validation");
        String proof = "3b2e7e294e2e8ba0d5394418722dcfd5daca543d83ac67b1448b89d5fb4051d8";
        long t = 1800000000123L;
        if (!HeartbeatProof.valid(pin, token, t, true, proof, t + 30000, 0)
                || HeartbeatProof.valid(pin, token, t, true, proof, t, t)
                || HeartbeatProof.valid(pin, token, t, true, proof, t - 30001, 0)
                || HeartbeatProof.valid(pin, token, t, false, proof, t, 0)
                || HeartbeatProof.valid(token, token, t, true, proof, t, 0)
                || HeartbeatProof.valid(pin, pin, t, true, proof, t, 0))
            throw new AssertionError("Wireless heartbeat validation");
        String encoded = "5a6i5Y6FIOeUteiEkQ";
        String nameProof = "c41b8245ba566fa97c9dde5d2d02c31d86cc0ed8fcb731ff8d79ef7f55eca88f";
        if (!"客厅 电脑".equals(HeartbeatProof.verifiedName(pin, token, t, true, encoded, nameProof))
                || !HeartbeatProof.verifiedName(pin, token, t, true, "dGFtcGVyZWQ", nameProof).isEmpty()
                || !HeartbeatProof.verifiedName(pin, token, t, false, encoded, nameProof).isEmpty()
                || !HeartbeatProof.verifiedName(pin, token, t, true, encoded, proof).isEmpty()
                || !HeartbeatProof.verifiedName(pin, token, t, true, null, null).isEmpty())
            throw new AssertionError("Wireless heartbeat name validation");
    }
}
