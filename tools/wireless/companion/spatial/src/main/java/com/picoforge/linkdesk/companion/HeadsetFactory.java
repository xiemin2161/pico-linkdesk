package com.picoforge.linkdesk.companion;

import android.app.Activity;
import android.app.Application;
import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;

/** Select components before Android instantiates the application and startup providers. */
public final class HeadsetFactory extends androidx.core.app.CoreComponentFactory {
    static boolean spatial(String model, int api) {
        return api >= 36 && ("B3110".equalsIgnoreCase(model) || "PICO Space Pro".equalsIgnoreCase(model));
    }

    private static final boolean SPACE = spatial(Build.MODEL, Build.VERSION.SDK_INT);

    @Override public Application instantiateApplication(ClassLoader loader, String name)
            throws InstantiationException, IllegalAccessException, ClassNotFoundException {
        if (!SPACE && name.endsWith(".SpatialApplication")) return new Application();
        return super.instantiateApplication(loader, name);
    }

    @Override public Activity instantiateActivity(ClassLoader loader, String name, Intent intent)
            throws InstantiationException, IllegalAccessException, ClassNotFoundException {
        // MainActivity is also the legacy pairing alias for SpatialActivity.
        if (!SPACE && name.endsWith(".SpatialActivity")) return new MainActivity();
        return super.instantiateActivity(loader, name, intent);
    }

    @Override public ContentProvider instantiateProvider(ClassLoader loader, String name)
            throws InstantiationException, IllegalAccessException, ClassNotFoundException {
        if (!SPACE && name.equals("com.pico.spatial.ui.design.SpatialUIProvider")) return new InactiveProvider();
        return super.instantiateProvider(loader, name);
    }

    private static final class InactiveProvider extends ContentProvider {
        public boolean onCreate() { return true; }
        public String getType(Uri uri) { return null; }
        public Cursor query(Uri uri, String[] p, String s, String[] args, String order) { return null; }
        public Uri insert(Uri uri, ContentValues values) { return null; }
        public int delete(Uri uri, String s, String[] args) { return 0; }
        public int update(Uri uri, ContentValues values, String s, String[] args) { return 0; }
    }
}
