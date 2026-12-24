"""Exercise Wireless.resume with simulated Android settings and permissions."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import unittest

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[3]
WORK = PROJECT / ".codex/work/wireless-resume-test"
JAVA = Path(os.environ.get("JAVA_HOME", PROJECT.parents[2] / "environment/java/temurin-17/Contents/Home")) / "bin"

STUBS = {
    "android/content/Context.java": """package android.content;
import android.net.ConnectivityManager;
public class Context {
 public boolean permission = true;
 public final SharedPreferences prefs = new SharedPreferences();
 public final ContentResolver resolver = new ContentResolver();
 public final ConnectivityManager network = new ConnectivityManager();
 public int checkSelfPermission(String p) { return permission ? 0 : -1; }
 public SharedPreferences getSharedPreferences(String n, int m) { return prefs; }
 public ContentResolver getContentResolver() { return resolver; }
 public <T> T getSystemService(Class<T> type) { return type.cast(network); }
}""",
    "android/content/ContentResolver.java": """package android.content;
public class ContentResolver { public int value = 0; public int writes = 0; }""",
    "android/content/SharedPreferences.java": """package android.content;
public class SharedPreferences {
 public boolean automatic = true;
 public boolean getBoolean(String k, boolean d) { return automatic; }
 public Editor edit() { return new Editor(); }
 public class Editor {
  public Editor putBoolean(String k, boolean v) { automatic=v; return this; }
  public void apply() {}
 }
}""",
    "android/content/pm/PackageManager.java": """package android.content.pm;
public class PackageManager { public static final int PERMISSION_GRANTED = 0; }""",
    "android/os/Build.java": """package android.os;
public class Build { public static String MODEL = "B3110";
 public static class VERSION { public static int SDK_INT = 36; } }""",
    "android/net/NetworkCapabilities.java": """package android.net;
public class NetworkCapabilities { public static final int TRANSPORT_WIFI = 1;
 public boolean hasTransport(int value) { return true; } }""",
    "android/net/ConnectivityManager.java": """package android.net;
public class ConnectivityManager { public boolean wifi = true; public Object getActiveNetwork() { return null; }
 public NetworkCapabilities getNetworkCapabilities(Object n) { return wifi ? new NetworkCapabilities() : null; } }""",
    "android/provider/Settings.java": """package android.provider;
import android.content.ContentResolver;
public class Settings { public static class Global {
 public static int getInt(ContentResolver c, String k, int d) { return c.value; }
 public static boolean putInt(ContentResolver c, String k, int v) { c.writes++; c.value=v; return true; }
} }""",
    "com/picoforge/linkdesk/companion/WirelessResumeTest.java": """package com.picoforge.linkdesk.companion;
import android.content.Context;
public class WirelessResumeTest {
 public static void main(String[] args) {
  Context c = new Context();
  c.prefs.automatic = false;
  Wireless.resume(c);
  if (c.resolver.writes != 0) throw new AssertionError("disabled preference must not write");
  c.prefs.automatic = true;
  c.permission = false;
  if (!Wireless.automaticPreference(c)) throw new AssertionError("stored preference survives missing permission");
  if (Wireless.automatic(c)) throw new AssertionError("missing permission blocks automatic operation");
  Wireless.resume(c);
  if (c.resolver.writes != 0) throw new AssertionError("missing permission must not write");
  c.permission = true;
  c.network.wifi = false;
  try { Wireless.resume(c); throw new AssertionError("missing wifi must fail"); }
  catch (IllegalStateException expected) {}
  if (c.resolver.writes != 0) throw new AssertionError("missing wifi must not write");
  c.network.wifi = true;
  Wireless.resume(c);
  if (c.resolver.writes != 1 || c.resolver.value != 1) throw new AssertionError("enabled request");
  Wireless.resume(c);
  if (c.resolver.writes != 1) throw new AssertionError("already enabled must not write again");
 }
}""",
}


class WirelessResumeTest(unittest.TestCase):
    def test_poll_reports_independent_preference_and_actual_state(self):
        poll = (HERE.parent / "src/com/picoforge/linkdesk/companion/TransferSession.java").read_text()
        self.assertIn('.put("wirelessAutomatic", Wireless.automaticPreference(context))', poll)
        self.assertIn('.put("wirelessEnabled", Wireless.enabled(context))', poll)
        self.assertIn('.put("wirelessSupported", Wireless.supported(context))', poll)

    def test_explicit_request_uses_guarded_resume_in_both_activities(self):
        ordinary = (HERE.parent / "src/com/picoforge/linkdesk/companion/MainActivity.java").read_text()
        spatial = (HERE.parent / "spatial/src/main/java/com/picoforge/linkdesk/companion/SpatialActivity.kt").read_text()
        ordinary_intent = ordinary.split("protected void onNewIntent(Intent intent)", 1)[1].split("private void resumeWireless()", 1)[0]
        ordinary_resume = ordinary.split("private void resumeWireless()", 1)[1].split("private ObjectAnimator", 1)[0]
        spatial_intent = spatial.split("override fun onNewIntent(next: Intent)", 1)[1].split("override fun onPause()", 1)[0]
        self.assertIn("resumeWireless();", ordinary_intent)
        self.assertIn("Wireless.resume(this)", ordinary_resume)
        self.assertIn("Wireless.resume(this)", spatial_intent)

    def test_resume_honors_preference_and_permission(self):
        WORK.mkdir(parents=True, exist_ok=True)
        state = WORK / "cleanup-state.json"
        state.write_text(json.dumps({"taskId": WORK.name, "status": "running", "startedAtUtc": datetime.now(timezone.utc).isoformat()}))
        paths = []
        for name, source in STUBS.items():
            path = WORK / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source)
            paths.append(str(path))
        source = HERE.parent / "src/com/picoforge/linkdesk/companion"
        classes = WORK / "classes"
        classes.mkdir(exist_ok=True)
        subprocess.run([str(JAVA / "javac"), "-d", str(classes), *paths,
                        str(source / "Wireless.java"), str(source / "WirelessSupport.java")], check=True)
        subprocess.run([str(JAVA / "java"), "-cp", str(classes),
                        "com.picoforge.linkdesk.companion.WirelessResumeTest"], check=True)
        state.write_text(json.dumps({"taskId": WORK.name, "status": "succeeded",
                                     "completedAtUtc": datetime.now(timezone.utc).isoformat()}))


if __name__ == "__main__":
    unittest.main()
