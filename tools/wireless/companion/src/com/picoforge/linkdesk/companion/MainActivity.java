package com.picoforge.linkdesk.companion;

import android.Manifest;
import android.animation.ObjectAnimator;
import android.animation.PropertyValuesHolder;
import android.animation.StateListAnimator;
import android.app.Activity;
import android.widget.ListView;
import android.widget.BaseAdapter;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.net.Uri;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ImageView;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import java.io.IOException;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Locale;

public final class MainActivity extends Activity {
    private static final int NOTIFICATION_REQUEST = 1;
    private Switch automatic;
    private TextView wirelessStatus;
    private TextView wirelessDetail;
    private View wirelessDot;
    private LinearLayout automaticRow;
    private Button wirelessAction;
    private TextView directStatus;
    private TextView directDetail;
    private View directDot;
    private Button directAction;
    private Button forgetComputer;
    private LinearLayout computerListPage;
    private final Map<Pairing, Button> computerRows = new LinkedHashMap<>();
    private final Runnable refresh = new Runnable() {
        @Override public void run() {
            refreshWireless();
            refreshDirectStatus();
            if (page != null && page == computerListPage) refreshComputerRows();
            directStatus.postDelayed(this, 2000);
        }
    };
    private TextView notice;
    private final UpdateAction update = UpdateAction.INSTANCE;
    private View updateButton;
    private final UpdateAction.Observer updateObserver = new UpdateAction.Observer() {
        @Override public void changed() {
            updateButton.setEnabled(!update.busy());
            updateButton.setContentDescription(update.description());
            updateButton.invalidate();
        }

        @Override public void notice(String message) {
            showNotice(message);
        }

        @Override public void install() {
            installUpdate(MainActivity.this, MainActivity.this::showNotice);
        }
    };
    private boolean updatingSwitch;
    private final Runnable hideNotice = () -> notice.setVisibility(View.GONE);

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        TransferFolder.initialize(getApplicationContext());
        root = new FrameLayout(this); root.setBackgroundColor(Color.WHITE);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            android.graphics.Insets safe = insets.getInsets(
                    WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
            view.setPadding(safe.left, safe.top, safe.right, safe.bottom);
            return WindowInsets.CONSUMED;
        });
        ScrollView scroll = new ScrollView(this);
        root.addView(scroll, new FrameLayout.LayoutParams(-1, -1));

        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding(dp(24), dp(28), dp(24), dp(24));
        scroll.addView(body);

        body.setBackgroundColor(Color.WHITE);
        LinearLayout header = new LinearLayout(this);
        header.setGravity(Gravity.CENTER_VERTICAL);
        ImageView logo = new ImageView(this);
        logo.setImageDrawable(getApplicationInfo().loadIcon(getPackageManager()));
        header.addView(logo, new LinearLayout.LayoutParams(dp(72), dp(72)));
        LinearLayout headings = new LinearLayout(this);
        headings.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams headingParams = new LinearLayout.LayoutParams(-1, -2);
        headingParams.leftMargin = dp(14);
        header.addView(headings, headingParams);
        TextView title = text("VR LinkDesk 头显助手", 23);
        title.setTypeface(null, Typeface.BOLD);
        headings.addView(title);
        TextView version = text("版本 " + CompanionUpdate.current(this), 13);
        version.setTextColor(0xff747b84);
        LinearLayout versionRow = new LinearLayout(this);
        versionRow.setGravity(Gravity.CENTER_VERTICAL);
        versionRow.addView(version);
        UpdateGlyph glyph = new UpdateGlyph(this);
        updateButton = new View(this) {
            @Override protected void onDraw(android.graphics.Canvas canvas) {
                int saved = canvas.save();
                canvas.translate((getWidth() - dp(32)) / 2f, (getHeight() - dp(32)) / 2f);
                glyph.draw(canvas, dp(32), update.available(), update.busy(), update.downloading(),
                        update.startedAt(), android.os.SystemClock.uptimeMillis(), update.progress(), isPressed() ? ActionColors.PRESSED
                                : isHovered() || isFocused() ? ActionColors.HOVERED : ActionColors.NORMAL);
                canvas.restoreToCount(saved);
                if (update.busy()) postInvalidateOnAnimation();
            }

            @Override protected void drawableStateChanged() {
                super.drawableStateChanged();
                invalidate();
            }

            @Override public CharSequence getAccessibilityClassName() {
                return Button.class.getName();
            }
        };
        updateButton.setFocusable(true);
        updateButton.setOnClickListener(view -> update.click(this, updateObserver));
        versionRow.addView(updateButton, new LinearLayout.LayoutParams(dp(44), dp(44)));
        headings.addView(versionRow);
        body.addView(header);
        separator(body, 24);
        section(body, "无线调试", "line_wireless");
        add(body, statusRow(true), 16);
        automatic = new Switch(this);
        automatic.setContentDescription("自动开启无线调试");
        automatic.setTextColor(Color.rgb(26, 41, 62));
        automatic.setTextSize(16);
        automatic.setMinHeight(dp(64));
        automatic.setSwitchPadding(dp(16));
        automatic.setThumbTintList(new ColorStateList(
                new int[][] {new int[] {android.R.attr.state_checked}, new int[] {}},
                new int[] {0xffffffff, 0xfff9fcff}));
        automatic.setTrackTintList(new ColorStateList(
                new int[][] {new int[] {android.R.attr.state_checked}, new int[] {}},
                new int[] {0xff347bd6, 0xffa7bbce}));
        automatic.setOnCheckedChangeListener((button, enabled) -> {
            if (updatingSwitch) return;
            try {
                Wireless.setAutomatic(this, enabled);
                showNotice(enabled ? "自动开启已设置。" : "自动开启已关闭。");
            } catch (IllegalStateException error) {
                showNotice(error.getMessage());
            }
            refreshWireless();
        });
        automaticRow = new LinearLayout(this);
        automaticRow.setGravity(Gravity.CENTER_VERTICAL);
        automaticRow.setMinimumHeight(dp(76));
        LinearLayout autoLabels = new LinearLayout(this);
        autoLabels.setOrientation(LinearLayout.VERTICAL);
        TextView autoTitle = text("自动开启无线调试", 16);
        autoTitle.setTypeface(null, Typeface.BOLD);
        autoLabels.addView(autoTitle);
        TextView automaticDetail = text("打开头显助手时自动开启", 13);
        automaticDetail.setTextColor(0xff747b84);
        add(autoLabels, automaticDetail, 4);
        automaticRow.addView(autoLabels, new LinearLayout.LayoutParams(0, -2, 1));
        automaticRow.addView(automatic, new LinearLayout.LayoutParams(-2, -2));
        automaticRow.setOnClickListener(view -> { if (automatic.isEnabled()) automatic.toggle(); });
        lift(automaticRow);
        add(body, automaticRow, 12);
        wirelessAction = button("立即开启", () -> {
            try {
                boolean enabled = Wireless.enabled(this);
                Wireless.setEnabled(this, !enabled);
                showNotice(enabled ? "无线调试已关闭。" : "无线调试已开启。");
            } catch (IllegalStateException error) {
                showNotice(error.getMessage());
            }
            refreshWireless();
        });
        setButtonIcon(wirelessAction, "power");
        add(body, wirelessAction, 16);

        separator(body, 24);
        section(body, "头显助手连接", "line_transfer");
        add(body, statusRow(false), 16);
        directAction = button("连接电脑", this::toggleDirect);
        setButtonIcon(directAction, "link");
        add(body, directAction, 16);
        separator(body, 18);
        add(body, text("VR LinkDesk 文件夹", 15), 16);
        TextView guide = text("电脑端：文件管理 → VR LinkDesk 文件夹\n拖入文件或文件夹即可直接上传。\n将头显文件放入此文件夹，在电脑刷新后点「下载」。", 13);
        guide.setTextColor(0xff646b76);
        guide.setLineSpacing(dp(4), 1f);
        add(body, guide, 8);
        add(body, rowButton("打开 VR LinkDesk 文件夹", "line_folder", this::showFiles), 0);
        forgetComputer = rowButton("已配对电脑", "line_computer", this::forgetComputer);
        add(body, forgetComputer, 0);

        notice = text("", 15);
        notice.setPadding(dp(16), dp(12), dp(16), dp(12));
        notice.setMaxWidth(dp(340));
        notice.setTextColor(Color.WHITE);
        notice.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        GradientDrawable background = new GradientDrawable();
        background.setColor(Color.rgb(36, 54, 72));
        background.setCornerRadius(dp(10));
        notice.setBackground(background);
        notice.setVisibility(View.GONE);
        FrameLayout.LayoutParams overlay = new FrameLayout.LayoutParams(
                -2, -2, Gravity.TOP | Gravity.END);
        overlay.setMargins(dp(16), dp(12), dp(16), 0);
        root.addView(notice, overlay);
        setContentView(root);
        offerPairing(getIntent());
        spatialAction(getIntent());
    }

    @Override
    protected void onResume() {
        super.onResume();
        update.attach(updateObserver);
        update.check(this, updateObserver, false);
        try {
            Wireless.resume(this);
        } catch (IllegalStateException error) {
            showNotice(error.getMessage());
        }
        directStatus.removeCallbacks(refresh);
        directStatus.post(refresh);
        DirectJob.resume(this);
    }

    @Override
    protected void onPause() {
        update.detach(updateObserver);
        directStatus.removeCallbacks(refresh);
        super.onPause();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        offerPairing(intent);
        spatialAction(intent);
    }

    private ObjectAnimator depth(float z, int duration) {
        ObjectAnimator animator = ObjectAnimator.ofPropertyValuesHolder((Object)null,
                PropertyValuesHolder.ofFloat(View.TRANSLATION_Z, z));
        animator.setDuration(duration);
        animator.setInterpolator(new android.view.animation.DecelerateInterpolator());
        return animator;
    }

    private void lift(View target) {
        StateListAnimator states = new StateListAnimator();
        int enabled = android.R.attr.state_enabled;
        states.addState(new int[]{enabled, android.R.attr.state_pressed}, depth(dp(2), 55));
        states.addState(new int[]{enabled, android.R.attr.state_hovered}, depth(dp(9), 115));
        states.addState(new int[]{enabled, android.R.attr.state_focused}, depth(dp(9), 115));
        states.addState(new int[]{}, depth(0, 145));
        target.setStateListAnimator(states);
        if (target instanceof Switch) target.setBackground(flatSurface());
    }

    private GradientDrawable flatSurface() {
        GradientDrawable surface = new GradientDrawable();
        surface.setCornerRadius(dp(10));
        surface.setColor(Color.WHITE);
        return surface;
    }

    private FrameLayout root;
    private LinearLayout page;
    private int fileRequest;

    private void closePage() {
        fileRequest++;
        if (page != null) root.removeView(page);
        if (previousList != null) {
            page = previousList;
            previousList = null;
            root.addView(page, root.indexOfChild(notice), new FrameLayout.LayoutParams(-1, -1));
            return;
        }
        page = null;
        root.getChildAt(0).setVisibility(View.VISIBLE);
        if (getPackageName().equals(getCallingPackage())) finish();
    }

    @Override public void onBackPressed() {
        if (page != null) closePage();
        else super.onBackPressed();
    }

    private LinearLayout page(String icon, String title) {
        fileRequest++;
        if (page != null) root.removeView(page);
        previousList = null;
        page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(Color.WHITE);
        page.setClickable(true);
        page.setPadding(dp(24), dp(20), dp(24), dp(20));
        root.addView(page, root.indexOfChild(notice), new FrameLayout.LayoutParams(-1, -1));
        root.getChildAt(0).setVisibility(View.GONE);
        section(page, title, icon);
        separator(page, 16);
        return page;
    }

    private void footer(LinearLayout panel, String cancel, String confirm, boolean danger, Runnable accept) {
        LinearLayout bar = new LinearLayout(this);
        Button back = button(cancel, this::closePage);
        bar.addView(back, new LinearLayout.LayoutParams(0, dp(46), 1));
        if (accept != null) {
            Button next = button(confirm, () -> {
                accept.run();
                if (panel == page) closePage();
            });
            styleButton(next, danger);
            LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0, dp(46), 1);
            params.leftMargin = dp(12);
            bar.addView(next, params);
        }
        add(panel, bar, 16);
    }

    private void confirm(String icon, String title, String detail, String cancel, String action, Runnable run) {
        LinearLayout panel = page(icon, title);
        ScrollView scroll = new ScrollView(this);
        TextView info = text(detail, 16);
        info.setTextColor(0xff454c57);
        info.setLineSpacing(dp(5), 1f);
        info.setPadding(0, dp(20), 0, dp(16));
        scroll.addView(info);
        panel.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        footer(panel, cancel, action, icon.equals("trash") || icon.equals("unpair"), run);
    }

    private void filePage(String location, List<TransferFolder.Entry> files) {
        LinearLayout panel = page("line_folder", "传输文件");
        TextView summary = text(location + "  ·  " + files.size() + " 个文件", 14);
        summary.setTextColor(0xff646b76);
        add(panel, summary, 14);
        TextView path = text("内部存储 / Android / media / " + getPackageName() + " / VR LinkDesk", 13);
        path.setTextColor(0xff646b76);
        add(panel, path, 6);
        ListView list = new ListView(this);
        list.setDivider(new android.graphics.drawable.ColorDrawable(0xffe3e5e8));
        list.setDividerHeight(dp(1));
        panel.addView(list, new LinearLayout.LayoutParams(-1, 0, 1));
        LinearLayout empty = new LinearLayout(this);
        empty.setOrientation(LinearLayout.VERTICAL);
        empty.setGravity(Gravity.CENTER);
        ImageView folder = new ImageView(this);
        folder.setImageResource(iconId("tray"));
        folder.setColorFilter(0xff0068da);
        empty.addView(folder, new LinearLayout.LayoutParams(dp(48), dp(48)));
        TextView heading = text("暂无文件", 18);
        heading.setGravity(Gravity.CENTER);
        heading.setTypeface(null, Typeface.BOLD);
        add(empty, heading, 10);
        TextView hint = text("在电脑端打开「文件管理 → VR LinkDesk 文件夹」，拖入文件即可上传。", 14);
        hint.setGravity(Gravity.CENTER);
        hint.setTextColor(0xff646b76);
        add(empty, hint, 8);
        panel.addView(empty, new LinearLayout.LayoutParams(-1, 0, 1));
        list.setEmptyView(empty);
        list.setAdapter(new BaseAdapter() {
            public int getCount() { return files.size(); }
            public TransferFolder.Entry getItem(int pos) { return files.get(pos); }
            public long getItemId(int pos) { return pos; }
            public View getView(int pos, View recycled, android.view.ViewGroup parent) {
                TransferFolder.Entry file = getItem(pos);
                boolean apk = file.name.toLowerCase(Locale.ROOT).endsWith(".apk");
                LinearLayout row = (LinearLayout) recycled;
                if (row == null) {
                    row = new LinearLayout(MainActivity.this);
                    row.setGravity(Gravity.CENTER_VERTICAL);
                    row.setPadding(0, dp(14), 0, dp(14));
                    ImageView image = new ImageView(MainActivity.this);
                    image.setColorFilter(0xff0068da);
                    row.addView(image, new LinearLayout.LayoutParams(dp(28), dp(28)));
                    LinearLayout labels = new LinearLayout(MainActivity.this);
                    labels.setOrientation(LinearLayout.VERTICAL);
                    labels.setPadding(dp(12), 0, dp(8), 0);
                    TextView name = text("", 16);
                    name.setMaxLines(2);
                    name.setEllipsize(android.text.TextUtils.TruncateAt.END);
                    add(labels, name, 0);
                    TextView size = text("", 13);
                    size.setTextColor(0xff646b76);
                    add(labels, size, 4);
                    row.addView(labels, new LinearLayout.LayoutParams(0, -2, 1));
                    for (String kind : new String[]{"install","info","trash"}) {
                        android.widget.ImageButton icon = new android.widget.ImageButton(MainActivity.this);
                        icon.setImageResource(iconId(kind));
                        icon.setScaleType(ImageView.ScaleType.FIT_CENTER);
                        icon.setPadding(dp(9), dp(9), dp(9), dp(9));
                        boolean danger = kind.equals("trash");
                        icon.setImageTintList(buttonInk(danger));
                        icon.setBackground(buttonBackground(danger));
                        lift(icon);
                        row.addView(icon, new LinearLayout.LayoutParams(dp(44), dp(44)));
                    }
                }
                ((ImageView)row.getChildAt(0)).setImageResource(iconId(apk ? "tray" : "doc"));
                LinearLayout labels = (LinearLayout)row.getChildAt(1);
                ((TextView)labels.getChildAt(0)).setText(file.name);
                ((TextView)labels.getChildAt(1)).setText((apk ? "应用安装包" : "文件") + "  ·  "
                        + android.text.format.Formatter.formatFileSize(MainActivity.this, file.size));
                View install = row.getChildAt(2), info = row.getChildAt(3), trash = row.getChildAt(4);
                install.setVisibility(apk ? View.VISIBLE : View.GONE);
                install.setContentDescription("安装 " + file.name);
                info.setContentDescription("详情 " + file.name);
                trash.setContentDescription("删除 " + file.name);
                install.setOnClickListener(v -> openFile(file, true));
                info.setOnClickListener(v -> openFile(file, false));
                trash.setOnClickListener(v -> {
                    LinearLayout original = page;
                    confirm("trash", "删除文件？", file.name + "\n\n此操作将永久删除头显中的文件。", "取消", "确认删除", () -> {
                        try {
                            file.remove(MainActivity.this);
                            files.remove(file);
                            notifyDataSetChanged();
                            summary.setText(location + "  ·  " + files.size() + " 个文件");
                            showNotice("文件已删除");
                        } catch (IOException | RuntimeException ex) { showNotice("删除失败，请刷新后重试。"); }
                    });
                    previousList = original;
                });
                return row;
            }
        });
        list.setOnItemClickListener((parent, view, position, id) -> openFile(files.get(position), false));
        footer(panel, "返回", null, false, null);
    }

    private Button button(String label, Runnable action) {
        Button button = new Button(this);
        button.setText(label);
        button.setTextSize(15);
        button.setAllCaps(false);
        button.setMinHeight(dp(46));
        button.setMinimumHeight(dp(46));
        button.setPadding(dp(12), 0, dp(12), 0);
        styleButton(button, false);
        button.setOnClickListener(view -> action.run());
        lift(button);
        return button;
    }

    private void offerPairing(Intent intent) {
        boolean submitted = intent.hasExtra("host") || intent.hasExtra("pin") || intent.hasExtra("token");
        Pairing pair = Pairing.from(intent);
        if (pair == null) {
            if (submitted) {
                showNotice("配对信息无效，请从电脑重新发起。");
            }
            return;
        }
        confirm("line_computer", "允许电脑连接？", "电脑  " + pair.label() + "\n\n允许这台电脑读写VR LinkDesk 文件夹。"
                        + "头显重启并连上 Wi-Fi 后会尝试连接。你可以随时断开或撤销授权。", "拒绝", "同意配对", () -> {
                    Pairing saved = pair.save(this);
                    DirectJob.stop(this, saved);
                    boolean scheduled = DirectJob.startApproved(this, saved);
                    refreshDirectStatus();
                    showNotice(scheduled ? "已配对，正在等待 Wi-Fi 连接。" : "已配对，请点击连接电脑重试。");
                });
    }

    private void toggleDirect() {
        if (Pairing.all(this).isEmpty()) {
            showNotice("请在电脑上用 USB 发起首次配对。");
            return;
        }
        boolean active = Pairing.enabled(this);
        Pairing.setActive(this, !active);
        if (active) {
            DirectJob.stop(this);
            showNotice("已断开 Wi-Fi 直连。");
        } else {
            boolean scheduled = DirectJob.start(this);
            showNotice(scheduled ? "正在等待 Wi-Fi 连接。" : "暂时无法连接，请稍后重试。");
        }
        refreshDirectStatus();
    }

    private void forgetComputer() {
        LinearLayout panel = page("line_computer", "已配对电脑");
        computerListPage = panel;
        computerRows.clear();
        ScrollView scroll = new ScrollView(this);
        LinearLayout rows = new LinearLayout(this);
        rows.setOrientation(LinearLayout.VERTICAL);
        List<Pairing> peers = Pairing.all(this);
        if (peers.isEmpty()) add(rows, text("暂无已配对电脑", 16), 12);
        for (Pairing peer : peers) {
            Button row = rowButton("", "line_computer", () -> {
                confirm("unpair", "撤销电脑配对？", peer.label()
                        + "\n\n这会断开这台电脑并取消它对共享目录的访问。头显上的文件会保留。",
                        "取消", "撤销配对", () -> {
                            boolean removed = peer.forget(this);
                            if (removed) DirectJob.stop(this, peer);
                            refreshDirectStatus();
                            forgetComputer();
                            showNotice(removed ? "已撤销电脑配对。" : "配对已变更，请重新选择。");
                        });
                previousList = panel;
            });
            computerRows.put(peer, row);
            add(rows, row, 0);
        }
        refreshComputerRows();
        scroll.addView(rows);
        panel.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        footer(panel, "返回", null, false, null);
    }

    private void refreshComputerRows() {
        for (Map.Entry<Pairing, Button> entry : computerRows.entrySet()) {
            Pairing peer = entry.getKey();
            entry.getValue().setText(peer.label() + " · " + Pairing.transferStatusLabel(peer.status(this)));
        }
    }

    public static String directState(android.content.Context context) {
        List<Pairing> peers = Pairing.all(context);
        if (peers.isEmpty()) return "未配对";
        if (!Pairing.enabled(context)) return "已断开";
        for (Pairing peer : peers) {
            if ("已连接".equals(peer.status(context))) return "已连接";
        }
        return "等待连接";
    }

    private void spatialAction(Intent intent) {
        String action = intent.getStringExtra("spatialAction");
        if (action == null || !getPackageName().equals(getCallingPackage())) return;
        intent.removeExtra("spatialAction");
        switch (action) {
            case "direct": toggleDirect(); finish(); break;
            case "files": showFiles(); break;
            case "forget": forgetComputer(); break;
        }
    }

    private void refreshDirectStatus() {
        String state = directState(this);
        boolean paired = !"未配对".equals(state);
        boolean active = paired && Pairing.enabled(this);
        boolean online = "已连接".equals(state);
        directStatus.setText("等待连接".equals(state) ? "未连接" : state);
        directDetail.setText(paired ? (online ? "头显助手已连接电脑" : "头显助手尚未连接电脑") : "请在电脑上用 USB 配对这台头显。");
        setDot(directDot, online);
        styleButton(directAction, active);
        directAction.setText(active ? "断开连接" : "连接电脑");
        directAction.setEnabled(paired);
        forgetComputer.setEnabled(paired);
    }

    private void showFiles() {
        final int request = ++fileRequest;
        new Thread(() -> {
            try {
                TransferFolder folder = new TransferFolder(this);
                List<TransferFolder.Entry> files = folder.entries();
                String label = folder.folder();
                runOnUiThread(() -> {
                    if (!isFinishing() && !isDestroyed() && request == fileRequest)
                        filePage(label, files);
                });
            } catch (IOException | RuntimeException error) {
                runOnUiThread(() -> showNotice("无法读取 VR LinkDesk 文件夹，请检查头显存储空间。"));
            }
        }, "linkdesk-inbox-list").start();
    }

    private void openFile(TransferFolder.Entry entry, boolean install) {
        boolean apk = install && entry.name.toLowerCase(Locale.ROOT).endsWith(".apk");
        String detail = entry.name + "\n\n" + android.text.format.Formatter.formatFileSize(this, entry.size);
        if (apk) detail += "\n\n请确认安装包来源可信。下一步将在系统安装界面确认。";
        LinearLayout listPage = page;
        confirm(apk ? "tray" : "doc", apk ? "安装应用？" : "文件详情", detail,
                "返回列表", "继续安装", apk ? () -> requestInstall(entry) : null);
        previousList = listPage;
    }

    private LinearLayout previousList;

    private void requestInstall(TransferFolder.Entry entry) {
        installFile(this, entry, this::showNotice);
    }

    static void installFile(Activity activity, TransferFolder.Entry entry, java.util.function.Consumer<String> report) {
        installPackage(activity, InboxApkProvider.apkUri(entry), false, report);
    }

    static void installUpdate(Activity activity, java.util.function.Consumer<String> report) {
        installPackage(activity, InboxApkProvider.updateUri(), true, report);
    }

    private static void installPackage(Activity activity, Uri apk, boolean update,
                                       java.util.function.Consumer<String> report) {
        if (!activity.getPackageManager().canRequestPackageInstalls()) {
            try {
                activity.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:" + activity.getPackageName())));
                report.accept(update ? "允许此来源后，请返回并再次点击更新。" : "允许此来源后，请返回并再次选择 APK。");
            } catch (ActivityNotFoundException | SecurityException unavailable) {
                report.accept("当前固件无法打开安装授权设置。");
            }
            return;
        }
        Intent install = new Intent(Intent.ACTION_INSTALL_PACKAGE);
        install.setDataAndType(apk, InboxApkProvider.APK_TYPE);
        install.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        for (ResolveInfo handler : activity.getPackageManager().queryIntentActivities(install, PackageManager.MATCH_DEFAULT_ONLY)) {
            int flags = handler.activityInfo.applicationInfo.flags;
            if ((flags & (ApplicationInfo.FLAG_SYSTEM | ApplicationInfo.FLAG_UPDATED_SYSTEM_APP)) != 0) {
                install.setClassName(handler.activityInfo.packageName, handler.activityInfo.name);
                try {
                    activity.startActivity(install);
                    return;
                } catch (ActivityNotFoundException | SecurityException unavailable) {
                    break;
                }
            }
        }
        report.accept("系统没有可用的安装界面，或无法读取该 APK。");
    }

    private void refreshWireless() {
        boolean supported = Wireless.supported(this);
        boolean unsupported = Wireless.state(this) == WirelessSupport.State.UNSUPPORTED;
        boolean enabled = Wireless.enabled(this);
        wirelessStatus.setText(unsupported ? "暂不支持" : !supported ? "需要授权" : enabled ? "已开启" : "未开启");
        wirelessDetail.setText(unsupported ? "此设备或系统暂不支持助手控制无线调试" : !supported ? "请用 USB 连接电脑，在电脑端设置无线调试自动重连" : enabled ? "头显已准备好无线连接" : "开启后可无线连接电脑");
        setDot(wirelessDot, enabled && supported);
        updatingSwitch = true;
        automatic.setChecked(Wireless.automatic(this));
        updatingSwitch = false;
        automatic.setEnabled(supported);
        automaticRow.setEnabled(supported);
        wirelessAction.setEnabled(supported);
        wirelessAction.setText(enabled ? "关闭无线调试" : "立即开启");
        styleButton(wirelessAction, enabled && supported);
    }

    private int iconId(String name) {
        return getResources().getIdentifier(name, "drawable", getPackageName());
    }

    private void setButtonIcon(Button button, String name) {
        android.graphics.drawable.Drawable icon = getDrawable(iconId(name)).mutate();
        icon.setBounds(0, 0, dp(24), dp(24));
        button.setCompoundDrawablePadding(dp(8));
        button.setCompoundDrawables(icon, null, null, null);
    }

    private LinearLayout statusRow(boolean wireless) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        View dot = new View(this);
        LinearLayout.LayoutParams dotParams = new LinearLayout.LayoutParams(dp(8), dp(8));
        dotParams.topMargin = dp(6);
        dotParams.leftMargin = dp(8);
        dotParams.rightMargin = dp(20);
        row.addView(dot, dotParams);
        LinearLayout labels = new LinearLayout(this);
        labels.setOrientation(LinearLayout.VERTICAL);
        TextView title = text("", 15);
        title.setTypeface(null, Typeface.BOLD);
        TextView detail = text("", 13);
        detail.setTextColor(0xff747b84);
        labels.addView(title);
        add(labels, detail, 4);
        row.addView(labels, new LinearLayout.LayoutParams(0, -2, 1));
        if (wireless) { wirelessDot = dot; wirelessStatus = title; wirelessDetail = detail; }
        else { directDot = dot; directStatus = title; directDetail = detail; }
        return row;
    }

    private void setDot(View dot, boolean active) {
        GradientDrawable shape = new GradientDrawable();
        shape.setShape(GradientDrawable.OVAL);
        shape.setColor(active ? 0xff34c759 : 0xffa5adb6);
        dot.setBackground(shape);
    }

    private void separator(LinearLayout body, int margin) {
        View line = new View(this);
        line.setBackgroundColor(0xffe3e5e8);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, dp(1));
        params.topMargin = dp(margin);
        body.addView(line, params);
    }

    private android.graphics.drawable.Drawable roundGlyph(String name) {
        GradientDrawable circle = new GradientDrawable();
        circle.setShape(GradientDrawable.OVAL);
        circle.setSize(dp(32), dp(32));
        circle.setColor(0xffeaf3ff);
        android.graphics.drawable.Drawable glyph = getDrawable(iconId(name)).mutate();
        glyph.setTint(0xff0068da);
        android.graphics.drawable.LayerDrawable result = new android.graphics.drawable.LayerDrawable(
                new android.graphics.drawable.Drawable[]{circle, glyph});
        result.setLayerSize(1, dp(19), dp(19));
        result.setLayerGravity(1, Gravity.CENTER);
        result.setBounds(0, 0, dp(32), dp(32));
        return result;
    }

    private void section(LinearLayout body, String title, String icon) {
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        ImageView image = new ImageView(this);
        image.setImageDrawable(roundGlyph(icon));
        row.addView(image, new LinearLayout.LayoutParams(dp(32), dp(32)));
        TextView label = text(title, 20);
        label.setTypeface(null, Typeface.BOLD);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.leftMargin = dp(12);
        row.addView(label, params);
        add(body, row, 22);
    }

    private Button rowButton(String label, String icon, Runnable action) {
        Button result = button(label, action);
        result.setMinHeight(dp(49));
        result.setGravity(Gravity.CENTER_VERTICAL | Gravity.START);
        result.setPadding(dp(12), 0, dp(12), 0);
        result.setCompoundDrawablePadding(dp(12));
        android.graphics.drawable.Drawable drawable = getDrawable(iconId(icon)).mutate();
        drawable.setBounds(0, 0, dp(24), dp(24));
        android.graphics.drawable.Drawable chevron = getDrawable(iconId("chevron")).mutate();
        chevron.setBounds(0, 0, dp(24), dp(24));
        result.setCompoundDrawables(drawable, null, chevron, null);
        return result;
    }

    private static final int[][] BUTTON_STATES = {
            {-android.R.attr.state_enabled}, {android.R.attr.state_pressed},
            {android.R.attr.state_hovered}, {android.R.attr.state_focused}, {}
    };
    private static final int[] BUTTON_COLORS = {ActionColors.DISABLED, ActionColors.PRESSED,
            ActionColors.HOVERED, ActionColors.HOVERED, ActionColors.NORMAL};

    private void styleButton(Button button, boolean danger) {
        if (Boolean.valueOf(danger).equals(button.getTag())) return;
        button.setTag(danger);
        ColorStateList ink = buttonInk(danger);
        button.setTextColor(ink);
        button.setCompoundDrawableTintList(ink);
        button.setBackground(buttonBackground(danger));
    }

    private ColorStateList buttonInk(boolean danger) {
        int[] colors = new int[BUTTON_COLORS.length];
        for (int i = 0; i < colors.length; i++) colors[i] = ActionColors.ink(danger, BUTTON_COLORS[i]);
        return new ColorStateList(BUTTON_STATES, colors);
    }

    private StateListDrawable buttonBackground(boolean danger) {
        StateListDrawable states = new StateListDrawable();
        for (int i = 0; i < BUTTON_STATES.length; i++) {
            int state = BUTTON_COLORS[i];
            GradientDrawable shape = new GradientDrawable();
            shape.setColor(ActionColors.fill(danger, state));
            shape.setCornerRadius(dp(8));
            shape.setStroke(dp(1), ActionColors.border(danger, state));
            states.addState(BUTTON_STATES[i], shape);
        }
        return states;
    }

    private TextView text(String value, int size) {
        TextView text = new TextView(this);
        text.setText(value);
        text.setTextSize(size);
        text.setTextColor(Color.rgb(31, 48, 72));
        return text;
    }

    private void add(LinearLayout body, View view, int topMargin) {
        LinearLayout.LayoutParams layout = new LinearLayout.LayoutParams(-1, -2);
        layout.topMargin = dp(topMargin);
        body.addView(view, layout);
    }

    private void showNotice(String message) {
        if (getPackageName().equals(getCallingPackage())) setResult(RESULT_OK, new Intent().putExtra("spatialNotice", message));
        notice.removeCallbacks(hideNotice);
        notice.setText(message);
        notice.setVisibility(View.VISIBLE);
        notice.postDelayed(hideNotice, 4000);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
