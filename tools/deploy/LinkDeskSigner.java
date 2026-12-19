import com.android.apksig.ApkSigner;
import com.android.apksig.ApkVerifier;
import java.io.File;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.cert.X509Certificate;
import java.util.List;

public final class LinkDeskSigner {
    public static void main(String[] args) throws Exception {
        File input = new File(args[0]);
        if (args.length == 1) {
            if (!new ApkVerifier.Builder(input).build().verify().isVerified())
                throw new IllegalArgumentException("Invalid APK");
            return;
        }
        char[] password = System.getenv("LINKDESK_PASSWORD").toCharArray();
        KeyStore store = KeyStore.getInstance(new File(args[2]), password);
        var config = new ApkSigner.SignerConfig.Builder("linkdesk",
            (PrivateKey)store.getKey("linkdesk", password),
            List.of((X509Certificate)store.getCertificate("linkdesk"))).build();
        File output = new File(args[1]);
        new ApkSigner.Builder(List.of(config)).setInputApk(input).setOutputApk(output)
            .setAlignmentPreserved(false).setLibraryPageAlignmentBytes(16384)
            .setV4SigningEnabled(false).build().sign();
        if (!new ApkVerifier.Builder(output).build().verify().isVerified())
            throw new IllegalStateException("Invalid output");
    }
}
