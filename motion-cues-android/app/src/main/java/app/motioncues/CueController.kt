package app.motioncues

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.provider.Settings
import android.service.quicksettings.TileService
import android.util.Log

/**
 * The one place that decides, from the saved settings, what should be running:
 * the overlay service, the vehicle detector, or nothing. Every entry point
 * (the screen, the tile, boot, activity transitions) calls [apply].
 */
object CueController {
    private const val TAG = "MotionCues"

    /**
     * Brings the running state in line with the settings. Returns false only
     * when the system refused to start the foreground service (which can
     * happen when called from the background); the caller can then retry
     * from an activity.
     */
    fun apply(context: Context): Boolean {
        val ctx = context.applicationContext
        val prefs = Prefs(ctx)
        val mode = prefs.mode

        if (mode == Mode.AUTO) VehicleDetector.ensureRegistered(ctx, prefs)
        else VehicleDetector.unregister(ctx, prefs)

        refreshTile(ctx)

        val wantService = Settings.canDrawOverlays(ctx) && when (mode) {
            Mode.OFF -> false
            Mode.ON -> true
            // While running, the service itself decides when the post-trip grace ends.
            Mode.AUTO -> prefs.inVehicle || MotionCueService.isRunning
        }

        val intent = Intent(ctx, MotionCueService::class.java)
        if (!wantService) {
            ctx.stopService(intent)
            return true
        }
        intent.action = MotionCueService.ACTION_REFRESH
        return try {
            if (MotionCueService.isRunning) ctx.startService(intent)
            else ctx.startForegroundService(intent)
            true
        } catch (e: IllegalStateException) {
            // ForegroundServiceStartNotAllowedException / background start refused.
            Log.w(TAG, "Could not start the overlay service", e)
            false
        }
    }

    fun refreshTile(context: Context) {
        try {
            TileService.requestListeningState(context, ComponentName(context, CueTileService::class.java))
        } catch (e: Exception) {
            // The tile may not be added; nothing to refresh.
        }
    }
}
