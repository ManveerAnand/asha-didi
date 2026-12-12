package `in`.ashadidi.app

import android.Manifest
import android.app.AlertDialog
import android.content.ComponentName
import android.content.Intent
import android.media.AudioManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.speech.RecognitionListener
import android.speech.RecognitionSupport
import android.speech.RecognitionSupportCallback
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import androidx.core.app.ActivityCompat
import com.getcapacitor.JSArray
import com.getcapacitor.JSObject
import com.getcapacitor.PermissionState
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin
import com.getcapacitor.annotation.Permission
import com.getcapacitor.annotation.PermissionCallback
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * On-device Hindi speech recognition plugin for ASHA Didi.
 *
 * Uses SpeechRecognizer.createOnDeviceSpeechRecognizer on Android 12+ (API 31+)
 * and falls back to createSpeechRecognizer + EXTRA_PREFER_OFFLINE on earlier versions.
 * Emits: "partial", "final", "error", "end".
 */
@CapacitorPlugin(
    name = "OfflineSpeech",
    permissions = [
        Permission(
            alias = OfflineSpeechPlugin.MIC_ALIAS,
            strings = [Manifest.permission.RECORD_AUDIO]
        )
    ]
)
class OfflineSpeechPlugin : Plugin() {

    companion object {
        const val MIC_ALIAS = "microphone"
        private const val DEFAULT_LANG = "hi-IN"
        private const val SUPPORT_CHECK_TIMEOUT_MS = 1500L
        private const val STOP_CLEANUP_DELAY_MS = 1200L
        // Pixel's recogniser plays its start/stop beep on the media stream; others use notification/system.
        private val EARCON_STREAMS = intArrayOf(AudioManager.STREAM_MUSIC, AudioManager.STREAM_NOTIFICATION, AudioManager.STREAM_SYSTEM)
        private const val UNMUTE_DELAY_MS = 350L
    }

    private val mainHandler = Handler(Looper.getMainLooper())
    private val supportExecutor = Executors.newSingleThreadExecutor()

    private var recognizer: SpeechRecognizer? = null
    private var stopFallback: Runnable? = null
    private var sessionActive = false
    private val endEmitted = AtomicBoolean(true)
    private val mutedStreams = mutableListOf<Int>()
    private val unmuteLater = Runnable { muteEarcons(false) }
    private val unmuteWaiters = mutableListOf<PluginCall>()

    /** Didi's voice plays on the muted media stream too: speech waits here until the streams are back. */
    @PluginMethod
    fun whenUnmuted(call: PluginCall) {
        mainHandler.post {
            if (mutedStreams.isEmpty()) call.resolve() else unmuteWaiters.add(call)
        }
    }

    @PluginMethod
    fun isAvailable(call: PluginCall) {
        val lang = call.getString("lang")?.trim().takeUnless { it.isNullOrEmpty() } ?: DEFAULT_LANG
        mainHandler.post {
            val onDevice = isOnDeviceSupported()
            val general = SpeechRecognizer.isRecognitionAvailable(context)
            val available = onDevice || general
            val perm = permissionName(getPermissionState(MIC_ALIAS))

            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && onDevice) {
                checkApi33HindiSupport(call, lang, available, onDevice, perm)
                return@post
            }

            val result = JSObject().apply {
                put("available", available)
                put("onDevice", onDevice)
                put("hindiSupported", available)
                put("permission", perm)
                put("sdkInt", Build.VERSION.SDK_INT)
            }
            call.resolve(result)
        }
    }

    @PluginMethod
    fun requestMicPermission(call: PluginCall) {
        val state = getPermissionState(MIC_ALIAS)
        if (state == PermissionState.GRANTED) {
            call.resolve(
                JSObject().apply {
                    put("granted", true)
                    put("permission", "granted")
                }
            )
            return
        }

        val skipNativeRationale = call.getBoolean("skipNativeRationale", false) ?: false
        val currentActivity = activity
        val shouldShow = !skipNativeRationale && currentActivity != null && (
            call.getBoolean("showRationale", false) == true ||
                ActivityCompat.shouldShowRequestPermissionRationale(
                    currentActivity,
                    Manifest.permission.RECORD_AUDIO
                )
            )

        if (shouldShow && currentActivity != null) {
            mainHandler.post {
                if (currentActivity.isFinishing || currentActivity.isDestroyed) {
                    call.resolve(JSObject().put("granted", false).put("permission", "denied"))
                    return@post
                }
                AlertDialog.Builder(currentActivity)
                    .setTitle("माइक की अनुमति चाहिए")
                    .setMessage("आवाज़ से घर की जाँच लिखने के लिए माइक की अनुमति दीजिए। नेट बंद होने पर भी आपकी आवाज़ फ़ोन में ही समझी जाती है।")
                    .setCancelable(true)
                    .setPositiveButton("अनुमति दें") { _, _ ->
                        requestPermissionForAlias(MIC_ALIAS, call, "micPermissionCallback")
                    }
                    .setNegativeButton("हाथ से लिखूँगी") { _, _ ->
                        call.resolve(
                            JSObject().apply {
                                put("granted", false)
                                put("permission", "denied")
                            }
                        )
                    }
                    .setOnCancelListener {
                        call.resolve(
                            JSObject().apply {
                                put("granted", false)
                                put("permission", "denied")
                            }
                        )
                    }
                    .show()
            }
        } else {
            requestPermissionForAlias(MIC_ALIAS, call, "micPermissionCallback")
        }
    }

    @PermissionCallback
    private fun micPermissionCallback(call: PluginCall) {
        val state = getPermissionState(MIC_ALIAS)
        call.resolve(
            JSObject().apply {
                put("granted", state == PermissionState.GRANTED)
                put("permission", permissionName(state))
            }
        )
    }

    @PluginMethod
    fun start(call: PluginCall) {
        if (getPermissionState(MIC_ALIAS) != PermissionState.GRANTED) {
            val currentActivity = activity
            val showNativeRationale = !(call.getBoolean("skipNativeRationale", false) ?: false) &&
                currentActivity != null &&
                ActivityCompat.shouldShowRequestPermissionRationale(
                    currentActivity,
                    Manifest.permission.RECORD_AUDIO
                )
            if (showNativeRationale && currentActivity != null) {
                mainHandler.post {
                    if (currentActivity.isFinishing || currentActivity.isDestroyed) {
                        call.reject("not-allowed")
                        return@post
                    }
                    AlertDialog.Builder(currentActivity)
                        .setTitle("माइक की अनुमति चाहिए")
                        .setMessage("आवाज़ से घर की जाँच लिखने के लिए माइक की अनुमति दीजिए। नेट बंद होने पर भी आपकी आवाज़ फ़ोन में ही समझी जाती है।")
                        .setCancelable(true)
                        .setPositiveButton("अनुमति दें") { _, _ ->
                            requestPermissionForAlias(MIC_ALIAS, call, "startPermissionCallback")
                        }
                        .setNegativeButton("हाथ से लिखूँगी") { _, _ ->
                            call.reject("not-allowed")
                        }
                        .setOnCancelListener {
                            call.reject("not-allowed")
                        }
                        .show()
                }
            } else {
                requestPermissionForAlias(MIC_ALIAS, call, "startPermissionCallback")
            }
            return
        }
        startListeningInternal(call)
    }

    @PermissionCallback
    private fun startPermissionCallback(call: PluginCall) {
        if (getPermissionState(MIC_ALIAS) != PermissionState.GRANTED) {
            notifyListeners(
                "error",
                JSObject().apply {
                    put("code", "not-allowed")
                    put("nativeCode", SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS)
                    put("message", "Microphone permission denied")
                }
            )
            call.reject("not-allowed")
            return
        }
        startListeningInternal(call)
    }

    @PluginMethod
    fun stop(call: PluginCall) {
        val cancel = call.getBoolean("cancel", false) ?: false
        mainHandler.post {
            stopFallback?.let { mainHandler.removeCallbacks(it) }
            stopFallback = null
            val active = recognizer
            if (active == null) {
                emitEndOnce("stopped")
                call.resolve()
                return@post
            }
            if (cancel) {
                try {
                    active.cancel()
                } catch (_: Exception) {
                    // Ignore already-stopped errors
                }
                destroyRecognizerLocked()
                emitEndOnce("cancelled")
                call.resolve()
                return@post
            }
            try {
                active.stopListening()
            } catch (_: Exception) {
                destroyRecognizerLocked()
                emitEndOnce("stopped")
                call.resolve()
                return@post
            }
            val cleanup = Runnable {
                destroyRecognizerLocked()
                emitEndOnce("stopped")
            }
            stopFallback = cleanup
            mainHandler.postDelayed(cleanup, STOP_CLEANUP_DELAY_MS)
            call.resolve()
        }
    }

    @PluginMethod
    fun openOfflinePackSettings(call: PluginCall) {
        val lang = call.getString("lang")?.trim().takeUnless { it.isNullOrEmpty() } ?: DEFAULT_LANG
        val triggerDownload = call.getBoolean("triggerDownload", true) ?: true

        mainHandler.post {
            var triggered = false
            if (triggerDownload && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && isOnDeviceSupported()) {
                try {
                    val temp = SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
                    temp.triggerModelDownload(buildRecognizerIntent(lang, preferOffline = true))
                    triggered = true
                    mainHandler.postDelayed({
                        try {
                            temp.destroy()
                        } catch (_: Exception) {
                            // Ignore cleanup failure
                        }
                    }, 500L)
                } catch (_: Exception) {
                    triggered = false
                }
            }

            val candidates = listOf(
                "google_offline_pack" to Intent().setComponent(
                    ComponentName(
                        "com.google.android.googlequicksearchbox",
                        "com.google.android.voicesearch.greco3.languagepack.InstallActivity"
                    )
                ),
                "google_tts_voice_pack" to Intent().setComponent(
                    ComponentName(
                        "com.google.android.tts",
                        "com.google.android.apps.speech.tts.googletts.local.voicepack.ui.VoiceDataInstallActivity"
                    )
                ),
                "tts_settings" to Intent("com.android.settings.TTS_SETTINGS"),
                "voice_input_settings" to Intent(Settings.ACTION_VOICE_INPUT_SETTINGS),
                "device_settings" to Intent(Settings.ACTION_SETTINGS)
            )

            var openedTarget = ""
            val pm = context.packageManager
            for ((name, intent) in candidates) {
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                if (intent.resolveActivity(pm) != null) {
                    try {
                        context.startActivity(intent)
                        openedTarget = name
                        break
                    } catch (_: Exception) {
                        // Try next fallback screen if OEM blocks direct component launch
                    }
                }
            }

            call.resolve(
                JSObject().apply {
                    put("opened", openedTarget.isNotEmpty() || triggered)
                    put("triggeredDownload", triggered)
                    put("target", openedTarget)
                }
            )
        }
    }

    override fun handleOnPause() {
        super.handleOnPause()
        mainHandler.post {
            if (sessionActive) {
                try {
                    recognizer?.cancel()
                } catch (_: Exception) {
                    // Ignore
                }
                destroyRecognizerLocked()
                emitEndOnce("paused")
            }
        }
    }

    override fun handleOnDestroy() {
        mainHandler.post {
            try {
                recognizer?.cancel()
            } catch (_: Exception) {
                // Ignore
            }
            destroyRecognizerLocked()
            muteEarcons(false)
        }
        supportExecutor.shutdownNow()
        super.handleOnDestroy()
    }

    private fun isOnDeviceSupported(): Boolean {
        return Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
            SpeechRecognizer.isOnDeviceRecognitionAvailable(context)
    }

    private fun permissionName(state: PermissionState?): String {
        return when (state) {
            PermissionState.GRANTED -> "granted"
            PermissionState.DENIED -> "denied"
            PermissionState.PROMPT_WITH_RATIONALE -> "prompt-with-rationale"
            else -> "prompt"
        }
    }

    private fun matchesHindi(tag: String, requestedLang: String): Boolean {
        val normTag = tag.replace('_', '-').lowercase()
        val normReq = requestedLang.replace('_', '-').lowercase()
        return normTag == normReq || normTag == "hi" || normTag.startsWith("hi-")
    }

    private fun checkApi33HindiSupport(
        call: PluginCall,
        lang: String,
        available: Boolean,
        onDevice: Boolean,
        perm: String
    ) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return
        val settled = AtomicBoolean(false)
        var temp: SpeechRecognizer? = null

        fun finish(hindiInstalled: Boolean?, hindiSupported: Boolean) {
            if (!settled.compareAndSet(false, true)) return
            mainHandler.post {
                try {
                    temp?.destroy()
                } catch (_: Exception) {
                    // Ignore
                }
                temp = null
            }
            val result = JSObject().apply {
                put("available", available)
                put("onDevice", onDevice)
                if (hindiInstalled != null) put("hindiInstalled", hindiInstalled)
                put("hindiSupported", hindiSupported)
                put("permission", perm)
                put("sdkInt", Build.VERSION.SDK_INT)
            }
            call.resolve(result)
        }

        val timeoutRunnable = Runnable { finish(null, available) }
        mainHandler.postDelayed(timeoutRunnable, SUPPORT_CHECK_TIMEOUT_MS)

        try {
            temp = SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
            temp?.checkRecognitionSupport(
                buildRecognizerIntent(lang, preferOffline = true),
                supportExecutor,
                object : RecognitionSupportCallback {
                    override fun onSupportResult(recognitionSupport: RecognitionSupport) {
                        mainHandler.removeCallbacks(timeoutRunnable)
                        val installed = recognitionSupport.installedOnDeviceLanguages
                            .any { matchesHindi(it, lang) }
                        val supported = installed ||
                            recognitionSupport.supportedOnDeviceLanguages
                                .any { matchesHindi(it, lang) } ||
                            recognitionSupport.pendingOnDeviceLanguages
                                .any { matchesHindi(it, lang) }
                        finish(installed, supported)
                    }

                    override fun onError(error: Int) {
                        mainHandler.removeCallbacks(timeoutRunnable)
                        finish(null, available)
                    }
                }
            )
        } catch (_: Exception) {
            mainHandler.removeCallbacks(timeoutRunnable)
            finish(null, available)
        }
    }

    private fun buildRecognizerIntent(lang: String, preferOffline: Boolean, quiet: Boolean = false): Intent {
        return Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(
                RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM
            )
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, lang)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, lang)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, preferOffline)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
            putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, context.packageName)
            if (quiet) {
                // wake-word listening: wait out pauses, so it restarts (and beeps) less often
                putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 10_000L)
                putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 10_000L)
            }
        }
    }

    /** The recogniser's start and stop beeps are played on these streams; mute them while a quiet session runs. */
    private fun muteEarcons(mute: Boolean) {
        val audio = context.getSystemService(android.content.Context.AUDIO_SERVICE) as? AudioManager ?: return
        mainHandler.removeCallbacks(unmuteLater)
        if (mute) {
            for (stream in EARCON_STREAMS) {
                if (stream in mutedStreams || audio.isStreamMute(stream)) continue // already silent: leave it so
                try {
                    audio.adjustStreamVolume(stream, AudioManager.ADJUST_MUTE, 0)
                    mutedStreams.add(stream)
                } catch (_: Exception) {
                    // Do Not Disturb can refuse; then the beep stays
                }
            }
        } else {
            for (stream in mutedStreams) {
                try {
                    audio.adjustStreamVolume(stream, AudioManager.ADJUST_UNMUTE, 0)
                } catch (_: Exception) {
                    // Ignore
                }
            }
            mutedStreams.clear()
            unmuteWaiters.forEach { it.resolve() }
            unmuteWaiters.clear()
        }
    }

    private fun startListeningInternal(call: PluginCall) {
        val lang = call.getString("lang")?.trim().takeUnless { it.isNullOrEmpty() } ?: DEFAULT_LANG
        val preferOffline = call.getBoolean("preferOffline", true) ?: true
        val quiet = call.getBoolean("quiet", false) ?: false

        mainHandler.post {
            stopFallback?.let { mainHandler.removeCallbacks(it) }
            stopFallback = null
            if (recognizer != null) {
                try {
                    recognizer?.cancel()
                } catch (_: Exception) {
                    // Ignore
                }
                destroyRecognizerLocked()
                emitEndOnce("restarted")
            }

            val useOnDevice = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
                SpeechRecognizer.isOnDeviceRecognitionAvailable(context)
            val instance = try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && useOnDevice) {
                    SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
                } else {
                    SpeechRecognizer.createSpeechRecognizer(context)
                }
            } catch (ex: Exception) {
                call.reject("unsupported", ex)
                return@post
            }

            recognizer = instance
            sessionActive = true
            endEmitted.set(false)

            instance.setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {
                    // Ready to receive voice input
                }

                override fun onBeginningOfSpeech() {
                    // User started speaking
                }

                override fun onRmsChanged(rmsdB: Float) {
                    // Unused
                }

                override fun onBufferReceived(buffer: ByteArray?) {
                    // Unused
                }

                override fun onEndOfSpeech() {
                    // Wait for onResults or onError before emitting end
                }

                override fun onPartialResults(partialResults: Bundle?) {
                    val matches = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val text = matches?.firstOrNull { it.isNotBlank() }?.trim() ?: return
                    notifyListeners("partial", JSObject().put("text", text))
                }

                override fun onResults(results: Bundle?) {
                    stopFallback?.let { mainHandler.removeCallbacks(it) }
                    stopFallback = null
                    val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION).orEmpty()
                    val best = matches.firstOrNull { it.isNotBlank() }?.trim() ?: ""
                    val alternatives = JSArray()
                    matches.forEach { item ->
                        if (item.isNotBlank()) alternatives.put(item.trim())
                    }
                    // Free SpeechRecognizer immediately so AudioFocus is clean before Bulbul TTS plays.
                    destroyRecognizerLocked()
                    notifyListeners(
                        "final",
                        JSObject().apply {
                            put("text", best)
                            put("alternatives", alternatives)
                        }
                    )
                    emitEndOnce("results")
                }

                override fun onError(error: Int) {
                    stopFallback?.let { mainHandler.removeCallbacks(it) }
                    stopFallback = null
                    val (code, message) = mapRecognizerError(error)
                    destroyRecognizerLocked()
                    notifyListeners(
                        "error",
                        JSObject().apply {
                            put("code", code)
                            put("nativeCode", error)
                            put("message", message)
                        }
                    )
                    emitEndOnce(code)
                }

                override fun onEvent(eventType: Int, params: Bundle?) {
                    // Unused
                }
            })

            try {
                muteEarcons(true)
                instance.startListening(buildRecognizerIntent(lang, preferOffline, quiet))
                call.resolve(
                    JSObject().apply {
                        put("started", true)
                        put("onDevice", useOnDevice)
                    }
                )
            } catch (ex: Exception) {
                destroyRecognizerLocked()
                emitEndOnce("error")
                call.reject("unsupported", ex)
            }
        }
    }

    private fun destroyRecognizerLocked() {
        val current = recognizer
        recognizer = null
        sessionActive = false
        // the stop beep plays just after results: keep streams muted a moment longer
        mainHandler.removeCallbacks(unmuteLater)
        if (mutedStreams.isNotEmpty()) mainHandler.postDelayed(unmuteLater, UNMUTE_DELAY_MS)
        try {
            current?.destroy()
        } catch (_: Exception) {
            // Ignore cleanup errors
        }
    }

    private fun emitEndOnce(reason: String) {
        if (endEmitted.compareAndSet(false, true)) {
            notifyListeners("end", JSObject().put("reason", reason))
        }
    }

    private fun mapRecognizerError(error: Int): Pair<String, String> {
        return when (error) {
            SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "not-allowed" to "Microphone permission denied"
            SpeechRecognizer.ERROR_NO_MATCH,
            SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "no-speech" to "No speech matched"
            12, // SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED (API 31)
            13 -> "language-not-supported" to "Offline Hindi speech pack not installed"
            SpeechRecognizer.ERROR_NETWORK,
            SpeechRecognizer.ERROR_NETWORK_TIMEOUT,
            11 -> "network" to "Speech recognition network error"
            SpeechRecognizer.ERROR_AUDIO -> "audio" to "Audio recording error"
            SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> "busy" to "Speech recognizer busy"
            SpeechRecognizer.ERROR_SERVER -> "server" to "Speech recognition service error"
            SpeechRecognizer.ERROR_CLIENT -> "client" to "Speech recognizer client error"
            else -> "unknown" to "Speech recognition error ($error)"
        }
    }
}
