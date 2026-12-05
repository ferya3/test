package app.motioncues

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.view.View
import android.widget.Button
import android.widget.RadioGroup
import android.widget.SeekBar
import android.widget.Switch
import android.widget.TextView

class MainActivity : Activity() {

    private lateinit var prefs: Prefs
    private lateinit var sensor: MotionSensor
    private lateinit var preview: MotionCueView
    private lateinit var status: TextView
    private lateinit var modeGroup: RadioGroup
    private lateinit var colorGroup: RadioGroup
    private lateinit var sizeBar: SeekBar
    private lateinit var densityBar: SeekBar
    private lateinit var sensitivityBar: SeekBar
    private lateinit var dynamicSwitch: Switch

    /** True while the UI is being filled from the settings, so listeners stay quiet. */
    private var binding = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        prefs = Prefs(this)
        sensor = MotionSensor(this)

        preview = findViewById(R.id.preview)
        preview.processor = sensor.processor
        status = findViewById(R.id.status)
        modeGroup = findViewById(R.id.mode_group)
        colorGroup = findViewById(R.id.color_group)
        sizeBar = findViewById(R.id.size_bar)
        densityBar = findViewById(R.id.density_bar)
        sensitivityBar = findViewById(R.id.sensitivity_bar)
        dynamicSwitch = findViewById(R.id.dynamic_switch)

        modeGroup.setOnCheckedChangeListener { _, id ->
            if (binding) return@setOnCheckedChangeListener
            onModeChosen(
                when (id) {
                    R.id.mode_on -> Mode.ON
                    R.id.mode_auto -> Mode.AUTO
                    else -> Mode.OFF
                },
            )
        }

        colorGroup.setOnCheckedChangeListener { _, id ->
            if (binding) return@setOnCheckedChangeListener
            prefs.dotColor = when (id) {
                R.id.color_dark -> DotColor.DARK
                R.id.color_light -> DotColor.LIGHT
                else -> DotColor.AUTO
            }
            preview.style = prefs.style()
        }

        sizeBar.onChange { prefs.dotSize = it }
        densityBar.onChange { prefs.density = it }
        sensitivityBar.onChange { prefs.sensitivity = it }
        dynamicSwitch.setOnCheckedChangeListener { _, checked ->
            if (binding) return@setOnCheckedChangeListener
            prefs.dynamic = checked
            preview.style = prefs.style()
        }

        findViewById<Button>(R.id.overlay_button).setOnClickListener { openOverlaySettings() }
        findViewById<Button>(R.id.activity_button).setOnClickListener { requestActivityPermission() }
        findViewById<Button>(R.id.notif_button).setOnClickListener { requestNotificationPermission() }
        findViewById<Button>(R.id.battery_button).setOnClickListener {
            startSafely(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
        }
    }

    override fun onResume() {
        super.onResume()
        sensor.start()
        // Back from a settings screen: permissions may have changed.
        if (prefs.mode == Mode.AUTO) VehicleDetector.ensureRegistered(this, prefs, force = true)
        CueController.apply(this)
        refresh()
    }

    override fun onPause() {
        sensor.stop()
        super.onPause()
    }

    private fun onModeChosen(mode: Mode) {
        prefs.mode = mode
        if (mode != Mode.OFF) {
            when {
                !Settings.canDrawOverlays(this) -> openOverlaySettings()
                mode == Mode.AUTO && !VehicleDetector.hasPermission(this) -> requestActivityPermission()
                !prefs.askedNotifications -> requestNotificationPermission()
            }
        }
        CueController.apply(this)
        refresh()
    }

    private fun refresh() {
        binding = true
        modeGroup.check(
            when (prefs.mode) {
                Mode.OFF -> R.id.mode_off
                Mode.ON -> R.id.mode_on
                Mode.AUTO -> R.id.mode_auto
            },
        )
        colorGroup.check(
            when (prefs.dotColor) {
                DotColor.AUTO -> R.id.color_auto
                DotColor.DARK -> R.id.color_dark
                DotColor.LIGHT -> R.id.color_light
            },
        )
        sizeBar.progress = prefs.dotSize
        densityBar.progress = prefs.density
        sensitivityBar.progress = prefs.sensitivity
        dynamicSwitch.isChecked = prefs.dynamic
        binding = false

        preview.style = prefs.style()

        val overlayOk = Settings.canDrawOverlays(this)
        val activityOk = VehicleDetector.hasPermission(this)
        val notifOk = Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
        val batteryOk = getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)

        setRow(R.id.overlay_check, R.id.overlay_button, overlayOk)
        setRow(R.id.activity_check, R.id.activity_button, activityOk)
        setRow(R.id.notif_check, R.id.notif_button, notifOk)
        setRow(R.id.battery_check, R.id.battery_button, batteryOk)

        val playOk = VehicleDetector.isSupported(this)
        findViewById<View>(R.id.mode_auto).isEnabled = playOk || prefs.mode == Mode.AUTO

        status.setText(
            when {
                prefs.mode == Mode.OFF -> R.string.status_off
                !overlayOk -> R.string.status_need_overlay
                prefs.mode == Mode.ON -> R.string.status_on
                !playOk -> R.string.status_auto_no_play
                !activityOk -> R.string.status_auto_need_perm
                prefs.inVehicle -> R.string.status_auto_active
                else -> R.string.status_auto_waiting
            },
        )
    }

    private fun setRow(checkId: Int, buttonId: Int, granted: Boolean) {
        findViewById<View>(checkId).visibility = if (granted) View.VISIBLE else View.GONE
        findViewById<View>(buttonId).visibility = if (granted) View.GONE else View.VISIBLE
    }

    private fun openOverlaySettings() {
        startSafely(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
    }

    private fun requestActivityPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            requestPermissions(arrayOf(Manifest.permission.ACTIVITY_RECOGNITION), REQUEST_ACTIVITY)
        }
    }

    private fun requestNotificationPermission() {
        prefs.askedNotifications = true
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST_NOTIFICATIONS)
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQUEST_ACTIVITY && prefs.mode == Mode.AUTO) {
            VehicleDetector.ensureRegistered(this, prefs, force = true)
        }
        CueController.apply(this)
        refresh()
    }

    private fun startSafely(intent: Intent) {
        try {
            startActivity(intent)
        } catch (e: Exception) {
            startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
        }
    }

    private fun SeekBar.onChange(save: (Int) -> Unit) {
        setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(bar: SeekBar, value: Int, fromUser: Boolean) {
                if (binding || !fromUser) return
                save(value)
                preview.style = prefs.style()
            }

            override fun onStartTrackingTouch(bar: SeekBar) = Unit
            override fun onStopTrackingTouch(bar: SeekBar) = Unit
        })
    }

    private companion object {
        const val REQUEST_ACTIVITY = 1
        const val REQUEST_NOTIFICATIONS = 2
    }
}
