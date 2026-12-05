package app.motioncues

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.google.android.gms.location.ActivityTransition
import com.google.android.gms.location.ActivityTransitionResult
import com.google.android.gms.location.DetectedActivity

/** Receives IN_VEHICLE enter/exit from Activity Recognition. */
class TransitionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (!ActivityTransitionResult.hasResult(intent)) return
        val result = ActivityTransitionResult.extractResult(intent) ?: return
        val last = result.transitionEvents.lastOrNull { it.activityType == DetectedActivity.IN_VEHICLE } ?: return

        val prefs = Prefs(context)
        if (prefs.mode != Mode.AUTO) return
        val entering = last.transitionType == ActivityTransition.ACTIVITY_TRANSITION_ENTER
        if (!entering) prefs.lastVehicleExit = System.currentTimeMillis()
        prefs.inVehicle = entering
        // Starting a foreground service from an activity-transition event is
        // one of Android's background-start exemptions.
        CueController.apply(context)
    }
}

/** Activity-transition subscriptions are dropped on reboot and on app update. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED, Intent.ACTION_MY_PACKAGE_REPLACED -> {
                val prefs = Prefs(context)
                prefs.transitionsRegistered = false
                prefs.inVehicle = false
                CueController.apply(context)
            }
        }
    }
}
