package app.motioncues

import android.content.Context
import android.content.SharedPreferences

enum class Mode(val key: String) {
    /** Nothing is shown and nothing runs. */
    OFF("off"),

    /** Dots are always shown while the screen is on. */
    ON("on"),

    /** Dots are shown only while Activity Recognition says we are in a vehicle. */
    AUTO("auto");

    companion object {
        fun of(key: String?): Mode = entries.firstOrNull { it.key == key } ?: OFF
    }
}

enum class DotColor(val key: String) {
    /** Dark dots with a light ring: visible over both light and dark content. */
    AUTO("auto"),
    DARK("dark"),
    LIGHT("light");

    companion object {
        fun of(key: String?): DotColor = entries.firstOrNull { it.key == key } ?: AUTO
    }
}

/** How the dots look and react. Levels are small integers so they map onto SeekBars. */
data class CueStyle(
    val size: Int = 2,        // 0..4
    val density: Int = 1,     // 0..2
    val sensitivity: Int = 2, // 0..4
    val color: DotColor = DotColor.AUTO,
    val dynamic: Boolean = true,
)

class Prefs(context: Context) {
    val sp: SharedPreferences =
        context.applicationContext.getSharedPreferences(NAME, Context.MODE_PRIVATE)

    var mode: Mode
        get() = Mode.of(sp.getString(KEY_MODE, null))
        set(value) {
            val edit = sp.edit().putString(KEY_MODE, value.key)
            if (value != Mode.OFF) edit.putString(KEY_LAST_ACTIVE_MODE, value.key)
            edit.apply()
        }

    /** The mode the Quick Settings tile turns back on. */
    val lastActiveMode: Mode
        get() = Mode.of(sp.getString(KEY_LAST_ACTIVE_MODE, Mode.ON.key)).takeIf { it != Mode.OFF } ?: Mode.ON

    var inVehicle: Boolean
        get() = sp.getBoolean(KEY_IN_VEHICLE, false)
        set(value) = sp.edit().putBoolean(KEY_IN_VEHICLE, value).apply()

    /** When the last IN_VEHICLE exit arrived; the dots linger a little after it (traffic lights). */
    var lastVehicleExit: Long
        get() = sp.getLong(KEY_LAST_EXIT, 0L)
        set(value) = sp.edit().putLong(KEY_LAST_EXIT, value).apply()

    var transitionsRegistered: Boolean
        get() = sp.getBoolean(KEY_TRANSITIONS, false)
        set(value) = sp.edit().putBoolean(KEY_TRANSITIONS, value).apply()

    var askedNotifications: Boolean
        get() = sp.getBoolean(KEY_ASKED_NOTIFICATIONS, false)
        set(value) = sp.edit().putBoolean(KEY_ASKED_NOTIFICATIONS, value).apply()

    var dotSize: Int
        get() = sp.getInt(KEY_SIZE, CueStyle().size)
        set(value) = sp.edit().putInt(KEY_SIZE, value.coerceIn(0, 4)).apply()

    var density: Int
        get() = sp.getInt(KEY_DENSITY, CueStyle().density)
        set(value) = sp.edit().putInt(KEY_DENSITY, value.coerceIn(0, 2)).apply()

    var sensitivity: Int
        get() = sp.getInt(KEY_SENSITIVITY, CueStyle().sensitivity)
        set(value) = sp.edit().putInt(KEY_SENSITIVITY, value.coerceIn(0, 4)).apply()

    var dotColor: DotColor
        get() = DotColor.of(sp.getString(KEY_COLOR, null))
        set(value) = sp.edit().putString(KEY_COLOR, value.key).apply()

    var dynamic: Boolean
        get() = sp.getBoolean(KEY_DYNAMIC, CueStyle().dynamic)
        set(value) = sp.edit().putBoolean(KEY_DYNAMIC, value).apply()

    fun style() = CueStyle(dotSize, density, sensitivity, dotColor, dynamic)

    companion object {
        private const val NAME = "motion_cues"
        const val KEY_MODE = "mode"
        const val KEY_LAST_ACTIVE_MODE = "last_active_mode"
        const val KEY_IN_VEHICLE = "in_vehicle"
        const val KEY_LAST_EXIT = "last_vehicle_exit"
        const val KEY_TRANSITIONS = "transitions_registered"
        const val KEY_ASKED_NOTIFICATIONS = "asked_notifications"
        const val KEY_SIZE = "dot_size"
        const val KEY_DENSITY = "dot_density"
        const val KEY_SENSITIVITY = "sensitivity"
        const val KEY_COLOR = "dot_color"
        const val KEY_DYNAMIC = "dynamic"

        val STYLE_KEYS = setOf(KEY_SIZE, KEY_DENSITY, KEY_SENSITIVITY, KEY_COLOR, KEY_DYNAMIC)
    }
}
