import com.android.apksig.ApkSigner;
import com.android.apksig.ApkVerifier;
import java.io.File;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.cert.X509Certificate;
import java.util.List;

public final class LinkDeskSigner {
    public static void main(String[] args) throws Exception {
        if (args.length == 2 && (args[0].equals("--certificate") || args[0].equals("--companion"))) {
            var result = new ApkVerifier.Builder(new File(args[1])).build().verify();
            if (!result.isVerified() || result.getSignerCertificates().size() != 1)
                throw new IllegalArgumentException("Invalid APK signer");
            var certificate = result.getSignerCertificates().get(0);
            var hash = java.security.MessageDigest.getInstance("SHA-256").digest(certificate.getEncoded());
            String digest = java.util.HexFormat.of().formatHex(hash);
            if (args[0].equals("--companion")) {
                try (var file = new java.io.RandomAccessFile(args[1], "r")) {
                    var manifest = com.android.apksig.apk.ApkUtils.getAndroidManifest(
                        com.android.apksig.util.DataSources.asDataSource(file));
                    String name = com.android.apksig.apk.ApkUtils.getPackageNameFromBinaryAndroidManifest(manifest.duplicate());
                    if (!name.equals("com.picoforge.linkdesk.companion"))
                        throw new IllegalArgumentException("Unexpected companion package");
                    long version = com.android.apksig.apk.ApkUtils.getLongVersionCodeFromBinaryAndroidManifest(manifest);
                    digest += " " + version;
                }
            }
            System.out.println(digest);
            return;
        }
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
