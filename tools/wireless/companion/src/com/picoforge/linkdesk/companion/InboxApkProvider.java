package com.picoforge.linkdesk.companion;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileNotFoundException;
import java.nio.file.Files;
import java.util.Locale;

public final class InboxApkProvider extends ContentProvider {
    private static final String AUTHORITY = "com.picoforge.linkdesk.companion.apk";
    static final String APK_TYPE = "application/vnd.android.package-archive";

    static Uri apkUri(TransferFolder.Entry entry) {
        return new Uri.Builder().scheme("content")
                .authority(AUTHORITY).appendPath(entry.name).build();
    }

    static Uri updateUri() {
        return new Uri.Builder().scheme("content").authority(AUTHORITY)
                .appendPath("updates").appendPath("LinkDesk.apk").build();
    }

    @Override
    public boolean onCreate() {
        // Providers are initialized before both the spatial and ordinary entry points.
        HeadsetLogQueue.install(getContext());
        return true;
    }

    private File file(Uri uri) throws FileNotFoundException {
        Context context = getContext();
        File candidate;
        if (updateUri().equals(uri)) {
            candidate = new File(context.getCacheDir(), "updates/LinkDesk.apk");
        } else {
            String name = uri.getLastPathSegment();
            if (!AUTHORITY.equals(uri.getAuthority()) || uri.getPathSegments().size() != 1
                    || !TransferFolder.validName(name) || !name.toLowerCase(Locale.ROOT).endsWith(".apk")) {
                throw new FileNotFoundException();
            }
            try { candidate = new File(TransferFolder.inbox(context), name); }
            catch (java.io.IOException e) { throw new FileNotFoundException("头显存储不可用"); }
        }
        if (!candidate.isFile() || Files.isSymbolicLink(candidate.toPath())) {
            throw new FileNotFoundException();
        }
        return candidate;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (!"r".equals(mode)) {
            throw new FileNotFoundException();
        }
        return ParcelFileDescriptor.open(file(uri), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] selectionArgs, String sortOrder) {
        String[] fields = projection != null ? projection
                : new String[] {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
        MatrixCursor rows = new MatrixCursor(fields);
        try {
            File apk = file(uri);
            MatrixCursor.RowBuilder row = rows.newRow();
            for (String field : fields) {
                if (OpenableColumns.DISPLAY_NAME.equals(field)) {
                    row.add(apk.getName());
                } else if (OpenableColumns.SIZE.equals(field)) {
                    row.add(apk.length());
                } else {
                    row.add(null);
                }
            }
        } catch (FileNotFoundException unavailable) {
            return rows;
        }
        return rows;
    }

    @Override
    public String getType(Uri uri) {
        return APK_TYPE;
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        throw new UnsupportedOperationException();
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] args) {
        throw new UnsupportedOperationException();
    }

    @Override
    public int delete(Uri uri, String selection, String[] args) {
        throw new UnsupportedOperationException();
    }
}
