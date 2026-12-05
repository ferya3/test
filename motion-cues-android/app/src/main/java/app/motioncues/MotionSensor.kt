package app.motioncues

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager

/** Feeds the device's motion sensors into a [MotionProcessor] while started. */
class MotionSensor(context: Context) : SensorEventListener {
    private val manager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val linear: Sensor? = manager.getDefaultSensor(Sensor.TYPE_LINEAR_ACCELERATION)
    private val gravity: Sensor? = manager.getDefaultSensor(Sensor.TYPE_GRAVITY)
    private val accelerometer: Sensor? = manager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
    private var active = false

    val processor = MotionProcessor()

    fun start() {
        if (active) return
        active = true
        processor.reset()
        if (linear != null && gravity != null) {
            manager.registerListener(this, gravity, SensorManager.SENSOR_DELAY_GAME)
            manager.registerListener(this, linear, SensorManager.SENSOR_DELAY_GAME)
        } else if (accelerometer != null) {
            manager.registerListener(this, accelerometer, SensorManager.SENSOR_DELAY_GAME)
        }
    }

    fun stop() {
        if (!active) return
        active = false
        manager.unregisterListener(this)
    }

    override fun onSensorChanged(event: SensorEvent) {
        when (event.sensor.type) {
            Sensor.TYPE_GRAVITY -> processor.onGravity(event.values)
            Sensor.TYPE_LINEAR_ACCELERATION -> processor.onLinearAcceleration(event.values)
            Sensor.TYPE_ACCELEROMETER -> processor.onAccelerometer(event.values)
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
}
