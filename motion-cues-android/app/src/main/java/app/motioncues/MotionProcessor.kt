package app.motioncues

import android.view.Surface
import kotlin.math.sqrt

/**
 * Turns accelerometer readings into the force a passenger *feels*, in screen
 * coordinates: x to the right, y downwards, in m/s².
 *
 * The phone can be held at any angle, so the car's forward direction is not a
 * fixed device axis. We estimate it from gravity: "forward" is the horizontal
 * part of the screen's up-direction plus the horizontal part of the direction
 * out of the back of the phone. That holds whether the phone lies flat on a
 * lap, is tilted in the hand, or stands upright in a holder.
 *
 * The felt force is the opposite of the vehicle's acceleration: speeding up
 * pushes you back (dots go down), braking throws you forward (dots go up),
 * a left turn pushes you right (dots go right).
 */
class MotionProcessor {
    private val gravity = FloatArray(3)
    private val linear = FloatArray(3)
    private val tmp = FloatArray(3)
    private val up = FloatArray(3)
    private val right = FloatArray(3)
    private val forward = FloatArray(3)
    private val lateral = FloatArray(3)
    private val g = FloatArray(3)
    private val bias = FloatArray(2)
    private var gravityReady = false

    fun reset() {
        gravity.fill(0f)
        linear.fill(0f)
        bias.fill(0f)
        gravityReady = false
    }

    fun onGravity(v: FloatArray) {
        if (!gravityReady) {
            v.copyInto(gravity, 0, 0, 3)
            gravityReady = true
        } else {
            lowPass(gravity, v, GRAVITY_ALPHA)
        }
    }

    fun onLinearAcceleration(v: FloatArray) = lowPass(linear, v, LINEAR_ALPHA)

    /** Fallback for phones without fused gravity / linear-acceleration sensors. */
    fun onAccelerometer(v: FloatArray) {
        if (!gravityReady) {
            v.copyInto(gravity, 0, 0, 3)
            gravityReady = true
            return
        }
        lowPass(gravity, v, FALLBACK_GRAVITY_ALPHA)
        for (i in 0..2) tmp[i] = v[i] - gravity[i]
        lowPass(linear, tmp, LINEAR_ALPHA)
    }

    /**
     * Writes the felt force for the given display [rotation] into [out] (x, y).
     * [dt] is the frame time in seconds, used to slowly remove sensor bias.
     */
    fun feltForce(rotation: Int, dt: Float, out: FloatArray) {
        out[0] = 0f
        out[1] = 0f
        if (!gravityReady) return
        val gn = norm(gravity)
        if (gn < 1f) return
        for (i in 0..2) g[i] = gravity[i] / gn

        screenAxes(rotation)

        // forward = horizontal(up) + horizontal(-z)
        horizontal(up, g, forward)
        tmp[0] = 0f; tmp[1] = 0f; tmp[2] = -1f
        horizontal(tmp, g, tmp)
        for (i in 0..2) forward[i] += tmp[i]
        var fn = norm(forward)
        if (fn < 0.1f) {
            horizontal(up, g, forward)
            fn = norm(forward)
            if (fn < 0.1f) return
        }
        for (i in 0..2) forward[i] /= fn

        // lateral = forward × up(world): points to the passenger's right.
        lateral[0] = forward[1] * g[2] - forward[2] * g[1]
        lateral[1] = forward[2] * g[0] - forward[0] * g[2]
        lateral[2] = forward[0] * g[1] - forward[1] * g[0]

        val aForward = dot(linear, forward)
        val aLateral = dot(linear, lateral)

        val fx = -aLateral
        val fy = aForward

        // A very slow high-pass, so a small sensor bias or a mis-estimated
        // tilt does not leave the dots permanently shifted.
        val k = (dt / BIAS_TAU_SECONDS).coerceIn(0f, 1f)
        bias[0] += (fx - bias[0]) * k
        bias[1] += (fy - bias[1]) * k
        out[0] = fx - bias[0]
        out[1] = fy - bias[1]
    }

    /** The screen's right and up directions in device coordinates. */
    private fun screenAxes(rotation: Int) {
        when (rotation) {
            Surface.ROTATION_90 -> { set(right, 0f, -1f, 0f); set(up, 1f, 0f, 0f) }
            Surface.ROTATION_180 -> { set(right, -1f, 0f, 0f); set(up, 0f, -1f, 0f) }
            Surface.ROTATION_270 -> { set(right, 0f, 1f, 0f); set(up, -1f, 0f, 0f) }
            else -> { set(right, 1f, 0f, 0f); set(up, 0f, 1f, 0f) }
        }
    }

    private companion object {
        // At SENSOR_DELAY_GAME (~50 Hz): ~1 Hz cut-off, which keeps the
        // braking / turning and drops road vibration.
        const val LINEAR_ALPHA = 0.12f
        const val GRAVITY_ALPHA = 0.1f
        const val FALLBACK_GRAVITY_ALPHA = 0.02f
        const val BIAS_TAU_SECONDS = 20f

        fun set(v: FloatArray, x: Float, y: Float, z: Float) {
            v[0] = x; v[1] = y; v[2] = z
        }

        fun dot(a: FloatArray, b: FloatArray) = a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

        fun norm(a: FloatArray) = sqrt(dot(a, a))

        /** out = v - (v·n)n, i.e. v projected onto the plane perpendicular to unit n. */
        fun horizontal(v: FloatArray, n: FloatArray, out: FloatArray) {
            val d = dot(v, n)
            for (i in 0..2) out[i] = v[i] - d * n[i]
        }

        fun lowPass(state: FloatArray, input: FloatArray, alpha: Float) {
            for (i in 0..2) state[i] += alpha * (input[i] - state[i])
        }
    }
}
