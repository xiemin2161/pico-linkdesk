package com.picoforge.linkdesk.companion;

import java.io.IOException;
import org.json.JSONObject;
import org.json.JSONArray;

public final class UpdateContractTest {
    public static void main(String[] args) throws Exception {
        String name = "VR-LinkDesk-PICO-arm64-0.50.0.apk";
        JSONObject asset = new JSONObject().put("name", name).put("size", 42)
                .put("digest", "sha256:" + "a".repeat(64))
                .put("browser_download_url", "https://github.com/xiemin2161/vr-linkdesk/releases/download/v0.50.0/" + name);
        JSONObject release = new JSONObject().put("tag_name", "v0.50.0").put("draft", false)
                .put("prerelease", false).put("assets", new JSONArray().put(asset));
        assert CompanionUpdate.select(release, "0.49.9").version.equals("0.50.0");
        assert CompanionUpdate.select(release, "0.50.0") == null;
        assert CompanionUpdate.select(release, "1.0.0") == null;
        assert CompanionUpdate.select(release.put("prerelease", true), "0.49.0") == null;
        release.put("prerelease", false);
        assert CompanionUpdate.select(release.put("draft", true), "0.49.0") == null;
        release.put("draft", false);
        for (String field : new String[]{"size","digest","browser_download_url"}) {
            Object original = asset.get(field);
            asset.put(field, field.equals("size") ? -1 : "invalid");
            try {
                CompanionUpdate.select(release, "0.49.0");
                throw new AssertionError(field);
            } catch (IOException expected) { }
            asset.put(field, original);
        }
        asset.put("name", "VR-LinkDesk-Windows-x64-0.50.0-Setup.exe");
        assertNoHeadsetPackage(release);
        release.put("assets", new JSONArray());
        assertNoHeadsetPackage(release);
        assert CompanionUpdate.select(release, "0.50.0") == null;
        System.out.println("升级元数据回归通过");
    }

    private static void assertNoHeadsetPackage(JSONObject release) throws Exception {
        try {
            CompanionUpdate.select(release, "0.49.0");
            throw new AssertionError("新版缺头显 APK 应与已是最新区分");
        } catch (CompanionUpdate.NoHeadsetPackage expected) { }
    }
}
