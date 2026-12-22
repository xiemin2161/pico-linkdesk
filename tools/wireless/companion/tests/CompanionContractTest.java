package com.picoforge.linkdesk.companion;

import java.io.InputStream;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import org.json.JSONObject;

public final class CompanionContractTest {
    public static void main(String[] args) throws Exception {
        String hash = "a".repeat(64);
        check(Pairing.parse("192.168.12.2", hash, hash) != null, "private LAN");
        check(Pairing.parse("172.16.0.1", hash, hash) != null, "RFC1918 boundary");
        check(Pairing.parse("172.32.0.1", hash, hash) == null, "public IP");
        check(Pairing.parse("192.168.01.2", hash, hash) == null, "ambiguous octet");
        check(Pairing.parse("192.168.0.256", hash, hash) == null, "invalid octet");
        check(Pairing.parse("192.168.12.2:43821", hash, hash) == null, "port in host input");
        check(Pairing.parse("192.168.12.2", hash, hash + "0") == null, "token length");
        check(Pairing.parse("192.168.12.2", hash.toUpperCase(), hash) == null, "noncanonical pin");
        check(TransferSession.usbConnected(new JSONObject("{\"usbConnected\":true}")), "USB poll state true");
        check(!TransferSession.usbConnected(new JSONObject("{\"usbConnected\":false}")), "USB poll state false");
        check(!TransferSession.usbConnected(new JSONObject("{\"usbConnected\":\"true\"}")), "USB poll state must be boolean");
        check(Pairing.isUsbConnected(true, 1_000, 1_000, true), "current USB connection");
        check(Pairing.isUsbConnected(true, 1_000, 30_999, true), "USB connection before expiry");
        check(!Pairing.isUsbConnected(true, 1_000, 31_000, true), "USB connection expires after 30 seconds");
        check(!Pairing.isUsbConnected(false, 1_000, 1_000, true), "inactive pair has no USB connection");
        check(!Pairing.isUsbConnected(true, 1_001, 1_000, true), "future USB contact is stale");
        check(TransferFolder.validName("样例 123.apk"), "UTF-8 filename");
        check(!TransferFolder.validName("../a.apk"), "relative path");
        check(!TransferFolder.validName("a\\b.apk"), "Windows path separator");
        check(!TransferFolder.validName(".linkdesk-part-incomplete"), "partial storage file");
        check(!TransferFolder.validName("a\n.apk"), "control character");
        check(!TransferFolder.validName("样".repeat(86)), "UTF-8 byte limit");

        X509Certificate certificate;
        try (InputStream input = Files.newInputStream(Path.of(args[0]))) {
            certificate = (X509Certificate) CertificateFactory.getInstance("X.509").generateCertificate(input);
        }
        Method verify = PinnedConnection.class.getDeclaredMethod("verify", X509Certificate[].class, byte[].class);
        verify.setAccessible(true);
        byte[] pin = MessageDigest.getInstance("SHA-256").digest(certificate.getEncoded());
        X509Certificate[] chain = {certificate};
        verify.invoke(null, chain, pin);
        pin[0] ^= 1;
        try {
            verify.invoke(null, chain, pin);
            throw new AssertionError("wrong pin accepted");
        } catch (InvocationTargetException rejected) {
            check(rejected.getCause() instanceof CertificateException, "wrong pin rejected");
        }
        System.out.println("配对参数、USB 状态、文件名和证书固定校验通过。");
    }

    private static void check(boolean valid, String test) {
        if (!valid) {
            throw new AssertionError(test);
        }
    }
}
