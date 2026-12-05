package app.motioncues

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.SharedPreferences
import android.content.pm.ServiceInfo
import android.graphics.PixelFormat
import android.graphics.drawable.Icon
import android.hardware.input.InputManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.util.Log
import android.view.WindowManager

/**
 * Foreground service that owns the overlay window. It runs while the dots
 * should be on (mode ON, or AUTO while in a vehicle) and keeps the sensors
 * running only while the screen is on.
 */
class MotionCueService : Service(), SharedPreferences.OnSharedPreferenceChangeListener {

    companion object {
        const val ACTION_REFRESH = "app.motioncues.action.REFRESH"
        const val ACTION_TURN_OFF = "app.motioncues.action.TURN_OFF"
        const val ACTION_HIDE_FOR_TRIP = "app.motioncues.action.HIDE_FOR_TRIP"

        /** Dots linger this long after leaving the vehicle (red lights, parking). */
        const val EXIT_GRACE_MS = 45_000L

        private const val TAG = "MotionCues"
        private const val CHANNEL_ID = "motion_cues"
        private const val NOTIFICATION_ID = 1

        @Volatile
        var isRunning = false
            private set
    }

    private lateinit var prefs: Prefs
    private lateinit var windowManager: WindowManager
    private lateinit var notifications: NotificationManager
    private lateinit var sensor: MotionSensor
    private val handler = Handler(Looper.getMainLooper())
    private val graceCheck = Runnable { evaluate() }
    private var overlay: MotionCueView? = null
    private var inForeground = false
    private var screenOn = true

    private val screenReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            screenOn = intent.action != Intent.ACTION_SCREEN_OFF
            updateOverlay()
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        isRunning = true
        prefs = Prefs(this)
        windowManager = getSystemService(WindowManager::class.java)
        notifications = getSystemService(NotificationManager::class.java)
        sensor = MotionSensor(this)
        screenOn = getSystemService(PowerManager::class.java).isInteractive

        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, getString(R.string.notif_channel), NotificationManager.IMPORTANCE_LOW).apply {
                setShowBadge(false)
            },
        )

        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_SCREEN_OFF)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(screenReceiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            registerReceiver(screenReceiver, filter)
        }
        prefs.sp.registerOnSharedPreferenceChangeListener(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!inForeground) {
            val notification = buildNotification()
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
            inForeground = true
        }

        when (intent?.action) {
            ACTION_TURN_OFF -> {
                prefs.mode = Mode.OFF
                CueController.apply(this)
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_HIDE_FOR_TRIP -> {
                prefs.lastVehicleExit = 0L
                prefs.inVehicle = false
                stopSelf()
                return START_NOT_STICKY
            }
        }
        evaluate()
        return START_STICKY
    }

    override fun onSharedPreferenceChanged(sp: SharedPreferences?, key: String?) {
        when (key) {
            in Prefs.STYLE_KEYS -> overlay?.style = prefs.style()
            Prefs.KEY_MODE, Prefs.KEY_IN_VEHICLE -> evaluate()
        }
    }

    private fun evaluate() {
        handler.removeCallbacks(graceCheck)
        val mode = prefs.mode
        if (mode == Mode.OFF || !Settings.canDrawOverlays(this)) {
            stopSelf()
            return
        }
        if (mode == Mode.AUTO && !prefs.inVehicle) {
            val remaining = (prefs.lastVehicleExit + EXIT_GRACE_MS - System.currentTimeMillis())
                .coerceAtMost(EXIT_GRACE_MS)
            if (remaining <= 0L) {
                stopSelf()
                return
            }
            handler.postDelayed(graceCheck, remaining)
        }
        updateOverlay()
        if (inForeground) notifications.notify(NOTIFICATION_ID, buildNotification())
    }

    private fun updateOverlay() {
        if (screenOn && overlay == null) attachOverlay()
        else if (!screenOn && overlay != null) detachOverlay()
    }

    private fun attachOverlay() {
        if (!Settings.canDrawOverlays(this)) return
        val view = MotionCueView(this).apply {
            processor = sensor.processor
            style = prefs.style()
            alpha = 0f
        }
        @Suppress("DEPRECATION")
        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED,
            PixelFormat.TRANSLUCENT,
        ).apply {
            title = "MotionCues"
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
                fitInsetsTypes = 0
            } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
            }
            // Since Android 12, touches only pass through an untouchable overlay
            // when it is at most this opaque; otherwise the app below gets none.
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                alpha = maxObscuringOpacity()
            }
        }
        try {
            windowManager.addView(view, params)
        } catch (e: RuntimeException) {
            Log.w(TAG, "Could not add the overlay window", e)
            return
        }
        overlay = view
        sensor.start()
        view.animate().alpha(1f).setDuration(400).start()
    }

    private fun maxObscuringOpacity(): Float {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return 1f
        val limit = getSystemService(InputManager::class.java)?.maximumObscuringOpacityForTouch ?: 0.8f
        return limit.coerceAtMost(0.8f)
    }

    private fun detachOverlay() {
        sensor.stop()
        val view = overlay ?: return
        overlay = null
        view.animate().cancel()
        try {
            windowManager.removeViewImmediate(view)
        } catch (e: RuntimeException) {
            Log.w(TAG, "Could not remove the overlay window", e)
        }
    }

    private fun buildNotification(): Notification {
        val inVehicleNow = prefs.mode == Mode.AUTO
        val open = PendingIntent.getActivity(
            this, 0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE,
        )
        val builder = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(getString(if (inVehicleNow) R.string.notif_title_vehicle else R.string.notif_title_on))
            .setContentText(getString(R.string.notif_text))
            .setContentIntent(open)
            .setOngoing(true)
            .setShowWhen(false)
            .setCategory(Notification.CATEGORY_SERVICE)
            .addAction(action(ACTION_TURN_OFF, R.string.action_turn_off, 1))
        if (inVehicleNow) builder.addAction(action(ACTION_HIDE_FOR_TRIP, R.string.action_hide_trip, 2))
        return builder.build()
    }

    private fun action(action: String, label: Int, requestCode: Int): Notification.Action {
        val pi = PendingIntent.getService(
            this, requestCode,
            Intent(this, MotionCueService::class.java).setAction(action),
            PendingIntent.FLAG_IMMUTABLE,
        )
        return Notification.Action.Builder(
            Icon.createWithResource(this, R.drawable.ic_notification), getString(label), pi,
        ).build()
    }

    override fun onDestroy() {
        isRunning = false
        handler.removeCallbacksAndMessages(null)
        detachOverlay()
        prefs.sp.unregisterOnSharedPreferenceChangeListener(this)
        try {
            unregisterReceiver(screenReceiver)
        } catch (e: IllegalArgumentException) {
            // Not registered.
        }
        stopForeground(STOP_FOREGROUND_REMOVE)
        super.onDestroy()
        CueController.refreshTile(this)
    }
}
