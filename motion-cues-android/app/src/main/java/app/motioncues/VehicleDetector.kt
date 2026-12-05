package app.motioncues

import android.Manifest
import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log
import com.google.android.gms.common.ConnectionResult
import com.google.android.gms.common.GoogleApiAvailability
import com.google.android.gms.location.ActivityRecognition
import com.google.android.gms.location.ActivityTransition
import com.google.android.gms.location.ActivityTransitionRequest
import com.google.android.gms.location.DetectedActivity

/**
 * Subscribes to Google Play services' Activity Recognition for IN_VEHICLE
 * enter/exit. The subscription delivers to [TransitionReceiver] even when the
 * app is not running, so nothing has to stay alive between trips.
 */
object VehicleDetector {
    private const val TAG = "MotionCues"
    const val ACTION_TRANSITION = "app.motioncues.action.TRANSITION"

    fun isSupported(context: Context): Boolean =
        GoogleApiAvailability.getInstance().isGooglePlayServicesAvailable(context) == ConnectionResult.SUCCESS

    fun hasPermission(context: Context): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.Q ||
            context.checkSelfPermission(Manifest.permission.ACTIVITY_RECOGNITION) == PackageManager.PERMISSION_GRANTED

    @SuppressLint("MissingPermission")
    fun ensureRegistered(context: Context, prefs: Prefs, force: Boolean = false) {
        if (prefs.transitionsRegistered && !force) return
        if (!isSupported(context) || !hasPermission(context)) return

        val transitions = listOf(
            ActivityTransition.ACTIVITY_TRANSITION_ENTER,
            ActivityTransition.ACTIVITY_TRANSITION_EXIT,
        ).map {
            ActivityTransition.Builder()
                .setActivityType(DetectedActivity.IN_VEHICLE)
                .setActivityTransition(it)
                .build()
        }
        try {
            ActivityRecognition.getClient(context)
                .requestActivityTransitionUpdates(ActivityTransitionRequest(transitions), pendingIntent(context))
                .addOnSuccessListener { prefs.transitionsRegistered = true }
                .addOnFailureListener {
                    prefs.transitionsRegistered = false
                    Log.w(TAG, "Activity transition registration failed", it)
                }
        } catch (e: SecurityException) {
            Log.w(TAG, "Activity recognition permission missing", e)
        }
    }

    @SuppressLint("MissingPermission")
    fun unregister(context: Context, prefs: Prefs) {
        if (!prefs.transitionsRegistered) return
        prefs.transitionsRegistered = false
        prefs.inVehicle = false
        if (!isSupported(context)) return
        try {
            ActivityRecognition.getClient(context).removeActivityTransitionUpdates(pendingIntent(context))
        } catch (e: SecurityException) {
            Log.w(TAG, "Could not remove activity transition updates", e)
        }
    }

    private fun pendingIntent(context: Context): PendingIntent {
        val intent = Intent(context, TransitionReceiver::class.java).setAction(ACTION_TRANSITION)
        // Play services fills the result into the intent, so it must be mutable.
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0)
        return PendingIntent.getBroadcast(context, 0, intent, flags)
    }
}
