package com.picoforge.linkdesk.companion;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONObject;

public final class DirectoryTransferContractTest {
    public static void main(String[] args) throws Exception {
        Path workspace = Files.createTempDirectory(Path.of(args[0]), "directory-transfer-");
        Path inbox = Files.createDirectory(workspace.resolve("inbox"));
        Path outside = Files.createDirectory(workspace.resolve("outside"));
        Path part = Files.writeString(inbox.resolve(".linkdesk-part-test"), "样例");
        JSONObject poll = TransferFolder.manifest("VR LinkDesk", List.of());
        check(poll.getBoolean("folders"), "advertises folders");
        check(TransferFolder.directories(new JSONObject()).isEmpty(), "legacy job");
        List<String> parents = TransferFolder.directories(new JSONObject()
                .put("directories", new JSONArray().put("照片").put("原图")));
        TransferFolder.store(inbox, part, parents, "样例.txt", false);
        check(Files.readString(inbox.resolve("照片/原图/样例.txt")).equals("样例"), "nested file bytes");

        Files.writeString(part, "样例");
        TransferFolder.store(inbox, part, parents, "样例.txt", false);
        check(!Files.exists(part), "identical nested retry removes temporary copy");

        Files.writeString(part, "例样");
        rejects(() -> TransferFolder.store(inbox, part, parents, "样例.txt", false));
        check(Files.readString(part).equals("例样"), "different equal-length retry rejected");

        Files.writeString(part, "replacement");
        rejects(() -> TransferFolder.store(inbox, part, parents, "样例.txt", false));
        check(Files.readString(inbox.resolve("照片/原图/样例.txt")).equals("样例"), "existing file intact");
        rejects(() -> TransferFolder.store(inbox, part, parents, "样例.txt", true));
        TransferFolder.store(inbox, part, parents, "空目录", true);
        TransferFolder.store(inbox, part, parents, "空目录", true);
        check(Files.isDirectory(inbox.resolve("照片/原图/空目录")), "empty directory and retry");

        Files.createSymbolicLink(inbox.resolve("链接"), outside);
        rejects(() -> TransferFolder.store(inbox, part, List.of("链接"), "文件.txt", false));
        rejects(() -> TransferFolder.store(inbox, part, List.of(), "链接", true));
        rejects(() -> TransferFolder.store(inbox.resolve("链接"), part, List.of(), "文件.txt", false));
        check(!Files.exists(outside.resolve("文件.txt")), "no writes outside inbox");
        Files.writeString(outside.resolve("相同.txt"), "replacement");
        Files.createSymbolicLink(inbox.resolve("照片/原图/相同.txt"), outside.resolve("相同.txt"));
        rejects(() -> TransferFolder.store(inbox, part, parents, "相同.txt", false));
        Files.writeString(inbox.resolve("根目录.txt"), "replacement");
        rejects(() -> TransferFolder.store(inbox, part, List.of(), "根目录.txt", false));
        check(Files.exists(part), "matching root file still conflicts");

        for (Object invalid : List.of(JSONObject.NULL, "照片", new JSONArray().put(false),
                new JSONArray().put(".."), new JSONArray().put("a/b"), new JSONArray().put("a\\b"),
                new JSONArray().put("C:drive"), new JSONArray().put(".linkdesk-part-invalid"))) {
            rejects(() -> TransferFolder.directories(new JSONObject().put("directories", invalid)));
        }
        JSONArray tooDeep = new JSONArray();
        for (int i = 0; i < 32; i++) tooDeep.put("level");
        rejects(() -> TransferFolder.directories(new JSONObject().put("directories", tooDeep)));
        check(poll.getBoolean("canDelete"), "advertises delete");
        Path scope = Files.createDirectory(workspace.resolve("清单"));
        Path child = Files.createDirectory(scope.resolve("目录"));
        Path nested = Files.writeString(child.resolve("同名.txt"), "AB");
        Files.writeString(scope.resolve("同名.txt"), "AB");
        Files.createSymbolicLink(scope.resolve("链接"), outside);
        List<TransferFolder.Entry> files = TransferFolder.transferEntries(scope.toFile());
        check(files.size() == 2 && !files.get(0).id.equals(files.get(1).id), "distinct ids, ignores link");
        TransferFolder.Entry item = files.stream().filter(e -> e.local.equals(nested.toFile())).findFirst().get();
        check(TransferFolder.manifest("VR LinkDesk", List.of(item)).getJSONArray("files")
                .getJSONObject(0).getJSONArray("directories").getString(0).equals("目录"), "nested manifest");
        rejects(() -> item.removeFrom(outside.toFile()));
        Files.setLastModifiedTime(nested, java.nio.file.attribute.FileTime.fromMillis(100000));
        rejects(() -> item.removeFrom(scope.toFile()));
        TransferFolder.Entry changed = TransferFolder.transferEntries(scope.toFile()).stream()
                .filter(e -> e.local.equals(nested.toFile())).findFirst().get();
        check(!changed.id.equals(item.id), "reject stale id");
        changed.removeFrom(scope.toFile());
        check(!Files.exists(nested) && Files.exists(scope.resolve("同名.txt")), "only selected file removed");
        System.out.println("头显目录互传协议与存储边界检查通过");
    }

    private static void check(boolean condition, String label) {
        if (!condition) throw new AssertionError(label);
    }

    private static void rejects(Operation operation) throws Exception {
        try {
            operation.run();
            throw new AssertionError("不安全目录操作未被拒绝");
        } catch (IOException expected) { }
    }

    private interface Operation {
        void run() throws Exception;
    }
}
