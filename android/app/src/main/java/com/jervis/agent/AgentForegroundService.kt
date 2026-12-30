package com.jervis.agent

import android.app.*
import android.content.*
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.*
import android.speech.tts.TextToSpeech
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.*
import java.util.Locale

/**
 * Foreground orchestration anchor. Responsibilities:
 *  - keep CPU awake (PARTIAL_WAKE_LOCK) so mic/capture don't die
 *  - hold audio focus with graceful loss handling (no more beep-beep reset)
 *  - run IPC server for the Python brain
 *  - own a single TextToSpeech instance (proper lifecycle)
 *  - honor ACTION_EMERGENCY_STOP from notification / activity / broadcast
 */
class AgentForegroundService : Service(), TextToSpeech.OnInitListener {

    companion object {
        const val CHANNEL_ID = "jervis_agent_fg"
        const val NOTIFICATION_ID = 7771
        const val ACTION_EMERGENCY_STOP = "com.jervis.agent.STOP"
        const val ACTION_STOP_FROM_NOTIF = "com.jervis.agent.NOTIF_STOP"
    }

    private var wakeLock: PowerManager.WakeLock? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var audioManager: AudioManager? = null
    private var focusRequest: AudioFocusRequest? = null
    private var ipc: IpcServer? = null

    private val scope = CoroutineScope(Dispatchers.IO + SupervisorJob())

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        acquireWakeLock()
        setupAudioFocus()
        tts = TextToSpeech(this, this)
        audioManager = getSystemService(Context.AUDIO_SERVICE) as AudioManager
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_EMERGENCY_STOP, ACTION_STOP_FROM_NOTIF -> {
                handleEmergencyStop()
                return START_NOT_STICKY
            }
        }
        startForeground(NOTIFICATION_ID, buildNotification("Running"))
        if (ipc == null) {
            ipc = IpcServer(this).also { it.start() }
        }
        return START_STICKY
    }

    private fun handleEmergencyStop() {
        ipc?.broadcastStop()
        speak("Stopped.")
        scope.launch {
            delay(500)
            stopSelf()
        }
    }

    // ---- TTS lifecycle ----
    override fun onInit(status: Int) {
        if (status == TextToSpeech.SUCCESS) {
            tts?.language = Locale.getDefault()
            ttsReady = true
        }
    }

    fun speak(text: String) {
        if (!ttsReady) return
        tts?.speak(text, TextToSpeech.QUEUE_ADD, null, "jervis-${System.currentTimeMillis()}")
    }

    // ---- WakeLock ----
    private fun acquireWakeLock() {
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "jervis:agent").apply {
            setReferenceCounted(false)
            acquire(4 * 60 * 60 * 1000L) // 4h max, refreshed by loop
        }
    }

    // ---- Audio focus: transient-friendly, does not tear down on loss ----
    private fun setupAudioFocus() {
        val am = audioManager ?: return
        val attrs = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_ASSISTANT)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
            .build()
        val req = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
            .setAudioAttributes(attrs)
            .setWillPauseWhenDucked(false)
            .setOnAudioFocusChangeListener { change ->
                // Deliberately do NOT tear down on transient loss; only log.
                when (change) {
                    AudioManager.AUDIOFOCUS_LOSS,
                    AudioManager.AUDIOFOCUS_LOSS_TRANSIENT -> {
                        // keep mic pipeline alive; Ducking is fine.
                    }
                }
            }
            .build()
        focusRequest = req
        am.requestAudioFocus(req)
    }

    private fun createNotificationChannel() {
        val ch = NotificationChannel(
            CHANNEL_ID, "Jervis Agent", NotificationManager.IMPORTANCE_LOW
        ).apply { description = "Background agent status" }
        (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager)
            .createNotificationChannel(ch)
    }

    private fun buildNotification(text: String): Notification {
        val stopIntent = Intent(this, AgentForegroundService::class.java).apply {
            action = ACTION_STOP_FROM_NOTIF
        }
        val stopPI = PendingIntent.getService(
            this, 0, stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("Jervis Agent")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.ic_media_play)
            .setOngoing(true)
            .addAction(android.R.drawable.ic_media_pause, "STOP", stopPI)
            .build()
    }

    override fun onDestroy() {
        scope.cancel()
        ipc?.stop()
        tts?.stop(); tts?.shutdown(); tts = null
        focusRequest?.let { audioManager?.abandonAudioFocusRequest(it) }
        wakeLock?.let { if (it.isHeld) it.release() }
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
