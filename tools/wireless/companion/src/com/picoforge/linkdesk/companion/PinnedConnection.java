package com.picoforge.linkdesk.companion;

import android.net.Network;
import java.io.IOException;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.concurrent.atomic.AtomicReference;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.X509TrustManager;
import org.json.JSONObject;

final class PinnedConnection {
    private static final int PORT = 43821;
    private final Pairing pairing;
    private final Network network;
    private final SSLContext ssl;
    private final AtomicReference<HttpsURLConnection> current = new AtomicReference<>();
    private volatile boolean closed;

    PinnedConnection(Pairing pairing, Network network) throws GeneralSecurityException {
        this.pairing = pairing;
        this.network = network;
        byte[] expected = new byte[32];
        for (int i = 0; i < expected.length; ++i) {
            expected[i] = (byte) Integer.parseInt(pairing.pin.substring(2 * i, 2 * i + 2), 16);
        }
        ssl = SSLContext.getInstance("TLS");
        ssl.init(null, new X509TrustManager[] {new X509TrustManager() {
            @Override
            public void checkServerTrusted(X509Certificate[] chain, String authType) throws CertificateException {
                verify(chain, expected);
            }

            @Override
            public void checkClientTrusted(X509Certificate[] chain, String authType) throws CertificateException {
                throw new CertificateException("Client authentication is not supported");
            }

            @Override
            public X509Certificate[] getAcceptedIssuers() {
                return new X509Certificate[0];
            }
        }}, null);
    }

    private static void verify(X509Certificate[] chain, byte[] expected) throws CertificateException {
        if (chain == null || chain.length == 0 || chain[0] == null) {
            throw new CertificateException("Missing peer certificate");
        }
        try {
            X509Certificate leaf = chain[0];
            leaf.checkValidity();
            byte[] actual = MessageDigest.getInstance("SHA-256").digest(leaf.getEncoded());
            if (!MessageDigest.isEqual(expected, actual)) {
                throw new CertificateException("Peer certificate pin mismatch");
            }
        } catch (GeneralSecurityException error) {
            throw new CertificateException(error);
        }
    }

    HttpsURLConnection open(String method, String path) throws IOException {
        if (closed || Thread.currentThread().isInterrupted()) {
            throw new IOException("Connection cancelled");
        }
        URL destination = new URL("https", pairing.host, PORT, path);
        HttpsURLConnection connection = (HttpsURLConnection) network.openConnection(destination, Proxy.NO_PROXY);
        connection.setSSLSocketFactory(ssl.getSocketFactory());
        // The leaf pin from the approved pairing identifies the peer even when its certificate has no IP SAN.
        connection.setHostnameVerifier((host, session) -> pairing.host.equals(host));
        connection.setInstanceFollowRedirects(false);
        connection.setUseCaches(false);
        connection.setConnectTimeout(5000);
        connection.setReadTimeout(15000);
        connection.setRequestMethod(method);
        connection.setRequestProperty("Authorization", "Bearer " + pairing.token);
        connection.setRequestProperty("X-LinkDesk-Pairing", "single");
        connection.setRequestProperty("Accept-Encoding", "identity");
        current.set(connection);
        if (closed) {
            finish(connection);
            throw new IOException("Connection cancelled");
        }
        return connection;
    }

    HttpsURLConnection post(String path, JSONObject data) throws IOException {
        return post(path, data, 0, 0);
    }

    HttpsURLConnection post(String path, JSONObject data, int connectTimeoutMs, int readTimeoutMs) throws IOException {
        byte[] bytes = data.toString().getBytes(StandardCharsets.UTF_8);
        if (bytes.length > 2 * 1024 * 1024) {
            throw new IOException("Manifest is too large");
        }
        HttpsURLConnection connection = open("POST", path);
        try {
            if (connectTimeoutMs > 0) {
                connection.setConnectTimeout(connectTimeoutMs);
            }
            if (readTimeoutMs > 0) {
                connection.setReadTimeout(readTimeoutMs);
            }
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            connection.setFixedLengthStreamingMode(bytes.length);
            try (java.io.OutputStream output = connection.getOutputStream()) {
                output.write(bytes);
            }
            return connection;
        } catch (IOException error) {
            finish(connection);
            throw error;
        }
    }

    void finish(HttpsURLConnection connection) {
        current.compareAndSet(connection, null);
        connection.disconnect();
    }

    void cancel() {
        closed = true;
        HttpsURLConnection connection = current.getAndSet(null);
        if (connection != null) {
            connection.disconnect();
        }
    }
}
