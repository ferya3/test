package app.motioncues

import android.app.Activity
import android.app.PendingIntent
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService

/** Quick Settings tile: turns the dots off, or back on in the last mode used. */
class CueTileService : TileService() {

    override fun onStartListening() {
        super.onStartListening()
        updateTile()
    }

    override fun onClick() {
        super.onClick()
        val prefs = Prefs(this)
        if (prefs.mode != Mode.OFF) {
            prefs.mode = Mode.OFF
            CueController.apply(this)
            updateTile()
            return
        }

        prefs.mode = prefs.lastActiveMode
        if (!Settings.canDrawOverlays(this)) {
            launch(Intent(this, MainActivity::class.java))
            return
        }
        // Starting a foreground service straight from a tile can be refused on
        // newer Android; fall back to a tiny invisible activity that does it.
        if (!CueController.apply(this)) {
            launch(Intent(this, TileToggleActivity::class.java))
        }
        updateTile()
    }

    private fun launch(intent: Intent) {
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startActivityAndCollapse(
                PendingIntent.getActivity(this, 0, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT),
            )
        } else {
            @Suppress("DEPRECATION")
            startActivityAndCollapse(intent)
        }
    }

    private fun updateTile() {
        val tile = qsTile ?: return
        val mode = Prefs(this).mode
        tile.state = if (mode == Mode.OFF) Tile.STATE_INACTIVE else Tile.STATE_ACTIVE
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            tile.subtitle = getString(
                when (mode) {
                    Mode.OFF -> R.string.tile_off
                    Mode.ON -> R.string.tile_on
                    Mode.AUTO -> R.string.tile_auto
                },
            )
        }
        tile.updateTile()
    }
}

/** Invisible trampoline: applies the settings from the foreground, then closes. */
class TileToggleActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        CueController.apply(this)
        finish()
    }
}
