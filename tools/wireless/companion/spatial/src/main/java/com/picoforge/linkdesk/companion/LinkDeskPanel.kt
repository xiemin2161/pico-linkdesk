package com.picoforge.linkdesk.companion

import androidx.compose.runtime.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.ui.text.style.TextOverflow
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.delay
import androidx.compose.foundation.Image
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.interaction.collectIsHoveredAsState
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicText
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.pico.spatial.core.platform.SpatialBuild
import com.pico.spatial.ui.foundation.hover.RectangleShape
import com.pico.spatial.ui.foundation.hover.SpatialHoverEffectGroup
import com.pico.spatial.ui.foundation.hover.spatialHoverEffect
import com.pico.spatial.ui.foundation.hover.spatialHoverEffectGroup
import com.pico.spatial.ui.foundation.hover.tween as hoverTween
import com.pico.spatial.ui.foundation.layout.zOffset

private val Ink = Color(0xFF292E36)
private val Secondary = Color(0xFF656B72)
private val Blue = Color(0xFF0089FF)
private val Divider = Color(0xFFD4D6D9)
private val Disabled = Color(0xFF858B91)
private val ControlShape = RoundedCornerShape(8.dp)
private val LocalActionState = compositionLocalOf { ActionColors.NORMAL }

@Composable
private fun Modifier.actionSurface(shape: androidx.compose.ui.graphics.Shape, danger: Boolean = false): Modifier {
    val state = LocalActionState.current
    return background(Color(ActionColors.fill(danger, state)), shape)
        .border(1.dp, Color(ActionColors.border(danger, state)), shape)
}

@Composable
internal fun LinkDeskPanel(
    app: SpatialApplication,
    state: PanelState,
    notice: String?,
    setAutomatic: (Boolean) -> Unit,
    toggleWireless: () -> Unit,
) {
    Box(Modifier.fillMaxSize().background(Color.White)) {
        val confirmation = app.confirmation
        if (confirmation != null) PairPage(app, confirmation)
        else if (app.migrationOpen) PairingSelection(app)
        else if (app.editing != null) EditComputerName(app)
        else if (app.helpOpen) AssistantGuide { app.helpOpen = false }
        else if (app.filesOpen) TransferPage(app)
        else Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 18.dp, vertical = 10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                SpatialLogo()
                // 版本行含 44 dp 的更新按钮，收紧留白但保留完整点击范围。
                Column(verticalArrangement = Arrangement.spacedBy((-4).dp)) {
                    Label("VR LinkDesk 头显助手", 23, weight = FontWeight.SemiBold, modifier = Modifier.semantics { heading() })
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        Label("版本 " + app.currentVersion, 13, Secondary)
                        UpdateButton(app.updateState, app::updateClicked)
                    }
                }
            }
            HomeRule()
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.weight(1f)) { Section("无线调试", R.drawable.line_wireless, compact = true) }
                ConnectionBadge(when {
                    state.unsupported -> "暂不支持"
                    !state.supported -> "需要授权"
                    state.enabled -> "已开启"
                    else -> "未开启"
                })
            }
            if (state.unsupported || !state.supported) {
                Label(if (state.unsupported) "此设备或系统暂不支持助手控制无线调试"
                    else "请用 USB 连接电脑，在电脑端设置无线调试自动重连", 13, Secondary,
                    modifier = Modifier.padding(top = 4.dp))
            }
            Row(Modifier.fillMaxWidth().padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Label("自动开启无线调试", 15, if (state.supported) Ink else Disabled, modifier = Modifier.weight(1f))
                LiftedControl(Modifier.size(48.dp).semantics { contentDescription = "自动开启无线调试" },
                    state.supported, state.automatic, onClick = { setAutomatic(!state.automatic) }) { back, front ->
                    SwitchTrack(state.automatic, back, front)
                }
                Box(Modifier.size(142.dp, 46.dp)) {
                    ActionButton(if (state.enabled) "关闭无线调试" else "立即开启", R.drawable.line_power,
                        state.supported, destructive = state.enabled, action = toggleWireless)
                }
            }
            val awake = app.awakeEnabled
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                DeviceGlyph(R.drawable.connection_awake)
                Label("保持头显唤醒", 15, if (awake == null) Disabled else Ink, modifier = Modifier.weight(1f))
                LiftedControl(Modifier.size(48.dp).semantics {
                    contentDescription = "保持头显唤醒"
                    if (awake == null) stateDescription = "状态未知"
                }, awake != null && !app.awakeBusy, awake == true, onClick = app::toggleAwake) { back, front ->
                    SwitchTrack(awake == true, back, front)
                }
            }
            Label(if (awake == null) "暂无法读取唤醒状态，请检查电脑与头显连接；系统将自动重试。"
                else "摘下头显后仍保持唤醒，方便调试，会增加耗电。", 13, Secondary)
            HomeRule()
            Row(verticalAlignment = Alignment.CenterVertically) {
                Section("已配对电脑", R.drawable.line_computer, compact = true)
                LiftedControl(Modifier.size(44.dp).semantics { contentDescription = "头显助手连接说明" },
                    true, onClick = { app.helpOpen = true }) { back, front ->
                    RoundGlyph(R.drawable.line_question, back = back, front = front)
                }
            }
            val computer = state.computer
            when {
                state.needsSelection -> {
                    Label("请选择要保留的电脑，以继续使用助手连接。", 15, Secondary)
                    Spacer(Modifier.height(8.dp))
                    ActionButton("选择要保留的电脑", R.drawable.line_computer, action = app::openMigration)
                }
                computer != null -> {
                    Spacer(Modifier.height(6.dp))
                    ComputerCard(app, computer, state.enabled)
                }
                else -> Label("请在电脑上用 USB 配对这台头显。", 15, Secondary)
            }
            HomeRule()
            ActionButton("打开 VR LinkDesk 文件夹", R.drawable.line_folder, true) { app.filesOpen = true }
        }

        if (notice != null) {
            Box(
                Modifier.align(Alignment.TopEnd).padding(12.dp).widthIn(max = 340.dp)
                    .zOffset { 51.dp.toPx() }
                    .background(Color(0xFF243648), RoundedCornerShape(10.dp))
                    .semantics { liveRegion = LiveRegionMode.Polite }
                    .padding(horizontal = 16.dp, vertical = 12.dp),
            ) {
                Label(notice, 15, Color.White)
            }
        }
    }
}

@Composable
private fun AssistantGuide(close: () -> Unit) {
    Column(Modifier.fillMaxSize().padding(24.dp)) {
        Section("什么时候需要打开头显助手？", R.drawable.connection_assistant)
        Rule()
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(vertical = 18.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Label("需要保持助手运行", 17, weight = FontWeight.SemiBold)
            Label("以下操作需要助手与电脑通信。打开助手并连接电脑后，可以让助手在后台运行。", 15)
            Label("• 在头显上确认电脑配对。换电脑前请先解除当前配对。", 15)
            Label("• 在头显上切换“保持头显唤醒”，并同步给已配对的电脑。", 15)
            Label("• 在头显上断开已配对电脑的 Wi-Fi 调试。", 15)
            Label("• 在头显上更新电脑名称、系统类型和 USB 调试状态。", 15)
            Label("可以退出助手", 17, weight = FontWeight.SemiBold)
            Label("用不到以上功能时，可以在头显上退出助手，无需让它一直在后台运行。", 15)
            Label("只要 USB 或 Wi-Fi 调试已连接，仍可在电脑上安装和卸载应用、管理文件、清理空间、截图和录屏。", 15, Secondary)
        }
        ActionButton("知道了", action = close)
    }
}

@Composable
private fun Section(title: String, icon: Int, compact: Boolean = false) {
    Row(
        if (compact) Modifier else Modifier.padding(top = 22.dp, bottom = 15.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(11.dp),
    ) {
        Box(Modifier.size(32.dp)) { RoundGlyph(icon) }
        Label(title, 19, weight = FontWeight.SemiBold, modifier = Modifier.semantics { heading() })
    }
}

@Composable
private fun HomeRule() {
    Box(Modifier.padding(vertical = 14.dp)) { Rule() }
}

@Composable
private fun ConnectionBadge(value: String) {
    val (ink, fill) = when (value) {
        "已配对", "已连接", "已开启" -> Color(0xFF106839) to Color(0xFFD8F6E4)
        "需要授权" -> Color(0xFF795000) to Color(0xFFFFE9A0)
        else -> Color(0xFFAE202D) to Color(0xFFFFE1E4)
    }
    Label(value, 13, ink, FontWeight.Medium,
        Modifier.background(fill, RoundedCornerShape(6.dp)).padding(horizontal = 9.dp, vertical = 4.dp))
}

@Composable
private fun SwitchTrack(checked: Boolean, back: Modifier, front: Modifier) {
    Box(back.size(48.dp, 27.dp).background(if (checked) Blue else Color(0xFFB7BDC4), CircleShape))
    Box(
        front.size(48.dp, 27.dp).padding(2.dp),
        contentAlignment = if (checked) Alignment.CenterEnd else Alignment.CenterStart,
    ) {
        Box(Modifier.size(23.dp).background(Color.White, CircleShape))
    }
}

@Composable
private fun ActionButton(title: String, icon: Int? = null, enabled: Boolean = true,
                         destructive: Boolean = icon == R.drawable.link_broken || icon == R.drawable.trash, action: () -> Unit) {
    LiftedControl(Modifier.fillMaxWidth().height(46.dp), enabled, onClick = action) { back, front ->
        val ink = Color(ActionColors.ink(destructive, LocalActionState.current))
        Box(back.fillMaxSize().actionSurface(ControlShape, destructive))
        Row(
            front.fillMaxSize(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally),
        ) {
            if (icon != null) ControlGlyph(icon, ink)
            Label(title, 15, ink, FontWeight.Medium)
        }
    }
}

@Composable
private fun Rule() {
    Box(Modifier.fillMaxWidth().height(1.dp).background(Divider))
}

@Composable
private fun Label(
    value: String,
    size: Int,
    color: Color = Ink,
    weight: FontWeight = FontWeight.Normal,
    modifier: Modifier = Modifier,
) {
    BasicText(value, modifier, TextStyle(color = color, fontSize = size.sp, fontWeight = weight))
}

@Composable
private fun UpdateButton(update: UpdateState, onClick: () -> Unit) {
    val context = LocalContext.current
    val glyph = remember(context) { UpdateGlyph(context) }
    val frame = remember { mutableStateOf(android.os.SystemClock.uptimeMillis()) }
    LaunchedEffect(update.busy) {
        if (update.busy) while (true) withFrameNanos { frame.value = android.os.SystemClock.uptimeMillis() }
    }
    val disk: DrawScope.(Int) -> Unit = { colorState ->
        val now = if (update.busy && update.progress < 0) frame.value else update.startedAt
        drawIntoCanvas {
            glyph.drawSpatialDisk(it.nativeCanvas, size.minDimension, update.busy,
                update.startedAt, now, update.progress, colorState)
        }
    }
    val symbol: DrawScope.() -> Unit = {
        val now = if (update.downloading) frame.value else update.startedAt
        drawIntoCanvas {
            glyph.drawSpatialSymbol(it.nativeCanvas, size.minDimension, update.available,
                update.downloading, update.startedAt, now)
        }
    }
    LiftedControl(
        Modifier.size(44.dp).semantics { contentDescription = update.description },
        enabled = !update.busy,
        keepRaised = update.downloading,
        onClick = onClick,
        flatContent = { plane ->
            val colorState = if (update.busy) ActionColors.NORMAL else LocalActionState.current
            Canvas(plane.size(32.dp)) {
                disk(colorState)
                symbol()
            }
        },
    ) { back, front ->
        val colorState = if (update.busy) ActionColors.NORMAL else LocalActionState.current
        Canvas(back.size(32.dp)) { disk(colorState) }
        Canvas(front.size(32.dp), onDraw = symbol)
    }
}

@Composable
private fun RoundGlyph(icon: Int, enabled: Boolean = true, danger: Boolean = false,
                       back: Modifier = Modifier, front: Modifier = Modifier) {
    val state = if (enabled) LocalActionState.current else ActionColors.DISABLED
    val ink = Color(ActionColors.ink(danger, state))
    Box(back.size(32.dp).actionSurface(CircleShape, danger))
    Box(front.size(32.dp), contentAlignment = Alignment.Center) {
        ControlGlyph(icon, ink)
    }
}

@Composable
private fun ControlGlyph(icon: Int, ink: Color) {
    // Match the painted long edge, accounting for the insets of each 24-unit vector.
    val extent = when (icon) {
        R.drawable.line_computer, R.drawable.line_wireless, R.drawable.line_folder, R.drawable.link_broken -> 22f
        R.drawable.line_power -> 21f
        R.drawable.edit_name, R.drawable.line_link, R.drawable.line_question -> 20f
        else -> 22f
    }
    Box(Modifier.size(24.dp), contentAlignment = Alignment.Center) {
        Image(painterResource(icon), null, Modifier.size((20f * 24f / extent).dp), colorFilter = ColorFilter.tint(ink))
    }
}

@Composable
private fun LiftedControl(
    modifier: Modifier,
    enabled: Boolean,
    checked: Boolean? = null,
    keepRaised: Boolean = false,
    onClick: () -> Unit,
    flatContent: (@Composable (Modifier) -> Unit)? = null,
    content: @Composable (Modifier, Modifier) -> Unit,
) {
    val input = remember { MutableInteractionSource() }
    val spatial = remember { SpatialBuild.isSpatialPlatform() }
    val group = remember { SpatialHoverEffectGroup.obtain() }
    val focused by input.collectIsFocusedAsState()
    val hovered by input.collectIsHoveredAsState()
    val pressed by input.collectIsPressedAsState()
    val forceRaised = enabled && (focused || hovered || pressed)
    val trigger = remember(group, flatContent != null) {
        if (flatContent == null) group else group.behavior(SpatialHoverEffectGroup.Behavior.Trigger)
    }
    val target = if (enabled && spatial) modifier.spatialHoverEffectGroup(trigger)
        .spatialHoverEffect { clipShape(ControlShape, it.size) } else modifier
    val action = if (checked == null) {
        target.clickable(input, null, enabled, role = Role.Button, onClick = onClick)
    } else {
        target.toggleable(checked, input, null, enabled, Role.Switch) { onClick() }
    }
    Box(action, contentAlignment = Alignment.Center) {
        val frontDepth = if (checked != null) 44 else 37
        val actionState = when {
            !enabled && !keepRaised -> ActionColors.DISABLED
            pressed -> ActionColors.PRESSED
            focused || hovered -> ActionColors.HOVERED
            else -> ActionColors.NORMAL
        }
        CompositionLocalProvider(LocalActionState provides actionState) {
            if (keepRaised && spatial) content(controlPlane(20), controlPlane(frontDepth))
            else if (flatContent == null) RaisedPlanes(enabled && spatial, group, forceRaised, frontDepth, content)
            else if (!enabled || !spatial) flatContent(Modifier)
            else {
                val responder = remember(group) { group.behavior(SpatialHoverEffectGroup.Behavior.Responder) }
                flatContent(updatePlane(0, responder))
                content(updatePlane(20, responder), updatePlane(frontDepth, responder))
            }
        }
    }
}

private fun controlPlane(depth: Int): Modifier = if (depth == 0) Modifier
    else Modifier.zOffset { depth.dp.toPx() }.clearAndSetSemantics {}

// Clip each depth on the same native gaze signal. A clipped pose cannot leave
// translucent copies behind, even when the panel is viewed from the side.
private fun updatePlane(depth: Int, group: SpatialHoverEffectGroup): Modifier =
    controlPlane(depth).spatialHoverEffectGroup(group).spatialHoverEffect { state ->
        val visible = state.isActive == (depth > 0)
        animation(hoverTween(durationMillis = 1, delayMillis = 0)) {
            clipShape(RectangleShape, state.size,
                if (visible) IntOffset.Zero else IntOffset(2 * state.size.width, 0))
        }
    }

// The stationary hit target controls both poses. No cross-fade: at an oblique
// angle the two projections can be far enough apart to look like two controls.
@Composable
private fun RaisedPlanes(spatial: Boolean, group: SpatialHoverEffectGroup, focused: Boolean,
                         frontDepth: Int, layers: @Composable (Modifier, Modifier) -> Unit) {
    if (!spatial) {
        layers(Modifier, Modifier)
        return
    }
    val responder = remember(group) { group.behavior(SpatialHoverEffectGroup.Behavior.Responder) }
    fun plane(depth: Int): Modifier {
        return controlPlane(depth).spatialHoverEffectGroup(responder).spatialHoverEffect { state ->
            animation(hoverTween(durationMillis = 0, delayMillis = 0)) {
                alpha(if ((focused || state.isActive) == (depth > 0)) 1f else 0f)
            }
        }
    }
    layers(plane(0), plane(0))
    layers(plane(20), plane(frontDepth))
}

@Composable
private fun FileIcon(icon: Int, title: String, name: String, click: () -> Unit) {
    val danger = icon == R.drawable.trash
    LiftedControl(Modifier.size(46.dp).semantics { contentDescription = "$title $name" }, true, onClick = click) { back, front ->
        RoundGlyph(icon, danger = danger, back = back, front = front)
    }
}

@Composable
private fun TransferPage(app: SpatialApplication) {
    val scroll = rememberLazyListState()
    var files by remember { mutableStateOf<List<TransferFolder.Entry>?>(null) }
    var failed by remember { mutableStateOf(false) }
    var revision by remember { mutableStateOf(0) }
    val selected = app.selected
    LaunchedEffect(revision, selected) {
        while (selected == null) {
            val read = withContext(Dispatchers.IO) { runCatching { TransferFolder(app).entries() } }
            failed = read.isFailure
            files = read.getOrNull()
            delay(3000)
        }
    }
    Column(Modifier.fillMaxSize().padding(24.dp)) {
        if (selected != null) {
            val action = app.fileAction
            Section(when(action) { "删除" -> "删除文件？"; "安装" -> "安装应用？"; else -> "文件详情" }, R.drawable.doc)
            Rule()
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(vertical = 20.dp),
                   verticalArrangement = Arrangement.spacedBy(14.dp)) {
                Label(selected.name, 17, weight = FontWeight.Medium)
                Label(android.text.format.Formatter.formatFileSize(app, selected.size), 15, Secondary)
                Label("内部存储 / Android / media / " + app.packageName + " / VR LinkDesk", 14, Secondary)
                if (action == "删除") Label("将从头显永久删除此文件，无法撤销。电脑上的副本会保留。", 15, Color(0xFFB72323))
                if (action == "安装") Label("请确认来源可信。下一步需在系统安装界面确认。", 15, Secondary)
            }
            if (action != "详情") {
                ActionButton(if (action == "删除") "确认删除" else "继续安装",
                    if (action == "删除") R.drawable.trash else R.drawable.install, true) {
                    if (app.selected === selected) {
                        if (action == "删除") {
                            try {
                                selected.remove(app)
                                files = files?.filterNot { it.id == selected.id }
                                app.showNotice("文件已删除")
                            } catch (e: Exception) { app.showNotice("删除失败，请检查文件是否已变化。") }
                            revision++
                        } else app.install?.invoke(selected)
                        app.selected = null
                    }
                }
                Spacer(Modifier.height(12.dp))
            }
        } else {
            Section("VR LinkDesk", R.drawable.line_folder)
            Label("内部存储 / Android / media / " + app.packageName + " / VR LinkDesk", 13, Secondary)
            Spacer(Modifier.height(14.dp))
            Rule()
            val entries = files
            if (entries.isNullOrEmpty()) {
                Box(Modifier.fillMaxWidth().weight(1f), contentAlignment = Alignment.Center) {
                    Label(when {
                        failed -> "读取失败，正在重试…"
                        entries == null -> "正在读取文件…"
                        else -> "暂无文件。请在电脑端打开「文件管理 → VR LinkDesk 文件夹」，拖入文件即可上传。"
                    }, 15, Secondary)
                }
            } else {
                LazyColumn(Modifier.fillMaxWidth().weight(1f), state = scroll) {
                    items(entries.size, key = { entries[it].id }) { index ->
                        val file = entries[index]
                        val apk = file.name.endsWith(".apk", ignoreCase = true)
                        fun select(action: String) { app.fileAction = action; app.selected = file }
                        Row(Modifier.fillMaxWidth().padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                                BasicText(file.name, style = TextStyle(color = Ink, fontSize = 16.sp),
                                    maxLines = 2, overflow = TextOverflow.Ellipsis)
                                Label(android.text.format.Formatter.formatFileSize(app, file.size), 13, Secondary)
                            }
                            if (apk) FileIcon(R.drawable.install, "安装", file.name) { select("安装") }
                            FileIcon(R.drawable.info, "详情", file.name) { select("详情") }
                            FileIcon(R.drawable.trash, "删除", file.name) { select("删除") }
                        }
                        Rule()
                    }
                }
            }
        }
        Spacer(Modifier.height(16.dp))
        ActionButton(if (selected == null) "返回" else "返回列表", action = app::backFromFiles)
    }
}

@Composable
private fun DeviceGlyph(icon: Int) {
    Image(painterResource(icon), null, Modifier.size(18.dp), colorFilter = ColorFilter.tint(Ink))
}

@Composable
private fun ConnectionRow(icon: Int, title: String, status: String, action: (@Composable () -> Unit)? = null) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        DeviceGlyph(icon)
        Label(title, 15, Ink, modifier = Modifier.weight(1f))
        Box(Modifier.width(76.dp), contentAlignment = Alignment.Center) { ConnectionBadge(status) }
        Box(Modifier.size(134.dp, if (action == null) 26.dp else 36.dp)) { action?.invoke() }
    }
}

@Composable
private fun ComputerCard(app: SpatialApplication, computer: ComputerRow, enabled: Boolean) {
    val peer = computer.peer
    Column(Modifier.fillMaxWidth().background(Color(0xFFF3F6FA), RoundedCornerShape(14.dp)).padding(horizontal = 10.dp, vertical = 6.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            val (icon, badge) = when (computer.system) {
                "Windows" -> R.drawable.system_windows to Color(0xFF0068DA)
                "macOS" -> R.drawable.system_apple to Color(0xFF272A30)
                else -> R.drawable.line_computer to Color(0xFF56677E)
            }
            LayeredLogo(Modifier.size(32.dp), computer.system.ifBlank { "电脑" }) { back, front ->
                Box(back.background(badge, CircleShape))
                Box(front, contentAlignment = Alignment.Center) {
                    Image(painterResource(icon), null, Modifier.size(20.dp), colorFilter = ColorFilter.tint(Color.White))
                }
            }
            BasicText(computer.name.ifBlank { "等待电脑上报名称" },
                Modifier.weight(1f, fill = false), TextStyle(color = Ink, fontSize = 17.sp, fontWeight = FontWeight.SemiBold),
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            LiftedControl(Modifier.size(44.dp).semantics { contentDescription = "编辑电脑名称" },
                true, onClick = { app.editName(computer) }) { back, front -> RoundGlyph(R.drawable.edit_name, back = back, front = front) }
            AddressTag(peer)
        }
        ConnectionRow(R.drawable.connection_usb, "USB 调试", if (computer.usb) "已连接" else "未连接")
        ConnectionRow(R.drawable.connection_pair, "电脑与头显配对", "已配对") {
            ActionButton("解除配对", R.drawable.link_broken, true) { app.offerRemoval(peer) }
        }
        val wireless = enabled && computer.wireless
        ConnectionRow(R.drawable.connection_wifi, "Wi-Fi 无线调试", if (wireless) "已连接" else "未连接") {
            ActionButton("断开 Wi-Fi", R.drawable.link_broken, wireless && computer.status == "已连接") {
                app.disconnectWifi(peer)
            }
        }
        val connect = computer.status == "已断开"
        val waiting = computer.status == "等待连接"
        ConnectionRow(R.drawable.connection_assistant, "头显助手连接", if (connect) "未连接" else if (waiting) "等待重连" else computer.status) {
            ActionButton(if (connect) "连接助手" else if (waiting) "停止重试" else "断开助手",
                if (connect) R.drawable.line_link else R.drawable.link_broken, true) { app.toggleDirect(peer) }
        }
    }
}

@Composable
private fun AddressTag(peer: Pairing) {
    Label("IP  " + peer.host, 13, Color(0xFF405676), FontWeight.Medium,
        Modifier.background(Color(0xFFE1E9F5), RoundedCornerShape(6.dp)).padding(horizontal = 8.dp, vertical = 3.dp))
}

@Composable
private fun EditComputerName(app: SpatialApplication) {
    val peer = app.editing ?: return
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(28.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)) {
        Section("编辑电脑名称", R.drawable.edit_name)
        AddressTag(peer)
        Label("此名称只在这台头显上显示，最多 64 个字符。", 15, Secondary)
        BasicTextField(
            value = app.draftName,
            onValueChange = { if (it.codePointCount(0, it.length) <= 64) app.draftName = it },
            singleLine = true,
            textStyle = TextStyle(color = Ink, fontSize = 17.sp),
            modifier = Modifier.fillMaxWidth().background(Color(0xFFF3F6FA), ControlShape)
                .padding(16.dp).semantics { contentDescription = "电脑名称" },
            decorationBox = { input ->
                Box {
                    if (app.draftName.isEmpty()) Label("输入电脑名称", 17, Secondary)
                    input()
                }
            },
        )
        ActionButton("保存", R.drawable.edit_name, app.draftName.isNotBlank()) {
            app.saveName(peer, app.draftName.trim())
        }
        ActionButton("恢复默认名称", R.drawable.refresh, peer.hasAlias(app)) { app.saveName(peer, "") }
        ActionButton("取消") { app.editing = null }
    }
}

@Composable
private fun PairingSelection(app: SpatialApplication) {
    Column(Modifier.fillMaxSize().padding(28.dp)) {
        Section("选择要保留的电脑", R.drawable.line_computer)
        Rule()
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(vertical = 20.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Label("这台头显有旧版配对记录。请选择一台电脑继续配对。", 16, Secondary)
            app.migrationPeers.forEach { peer ->
                val name = peer.displayName(app).ifBlank { peer.label() }
                ActionButton("选择 $name", R.drawable.line_computer) { app.offerKeep(peer) }
                AddressTag(peer)
            }
        }
        ActionButton("返回", action = app::closeMigration)
    }
}

@Composable
private fun PairPage(app: SpatialApplication, confirmation: PairingConfirmation) {
    val keeping = confirmation.action == PairingAction.KEEP
    val removing = confirmation.action == PairingAction.REMOVE
    val pending = confirmation.peer
    Column(Modifier.fillMaxSize().padding(28.dp)) {
        Section(when {
            keeping -> "保留这台电脑？"
            removing -> "解除电脑配对？"
            else -> "允许电脑连接？"
        }, if (removing) R.drawable.link_broken else R.drawable.line_computer)
        Rule()
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(vertical = 20.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp)) {
            Label(pending.displayName(app).ifBlank { "等待电脑上报名称" }, 17, weight = FontWeight.Medium)
            AddressTag(pending)
            Label(when {
                keeping -> "确认后会解除其余电脑的配对，头显上的文件会保留。"
                removing -> "解除后，这台电脑将失去对 VR LinkDesk 文件夹的访问权限。头显上的文件会保留。"
                else -> "配对后，这台电脑将获得 VR LinkDesk 文件夹的读写权限。换电脑前需要先解除配对。"
            }, 16)
            if (removing) Label("再次使用互传需要通过 USB 重新配对。", 15, Secondary)
        }
        ActionButton(when {
            keeping -> "确认保留"
            removing -> "解除配对"
            else -> "同意配对"
        }, destructive = keeping || removing) {
            app.confirmPairing(confirmation)
        }
        Spacer(Modifier.height(12.dp))
        ActionButton(when {
            keeping -> "返回选择"
            removing -> "取消"
            else -> "拒绝"
        }) { app.cancelConfirmation(confirmation) }
    }
}

// Separate compositor planes keep the lenses in front of the gradient during gaze.
@Composable
private fun SpatialLogo() {
    LayeredLogo(Modifier.size(64.dp), "VR LinkDesk") { back, front ->
        Box(back) {
            Image(painterResource(R.drawable.icon_3d_layer_0), null, Modifier.matchParentSize())
            Image(painterResource(R.drawable.icon_3d_layer_1), null, Modifier.matchParentSize())
        }
        Image(painterResource(R.drawable.icon_3d_layer_2), null, front)
    }
}

@Composable
private fun LayeredLogo(modifier: Modifier, description: String, layers: @Composable (Modifier, Modifier) -> Unit) {
    val spatial = remember { SpatialBuild.isSpatialPlatform() }
    val group = remember { SpatialHoverEffectGroup.obtain() }
    val target = modifier.semantics { contentDescription = description }
    Box(if (spatial) target.spatialHoverEffectGroup(group).spatialHoverEffect { clipShape(CircleShape, it.size) } else target, contentAlignment = Alignment.Center) {
        RaisedPlanes(spatial, group, false, 44) { back, front ->
            layers(back.matchParentSize(), front.matchParentSize())
        }
    }
}
