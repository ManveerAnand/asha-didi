package `in`.ashadidi.app

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.getcapacitor.JSObject
import com.getcapacitor.PermissionState
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin
import com.getcapacitor.annotation.Permission
import com.getcapacitor.annotation.PermissionCallback
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.text.NumberFormat
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.TimeUnit

/**
 * The ASHA's notices on the phone: Do Not Disturb state, the notification permission, and a slow check while the app is in
 * the background. No Firebase and no foreground service, so the check lasts only as long as Android keeps this process alive.
 *
 * What the notification says is only the kind, a count and an amount: never a name or a symptom, and its lock-screen
 * version says nothing at all. Android itself silences the notification under Do Not Disturb.
 */
@CapacitorPlugin(
    name = "Notice",
    permissions = [Permission(alias = NoticePlugin.ALIAS, strings = [Manifest.permission.POST_NOTIFICATIONS])]
)
class NoticePlugin : Plugin() {

    companion object {
        const val ALIAS = "notifications"
        private const val CHANNEL = "supervisor_notices"
        private const val NOTIFICATION_ID = 4107
        private const val EXTRA_ID = "notice_id"
        private const val POLL_SECONDS = 60L
    }

    // Set by watch() from the web side; read on the polling thread.
    @Volatile private var url = ""
    @Volatile private var workspace = ""
    @Volatile private var known = 0
    @Volatile private var labels = JSONObject()
    private val unseen = LinkedHashMap<Int, Pair<String, Long>>() // id -> kind, amount; only touched on the polling thread
    private var poller: ScheduledExecutorService? = null

    override fun load() {
        handleLaunch(activity?.intent)
    }

    override fun handleOnNewIntent(intent: Intent) {
        super.handleOnNewIntent(intent)
        handleLaunch(intent)
    }

    // A tap on the notification: the web side is told which notice to open (kept until it listens, for a cold start).
    private fun handleLaunch(intent: Intent?) {
        val id = intent?.getIntExtra(EXTRA_ID, -1) ?: -1
        if (id < 0) return
        intent?.removeExtra(EXTRA_ID)
        notifyListeners("open", JSObject().put("id", id), true)
    }

    override fun handleOnPause() {
        super.handleOnPause()
        if (url.isEmpty() || poller != null) return
        poller = Executors.newSingleThreadScheduledExecutor().also {
            it.scheduleWithFixedDelay({ check() }, POLL_SECONDS, POLL_SECONDS, TimeUnit.SECONDS)
        }
    }

    override fun handleOnResume() {
        super.handleOnResume()
        poller?.shutdownNow()
        poller = null
        unseen.clear()
        NotificationManagerCompat.from(context).cancel(NOTIFICATION_ID) // the web side catches up on its own, once
    }

    override fun handleOnDestroy() {
        poller?.shutdownNow()
        poller = null
        super.handleOnDestroy()
    }

    @PluginMethod
    fun state(call: PluginCall) {
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val filter = manager.currentInterruptionFilter
        call.resolve(JSObject().put("dnd", filter > NotificationManager.INTERRUPTION_FILTER_ALL).put("permission", permission()))
    }

    @PluginMethod
    fun requestPermission(call: PluginCall) {
        if (permission() == "prompt") requestPermissionForAlias(ALIAS, call, "permissionResult")
        else call.resolve(JSObject().put("permission", permission()))
    }

    @PermissionCallback
    private fun permissionResult(call: PluginCall) {
        call.resolve(JSObject().put("permission", permission()))
    }

    @PluginMethod
    fun watch(call: PluginCall) {
        url = call.getString("url") ?: ""
        workspace = call.getString("workspace") ?: ""
        known = call.getInt("known") ?: 0
        labels = call.getObject("labels") ?: JSONObject()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(CHANNEL, labels.optString("channel", "Notices"), NotificationManager.IMPORTANCE_DEFAULT)
            channel.lockscreenVisibility = NotificationCompat.VISIBILITY_PRIVATE
            (context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).createNotificationChannel(channel)
        }
        call.resolve()
    }

    private fun permission(): String {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            return if (NotificationManagerCompat.from(context).areNotificationsEnabled()) "granted" else "denied"
        }
        return when (getPermissionState(ALIAS)) {
            PermissionState.GRANTED -> if (NotificationManagerCompat.from(context).areNotificationsEnabled()) "granted" else "denied"
            PermissionState.DENIED -> "denied"
            else -> "prompt"
        }
    }

    private fun check() {
        try {
            val connection = URL(url).openConnection() as HttpURLConnection
            connection.connectTimeout = 8_000
            connection.readTimeout = 8_000
            connection.setRequestProperty("X-Demo-Workspace", workspace)
            val items = try {
                JSONObject(connection.inputStream.bufferedReader().readText()).getJSONArray("items")
            } finally {
                connection.disconnect()
            }
            var newest = known
            for (index in 0 until items.length()) {
                val item = items.getJSONObject(index)
                val id = item.getInt("id")
                if (id > known && !item.optBoolean("read")) unseen[id] = Pair(item.optString("kind"), item.optDouble("amount", 0.0).toLong())
                if (id > newest) newest = id
            }
            known = newest
            if (unseen.isNotEmpty()) post()
        } catch (_: Exception) {
            // offline or the server is restarting: the next round tries again
        }
    }

    private fun post() {
        if (permission() != "granted") return
        val queries = unseen.filterValues { it.first == "query" }
        val approvals = unseen.filterValues { it.first == "approved" }
        val amount = "₹" + NumberFormat.getIntegerInstance(Locale("en", "IN")).format(approvals.values.sumOf { it.second })
        val text = when {
            approvals.isEmpty() && queries.size == 1 -> labels.optString("query")
            approvals.isEmpty() -> labels.optString("queries").replace("{count}", queries.size.toString())
            queries.isEmpty() -> labels.optString("approved").replace("{count}", approvals.size.toString()).replace("{amount}", amount)
            else -> labels.optString("many").replace("{count}", unseen.size.toString())
        }
        val title = labels.optString("title", "ASHA Didi")
        val opens = Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .putExtra(EXTRA_ID, (queries.keys.maxOrNull() ?: (unseen.keys.maxOrNull() ?: 0)))
        val tap = PendingIntent.getActivity(context, 0, opens, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val lockScreen = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_notice).setContentTitle(title).setContentText(labels.optString("hidden")).build()
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_notice).setContentTitle(title).setContentText(text)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE).setPublicVersion(lockScreen)
            .setCategory(NotificationCompat.CATEGORY_MESSAGE).setAutoCancel(true).setContentIntent(tap).build()
        NotificationManagerCompat.from(context).notify(NOTIFICATION_ID, notification)
    }
}
