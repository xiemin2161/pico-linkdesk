package com.picoforge.linkdesk.companion;

import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.util.Base64;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

final class HeartbeatProof {
    static boolean confirmsPairing(String pin, String token, String nonce, String proof) {
        return pairingAction("Confirmation", pin, token, nonce, proof);
    }

    static boolean releasesPairing(String pin, String token, String nonce, String proof) {
        return pairingAction("Release", pin, token, nonce, proof);
    }

    private static boolean pairingAction(String action, String pin, String token, String nonce, String proof) {
        if (pin == null || !pin.matches("[0-9a-f]{64}") || nonce == null
                || !nonce.matches("[0-9a-f]{64}") || token == null || !token.matches("[0-9a-f]{64}")) return false;
        return matches(token, "VRLinkDeskPairing" + action + "/v1\n" + pin + "\n" + nonce, proof);
    }

    static boolean valid(String pin, String token, long timestamp, boolean online,
                         String proof, long now, long previous) {
        if (timestamp <= previous || timestamp < now - 30_000 || timestamp > now + 30_000
                || proof == null) return false;
        return matches(token, payload(pin, timestamp, online), proof);
    }

    static boolean stopsWireless(String pin, String token, long timestamp, String proof, long now, long previous) {
        return timestamp > previous && timestamp >= now - 30_000 && timestamp <= now + 30_000
                && matches(token, "VRLinkDeskWirelessStop/v1\n" + pin + "\n" + timestamp, proof);
    }

    static String verifiedName(String pin, String token, long timestamp, boolean online,
                               String encoded, String proof) {
        if (encoded == null || !encoded.matches("[A-Za-z0-9_-]{1,342}")
                || !matches(token, payload(pin, timestamp, online) + "\n" + encoded, proof)) return "";
        try {
            byte[] bytes = Base64.getUrlDecoder().decode(encoded);
            return StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString();
        } catch (IllegalArgumentException | CharacterCodingException invalid) {
            return "";
        }
    }

    private static String payload(String pin, long timestamp, boolean online) {
        return "VRLinkDeskWirelessHeartbeat/v1\n" + pin + "\n" + timestamp + "\n" + online;
    }

    private static boolean matches(String token, String message, String proof) {
        if (proof == null || !proof.matches("[0-9a-f]{64}")) return false;
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(token.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            byte[] supplied = new byte[32];
            for (int i = 0; i < supplied.length; i++)
                supplied[i] = (byte) Integer.parseInt(proof.substring(i * 2, i * 2 + 2), 16);
            return MessageDigest.isEqual(mac.doFinal(message.getBytes(StandardCharsets.UTF_8)), supplied);
        } catch (GeneralSecurityException unavailable) {
            return false;
        }
    }
}
