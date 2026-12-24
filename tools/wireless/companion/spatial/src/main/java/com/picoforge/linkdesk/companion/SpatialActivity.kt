package com.picoforge.linkdesk.companion

import android.app.Application
import android.content.Intent
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.os.Handler
import android.os.Looper
import org.json.JSONObject
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.pico.spatial.ui.design.PicoTheme
import com.pico.spatial.ui.foundation.dsl.DefaultWindowContainer
import com.pico.spatial.ui.foundation.dsl.launch
import com.pico.spatial.ui.platform.stub.SpatialLaunchActivity



class SpatialActivity : SpatialLaunchActivity() {
    // Report the displayed computer status without exposing names, addresses or pairing data.
    override fun dump(prefix: String, fd: java.io.FileDescriptor?, writer: java.io.PrintWriter, args: Array<out String>?) {
        super.dump(prefix, fd, writer, args)
        val awake = panel.awakeEnabled
        writer.println("$prefix LinkDesk awakeKnown=${awake != null} awakeEnabled=${awake == true} awakeBusy=${panel.awakeBusy}")
        panel.state.computer?.let { row ->
            writer.println("$prefix LinkDesk row=0 wifi=${row.wireless} assistant=${row.status} named=${row.name.isNotBlank()} custom=${row.custom} system=${row.system} usb=${row.usb}")
        }
    }

    override fun onBackPressed() {
        when {
            panel.confirming -> panel.cancelConfirmation()
            panel.migrationOpen -> panel.closeMigration()
            panel.editing != null -> panel.editing = null
            panel.helpOpen -> panel.helpOpen = false
            panel.filesOpen -> panel.backFromFiles()
            else -> super.onBackPressed()
        }
    }
    private val panel get() = application as SpatialApplication
    private val handler = Handler(Looper.getMainLooper())
    private var wirelessRequestedInNewIntent = false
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
        panel.attachUpdate()
        panel.offerPairing(intent)
        if (wirelessRequestedInNewIntent) wirelessRequestedInNewIntent = false
        else panel.changeWireless { Wireless.resume(this) }
        DirectJob.resume(this)
        panel.setAwakePolling(true)
        handler.removeCallbacks(refresh)
        handler.post(refresh)
    }

    override fun onNewIntent(next: Intent) {
        super.onNewIntent(next)
        setIntent(next)
        panel.offerPairing(next)
        wirelessRequestedInNewIntent = true
        panel.changeWireless { Wireless.resume(this) }
    }

    override fun onPause() {
        handler.removeCallbacks(refresh)
        panel.setAwakePolling(false)
        panel.install = null
        panel.detachUpdate()
        panel.installUpdate = null
        super.onPause()
    }
}

internal data class UpdateState(
    val available: Boolean,
    val busy: Boolean,
    val downloading: Boolean,
    val startedAt: Long,
    val progress: Float,
    val description: String,
)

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
    private var awakeKey: Pair<String, Boolean>? = null
    private val connectivity by lazy { getSystemService(ConnectivityManager::class.java) }
    private var disconnectingWifi: Pairing? = null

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
        isWifi(contact.network) && contact.peer.isBound(this) && contact.peer.status(this) == "已连接"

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
        val computer = state.computer
        if (network == null || computer == null || computer.status != "已连接") {
            awakeContact = null
            awakeEnabled = null
            awakeKey = null
            return
        }
        val key = WirelessHeartbeat.awakeRevision to computer.wireless
        if (awakeKey == key) return
        awakeKey = key
        requestAwake("status", AwakeContact(computer.peer, network))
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
        requestAwake(if (enabled) "off" else "on", contact)
    }

    private fun requestAwake(action: String, contact: AwakeContact) {
        val writing = action != "status"
        if (writing) {
            ++awakeGeneration
            awakeBusy = true
            showNotice(if (action == "off") "正在恢复息屏时间，系统可能打开显示设置，请稍候。" else "正在开启保持头显唤醒。")
        } else readingAwake = true
        val generation = awakeGeneration
        Thread({
            var failure = ""
            val result = if (awakeGeneration != generation || !contactAvailable(contact)) null
            else runCatching { exchangeAwake(contact, action) }.onFailure {
                failure = (it as? IllegalStateException)?.message.orEmpty()
            }.getOrNull()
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
    private val update = UpdateAction.INSTANCE
    internal var updateState by mutableStateOf(UpdateState(false, false, false, 0L, -1f, "检查更新"))
        private set

    private val updateObserver = object : UpdateAction.Observer {
        override fun changed() {
            updateState = UpdateState(update.available(), update.busy(), update.downloading(),
                update.startedAt(), update.progress(), update.description())
        }

        override fun notice(message: String) = showNotice(message)

        override fun install() {
            installUpdate?.invoke()
        }
    }

    internal fun attachUpdate() {
        update.attach(updateObserver)
        update.check(this, updateObserver, false)
    }

    internal fun detachUpdate() = update.detach(updateObserver)

    internal fun updateClicked() = update.click(this, updateObserver)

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

    internal var confirmation by mutableStateOf<PairingConfirmation?>(null)
        private set
    internal val confirming get() = confirmation != null

    internal var migrationOpen by mutableStateOf(false)
        private set
    internal var migrationPeers by mutableStateOf<List<Pairing>>(emptyList())
        private set

    internal fun openMigration() {
        if (confirming || !Pairing.needsSelection(this)) {
            refresh()
            return
        }
        migrationPeers = Pairing.all(this)
        migrationOpen = true
    }

    internal fun closeMigration() {
        if (confirming) return
        migrationOpen = false
        migrationPeers = emptyList()
    }

    internal fun offerKeep(peer: Pairing) {
        if (migrationOpen && !confirming && migrationPeers.any { it === peer }) {
            confirmation = PairingConfirmation(peer, PairingAction.KEEP)
        }
    }

    private fun confirmKeep(peer: Pairing) {
        val kept = peer.keep(this)
        if (kept == null) {
            closeMigration()
            refresh()
            showNotice("配对已变更，请重新打开「已配对电脑」。")
            return
        }
        migrationPeers.filter { it.pin != kept.pin }.forEach {
            WirelessHeartbeat.clear(it.pin)
            DirectJob.stop(this, it)
        }
        closeMigration()
        DirectJob.start(this)
        refresh()
        showNotice("已保留所选电脑的配对。")
    }

    internal fun offerRemoval(peer: Pairing) {
        if (confirming || !peer.isBound(this)) return
        confirmation = PairingConfirmation(peer, PairingAction.REMOVE)
    }

    internal fun offerPairing(intent: Intent) {
        if (!intent.hasExtra("host") && !intent.hasExtra("token") && !intent.hasExtra("pin")) return
        val next = Pairing.from(this, intent) ?: return showNotice("配对信息无效，请从电脑重新发起。")
        val status = next.checkRequest(this)
        if (status != Pairing.REQUEST_READY) {
            showNotice(MainActivity.pairingRequestMessage(status))
            return
        }
        val pending = confirmation
        if (pending != null && (pending.action != PairingAction.PAIR ||
                pending.peer.checkRequest(this) == Pairing.REQUEST_READY)) return
        confirmation = PairingConfirmation(next, PairingAction.PAIR)
    }

    internal fun cancelConfirmation(expected: PairingConfirmation? = confirmation) {
        if (confirmation === expected) confirmation = null
    }

    internal fun confirmPairing(expected: PairingConfirmation) {
        if (confirmation !== expected) return
        cancelConfirmation(expected)
        val peer = expected.peer
        when (expected.action) {
            PairingAction.KEEP -> {
                confirmKeep(peer)
                return
            }
            PairingAction.REMOVE -> {
                val removed = peer.forget(this)
                if (removed) {
                    WirelessHeartbeat.clear(peer.pin)
                    DirectJob.stop(this, peer)
                    DirectJob.startRevocations(this)
                }
                showNotice(if (removed) "已解除电脑配对。" else "配对已变更，请重新打开「已配对电脑」。")
            }
            PairingAction.PAIR -> {
                val saved = peer.save(this)
                if (saved == null) {
                    showNotice(MainActivity.pairingRequestMessage(peer.checkRequest(this)))
                } else {
                    DirectJob.stop(this, saved)
                    showNotice(if (DirectJob.startApproved(this, saved)) "已配对，正在连接电脑。" else "已配对，请点连接助手重试。")
                }
            }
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
        val current = Pairing.current(this)?.takeIf { peer.isBound(this) }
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
        if (disconnectingWifi?.isBound(this) == true) return
        disconnectingWifi = current
        showNotice("正在断开这台电脑的 Wi-Fi 无线调试。")
        Thread({
            val disconnected = current.isBound(this) && runCatching {
                val pinned = PinnedConnection(current, network)
                val response = pinned.post("/v1/disconnect-wifi", JSONObject(), 2500, 5000)
                try {
                    response.responseCode == 200 && TransferSession.readJson(response).opt("ok") == true
                } finally {
                    pinned.finish(response)
                }
            }.getOrDefault(false)
            handler.post {
                if (disconnectingWifi === current) disconnectingWifi = null
                when {
                    !current.isBound(this) -> showNotice("配对已变更，请重新打开「已配对电脑」。")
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
            needsSelection = Pairing.needsSelection(this),
            computer = Pairing.current(this)?.let { ComputerRow(it, it.status(this), it.usbConnected(this),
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
        changeWireless(if (enabled) "无线调试已关闭。" else "已请求开启无线调试，请按头显系统提示允许当前 Wi-Fi 网络。") {
            Wireless.setEnabled(this, !enabled)
        }
    }

    internal fun showNotice(message: String) {
        handler.removeCallbacks(clearNotice)
        notice = message
        handler.postDelayed(clearNotice, 3200)
    }
}

internal enum class PairingAction { PAIR, REMOVE, KEEP }

internal class PairingConfirmation(val peer: Pairing, val action: PairingAction)

internal data class PanelState(
    val supported: Boolean = false,
    val unsupported: Boolean = false,
    val enabled: Boolean = false,
    val automatic: Boolean = false,
    val needsSelection: Boolean = false,
    val computer: ComputerRow? = null,
)

internal data class ComputerRow(val peer: Pairing, val status: String, val usb: Boolean, val wireless: Boolean,
    val name: String, val custom: Boolean, val system: String)
