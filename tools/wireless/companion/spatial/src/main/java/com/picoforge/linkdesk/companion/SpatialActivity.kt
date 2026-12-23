package com.picoforge.linkdesk.companion

import android.app.Application
import android.content.Intent
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import java.io.File
import org.json.JSONObject
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.pico.spatial.ui.design.PicoTheme
import com.pico.spatial.ui.foundation.dsl.DefaultWindowContainer
import com.pico.spatial.ui.foundation.dsl.launch
import com.pico.spatial.ui.platform.stub.SpatialLaunchActivity



class SpatialActivity : SpatialLaunchActivity() {
    // Report the displayed rows in order without exposing device names, addresses or pairing data.
    override fun dump(prefix: String, fd: java.io.FileDescriptor?, writer: java.io.PrintWriter, args: Array<out String>?) {
        super.dump(prefix, fd, writer, args)
        val awake = panel.awakeEnabled
        writer.println("$prefix LinkDesk awakeKnown=${awake != null} awakeEnabled=${awake == true} awakeBusy=${panel.awakeBusy}")
        panel.state.computers.forEachIndexed { index, row ->
            writer.println("$prefix LinkDesk row=$index wifi=${row.wireless} assistant=${row.status} named=${row.name.isNotBlank()} custom=${row.custom} system=${row.system} usb=${row.usb}")
        }
    }

    override fun onBackPressed() {
        when {
            panel.confirming -> panel.cancelConfirmation()
            panel.editing != null -> panel.editing = null
            panel.helpOpen -> panel.helpOpen = false
            panel.filesOpen -> panel.backFromFiles()
            else -> super.onBackPressed()
        }
    }
    private val panel get() = application as SpatialApplication
    private val handler = Handler(Looper.getMainLooper())
    private val refresh = object : Runnable {
        override fun run() {
            panel.refresh()
            DirectJob.resume(this@SpatialActivity)
            handler.postDelayed(this, 2000)
        }
    }

    override fun onResume() {
        super.onResume()
        panel.install = { MainActivity.installFile(this, it, panel::showNotice) }
        panel.installUpdate = { MainActivity.installUpdate(this, panel::showNotice) }
        panel.checkUpdate(manual = false)
        panel.offerPairing(intent)
        panel.changeWireless { Wireless.resume(this) }
        DirectJob.resume(this)
        panel.setAwakePolling(true)
        handler.removeCallbacks(refresh)
        handler.post(refresh)
    }

    override fun onNewIntent(next: Intent) {
        super.onNewIntent(next)
        setIntent(next)
        panel.offerPairing(next)
    }

    override fun onPause() {
        handler.removeCallbacks(refresh)
        panel.setAwakePolling(false)
        panel.install = null
        panel.installUpdate = null
        super.onPause()
    }
}

class SpatialApplication : Application() {
    private data class AwakeContact(val peer: Pairing, val network: Network)
    private data class AwakeResult(val contact: AwakeContact, val enabled: Boolean, val message: String)

    internal var awakeEnabled by mutableStateOf<Boolean?>(null)
        private set
    internal var awakeBusy by mutableStateOf(false)
        private set
    private var awakeContact: AwakeContact? = null
    private var awakePolling = false
    private var readingAwake = false
    private var awakeRetryAt = 0L
    @Volatile private var awakeGeneration = 0
    private var awakeKey: Pair<String, List<Pair<String, Boolean>>>? = null
    private val connectivity by lazy { getSystemService(ConnectivityManager::class.java) }
    private val disconnectingWifi = mutableSetOf<String>()

    internal fun setAwakePolling(active: Boolean) {
        if (awakePolling == active) return
        awakePolling = active
        ++awakeGeneration
        awakeKey = null
        awakeRetryAt = 0L
        awakeContact = null
        awakeEnabled = null
    }

    private fun isWifi(network: Network): Boolean =
        connectivity?.getNetworkCapabilities(network)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true

    private fun contactAvailable(contact: AwakeContact): Boolean =
        isWifi(contact.network) && contact.peer.status(this) == "已连接"

    private fun refreshAwake() {
        if (!awakePolling) return
        if (awakeContact?.let(::contactAvailable) == false) {
            awakeContact = null
            awakeEnabled = null
            awakeKey = null
        }
        if (readingAwake || awakeBusy) return
        if (android.os.SystemClock.elapsedRealtime() < awakeRetryAt) return
        val network = connectivity?.activeNetwork?.takeIf(::isWifi)
            ?: connectivity?.allNetworks?.firstOrNull(::isWifi)
        val peers = state.computers.filter { it.status == "已连接" }.map { it.peer }
        if (network == null || peers.isEmpty()) {
            awakeContact = null
            awakeEnabled = null
            return
        }
        val key = WirelessHeartbeat.awakeRevision to state.computers.filter { it.status == "已连接" }
            .map { it.peer.pin to it.wireless }.sortedBy { it.first }
        if (awakeKey == key) return
        awakeKey = key
        val preferred = awakeContact?.peer?.pin
        val contacts = peers.sortedBy { it.pin != preferred }.map { AwakeContact(it, network) }
        requestAwake("status", contacts)
    }

    internal fun toggleAwake() {
        if (!awakePolling || awakeBusy) return
        val enabled = awakeEnabled ?: return
        val contact = awakeContact?.takeIf(::contactAvailable)
        if (contact == null) {
            refreshAwake()
            showNotice("已断开电脑连接，请等待重新连接。")
            return
        }
        requestAwake(if (enabled) "off" else "on", listOf(contact))
    }

    private fun requestAwake(action: String, contacts: List<AwakeContact>) {
        val writing = action != "status"
        if (writing) {
            ++awakeGeneration
            awakeBusy = true
            showNotice(if (action == "off") "正在恢复息屏时间，系统可能打开显示设置，请稍候。" else "正在开启保持头显唤醒。")
        } else readingAwake = true
        val generation = awakeGeneration
        Thread({
            var failure = ""
            val result = contacts.firstNotNullOfOrNull { contact ->
                if (awakeGeneration != generation || !contactAvailable(contact)) null
                else runCatching { exchangeAwake(contact, action) }.onFailure {
                    failure = (it as? IllegalStateException)?.message.orEmpty()
                }.getOrNull()
            }
            handler.post {
                if (writing) awakeBusy = false else readingAwake = false
                if (generation == awakeGeneration && awakePolling) {
                    val current = result?.takeIf { contactAvailable(it.contact) }
                    awakeContact = current?.contact
                    awakeEnabled = current?.enabled
                    if (current == null) {
                        awakeKey = null
                        awakeRetryAt = android.os.SystemClock.elapsedRealtime() + 10_000
                    } else awakeRetryAt = 0L
                    if (writing) {
                        showNotice(when {
                            current == null || current.enabled != (action == "on") ->
                                failure.ifBlank { "未能确认头显唤醒状态，请等待状态刷新后重试。" }
                            current.message.isNotBlank() -> current.message
                            current.enabled -> "已开启保持头显唤醒。"
                            else -> "已关闭保持头显唤醒。"
                        })
                    }
                }
                refreshAwake()
            }
        }, "linkdesk-headset-awake").start()
    }

    private fun exchangeAwake(contact: AwakeContact, action: String): AwakeResult? {
        val pinned = PinnedConnection(contact.peer, contact.network)
        val response = pinned.post("/v1/awake", JSONObject().put("action", action), 2500,
            if (action == "status") 2500 else 75_000)
        try {
            if (response.responseCode != 200) {
                val reader = response.errorStream?.bufferedReader()
                val chars = CharArray(512)
                val count = reader?.use { it.read(chars) } ?: -1
                val error = if (count > 0) runCatching { JSONObject(String(chars, 0, count)).optString("error") }.getOrNull().orEmpty() else ""
                throw IllegalStateException(error.take(120).ifBlank { "无法读取头显唤醒状态，请检查电脑连接。" })
            }
            val data = TransferSession.readJson(response)
            if (data.get("supported") != true) throw IllegalStateException(data.optString("message").take(120).ifBlank { "当前头显不支持此唤醒操作。" })
            val enabled = data.get("enabled") as? Boolean ?: return null
            val message = (data.opt("message") as? String).orEmpty().trim().take(120)
            return AwakeResult(contact, enabled, message)
        } finally {
            pinned.finish(response)
        }
    }

    internal var install: ((TransferFolder.Entry) -> Unit)? = null
    internal var installUpdate: (() -> Unit)? = null
    internal val currentVersion by lazy { CompanionUpdate.current(this) }
    internal var availableUpdate by mutableStateOf<CompanionUpdate?>(null)
        private set
    internal var updateBusy by mutableStateOf(false)
        private set
    private var checkedAt: Long? = null
    private var verifiedUpdate: Pair<String, File>? = null

    internal fun checkUpdate(manual: Boolean) {
        if (updateBusy) return
        val now = SystemClock.elapsedRealtime()
        if (!manual && checkedAt?.let { now - it < 60_000 } == true) return
        checkedAt = now
        updateBusy = true
        if (manual) showNotice("正在检查更新。")
        Thread({
            val result = runCatching { CompanionUpdate.check(this) }
            handler.post {
                updateBusy = false
                result.onSuccess { update ->
                    availableUpdate = update
                    if (update != null) showNotice("发现新版本 " + update.version + "。")
                    else if (manual) showNotice("当前已是最新版本。")
                }.onFailure { error ->
                    if (error is CompanionUpdate.NoHeadsetPackage) {
                        availableUpdate = null
                        if (manual) showNotice("新版本暂无可用头显安装包。")
                    } else if (manual) {
                        showNotice("无法检查更新，请检查网络后重试。")
                    }
                }
            }
        }, "linkdesk-update-check").start()
    }

    internal fun downloadUpdate() {
        if (updateBusy) return
        val update = availableUpdate ?: return
        val ready = verifiedUpdate
        if (ready != null && ready.first == update.version && ready.second.isFile) {
            installUpdate?.invoke()
            return
        }
        verifiedUpdate = null
        updateBusy = true
        showNotice("正在下载并验证更新。")
        Thread({
            val result = runCatching { update.download(this) }
            handler.post {
                updateBusy = false
                result.onSuccess { file ->
                    verifiedUpdate = update.version to file
                    val launchInstaller = installUpdate
                    if (launchInstaller != null) launchInstaller()
                    else showNotice("更新已下载，请点击更新继续安装。")
                }.onFailure {
                    showNotice("下载或验证更新失败，请重试。")
                }
            }
        }, "linkdesk-update-download").start()
    }
    internal var helpOpen by mutableStateOf(false)
    internal var filesOpen by mutableStateOf(false)
    internal var selected by mutableStateOf<TransferFolder.Entry?>(null)
    internal var fileAction by mutableStateOf("")
    internal fun backFromFiles() {
        if (selected != null) selected = null else filesOpen = false
    }
    internal var state by mutableStateOf(PanelState())
        private set
    internal var notice by mutableStateOf<String?>(null)
        private set
    internal var editing by mutableStateOf<Pairing?>(null)
    internal var draftName by mutableStateOf("")

    internal fun editName(row: ComputerRow) {
        draftName = row.name
        editing = row.peer
    }

    internal fun saveName(peer: Pairing, value: String) {
        if (editing !== peer) return
        if (!peer.rename(this, value)) return showNotice("名称保存失败，请检查名称或配对状态。")
        editing = null
        refresh()
        showNotice(if (value.isEmpty()) "已恢复默认名称。" else "已保存电脑名称。")
    }

    internal var confirming by mutableStateOf(false)
    internal var candidate by mutableStateOf<Pairing?>(null)
    internal var removing by mutableStateOf<Pairing?>(null)

    internal fun offerRemoval(peer: Pairing) {
        removing = peer
        confirming = true
    }
    internal fun offerPairing(intent: Intent) {
        if (!intent.hasExtra("host") && !intent.hasExtra("token") && !intent.hasExtra("pin")) return
        cancelConfirmation()
        val next = Pairing.from(intent) ?: return showNotice("配对信息无效，请从电脑重新发起。")
        candidate = next
        confirming = true
    }
    internal fun cancelConfirmation() {
        confirming = false
        candidate = null
        removing = null
    }

    internal fun confirmPairing(expected: Pairing, remove: Boolean) {
        if (!confirming || (if (remove) removing else candidate) !== expected) return
        cancelConfirmation()
        if (remove) {
            val removed = expected.forget(this)
            if (removed) {
                WirelessHeartbeat.clear(expected.pin)
                DirectJob.stop(this, expected)
            }
            showNotice(if (removed) "已撤销电脑配对。" else "配对已变更，请重新选择。")
        } else {
            val saved = expected.save(this)
            DirectJob.stop(this, saved)
            showNotice(if (DirectJob.startApproved(this, saved)) "已配对，正在连接电脑。" else "已配对，请点连接电脑重试。")
        }
        refresh()
    }

    internal fun toggleDirect(peer: Pairing) {
        val connect = !peer.isActive(this)
        val current = peer.changeActive(this, connect) ?: return refresh()
        DirectJob.stop(this, current)
        showNotice(when {
            !connect -> "已断开与这台电脑的助手连接。"
            DirectJob.start(this, current) -> "正在连接电脑。"
            else -> "暂时无法连接，请重试。"
        })
        refresh()
    }

    internal fun disconnectWifi(peer: Pairing) {
        val current = Pairing.all(this).firstOrNull { it.pin == peer.pin && it.token == peer.token }
        if (current == null) {
            showNotice("配对已变更，请重新选择。")
            refresh()
            return
        }
        val network = connectivity.activeNetwork?.takeIf(::isWifi)
            ?: connectivity.allNetworks.firstOrNull(::isWifi)
        if (network == null) {
            showNotice("当前没有可用的 Wi-Fi 连接，请连接后重试。")
            return
        }
        if (!disconnectingWifi.add(current.pin)) return
        showNotice("正在断开这台电脑的 Wi-Fi 无线调试。")
        Thread({
            val disconnected = runCatching {
                val pinned = PinnedConnection(current, network)
                val response = pinned.post("/v1/disconnect-wifi", JSONObject(), 2500, 5000)
                try {
                    response.responseCode == 200 && TransferSession.readJson(response).opt("ok") == true
                } finally {
                    pinned.finish(response)
                }
            }.getOrDefault(false)
            handler.post {
                disconnectingWifi.remove(current.pin)
                val stillPaired = Pairing.all(this).any { it.pin == current.pin && it.token == current.token }
                when {
                    !stillPaired -> showNotice("配对已变更，请重新选择。")
                    disconnected -> {
                        WirelessHeartbeat.clear(current.pin)
                        showNotice("已断开这台电脑的 Wi-Fi 无线调试。")
                    }
                    else -> showNotice("断开这台电脑的 Wi-Fi 无线调试失败，请重试。")
                }
                refresh()
            }
        }, "linkdesk-wifi-disconnect").start()
    }

    private val handler = Handler(Looper.getMainLooper())
    private val clearNotice = Runnable { notice = null }

    override fun onCreate() {
        super.onCreate()
        TransferFolder.initialize(this)
        refresh()
        launch {
            DefaultWindowContainer {
                PicoTheme {
                    LinkDeskPanel(this@SpatialApplication, state, notice, ::setAutomatic, ::toggleWireless)
                }
            }
        }
    }

    internal fun refresh() {
        if (!Wireless.enabled(this)) WirelessHeartbeat.reset()
        state = PanelState(
            supported = Wireless.supported(this),
            unsupported = Wireless.state(this) == WirelessSupport.State.UNSUPPORTED,
            enabled = Wireless.enabled(this),
            automatic = Wireless.automatic(this),
            computers = Pairing.all(this).map { ComputerRow(it, it.status(this), it.usbConnected(this),
                WirelessHeartbeat.connected(it.pin), it.displayName(this), it.hasAlias(this), it.computerSystem(this)) },
        )
        refreshAwake()
    }

    internal fun changeWireless(message: String? = null, action: () -> Unit) {
        try {
            action()
            message?.let(::showNotice)
        } catch (error: IllegalStateException) {
            showNotice(error.message ?: "无线调试设置失败，请重试。")
        } finally {
            refresh()
        }
    }

    private fun setAutomatic(enabled: Boolean) {
        changeWireless(if (enabled) "自动开启已设置。" else "自动开启已关闭。") {
            Wireless.setAutomatic(this, enabled)
        }
    }

    private fun toggleWireless() {
        val enabled = Wireless.enabled(this)
        changeWireless(if (enabled) "无线调试已关闭。" else "无线调试已开启。") {
            Wireless.setEnabled(this, !enabled)
        }
    }

    internal fun showNotice(message: String) {
        handler.removeCallbacks(clearNotice)
        notice = message
        handler.postDelayed(clearNotice, 3200)
    }
}

internal data class PanelState(
    val supported: Boolean = false,
    val unsupported: Boolean = false,
    val enabled: Boolean = false,
    val automatic: Boolean = false,
    val computers: List<ComputerRow> = emptyList(),
)

internal data class ComputerRow(val peer: Pairing, val status: String, val usb: Boolean, val wireless: Boolean,
    val name: String, val custom: Boolean, val system: String)
