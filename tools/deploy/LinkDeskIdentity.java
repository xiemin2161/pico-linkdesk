import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.util.Base64;

// Export the keytool-generated identity directly to the parent process, never to logs.
public final class LinkDeskIdentity {
    public static void main(String[] args) throws Exception {
        char[] password = new String(System.in.readAllBytes(), java.nio.charset.StandardCharsets.US_ASCII).trim().toCharArray();
        KeyStore store = KeyStore.getInstance("PKCS12");
        try (InputStream in = Files.newInputStream(Path.of(args[0]))) {
            store.load(in, password);
        }
        Base64.Encoder encoder = Base64.getEncoder();
        System.out.println(encoder.encodeToString(store.getCertificate("direct").getEncoded()));
        System.out.println(encoder.encodeToString(store.getKey("direct", password).getEncoded()));
    }
}
