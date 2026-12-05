package app.motioncues

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.util.AttributeSet
import android.view.Choreographer
import android.view.Surface
import android.view.View
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.sign

/**
 * Columns of dots along the left and right edges of the screen. The dots sit on
 * a damped spring driven by the felt force from a [MotionProcessor], so they
 * drift the way your body is being pushed and settle back when the motion ends.
 */
class MotionCueView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
) : View(context, attrs), Choreographer.FrameCallback {

    var processor: MotionProcessor? = null

    var style: CueStyle = CueStyle()
        set(value) {
            field = value
            applyStyle()
            invalidate()
        }

    private val dp = resources.displayMetrics.density
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply { this.style = Paint.Style.FILL }
    private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply { this.style = Paint.Style.STROKE }
    private val force = FloatArray(2)

    private var offX = 0f
    private var offY = 0f
    private var velX = 0f
    private var velY = 0f
    private var magnitude = 0f
    private var lastFrame = 0L
    private var animating = false

    private var radius = 0f
    private var spacing = 0f
    private var columns = 2
    private var gain = 0f
    private val margin = 16 * dp
    private val columnGap = 26 * dp
    private val maxOffX = 64 * dp
    private val maxOffY = 180 * dp

    init {
        applyStyle()
    }

    private fun applyStyle() {
        val s = style
        radius = SIZES_DP[s.size.coerceIn(0, SIZES_DP.lastIndex)] * dp
        spacing = SPACING_DP[s.density.coerceIn(0, SPACING_DP.lastIndex)] * dp
        columns = if (s.density == 0) 1 else 2
        gain = BASE_GAIN_DP * SENSITIVITY[s.sensitivity.coerceIn(0, SENSITIVITY.lastIndex)] * dp
        when (s.color) {
            DotColor.AUTO -> {
                fill.color = Color.argb(235, 0, 0, 0)
                ring.color = Color.argb(220, 255, 255, 255)
                ring.strokeWidth = 1.5f * dp
            }
            DotColor.DARK -> {
                fill.color = Color.argb(235, 0, 0, 0)
                ring.strokeWidth = 0f
            }
            DotColor.LIGHT -> {
                fill.color = Color.argb(240, 255, 255, 255)
                ring.color = Color.argb(90, 0, 0, 0)
                ring.strokeWidth = 1f * dp
            }
        }
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        startAnimating()
    }

    override fun onDetachedFromWindow() {
        stopAnimating()
        super.onDetachedFromWindow()
    }

    fun startAnimating() {
        if (animating) return
        animating = true
        lastFrame = 0L
        Choreographer.getInstance().postFrameCallback(this)
    }

    fun stopAnimating() {
        animating = false
        Choreographer.getInstance().removeFrameCallback(this)
    }

    override fun doFrame(frameTimeNanos: Long) {
        if (!animating) return
        val dt = if (lastFrame == 0L) 0f else ((frameTimeNanos - lastFrame) / 1e9f).coerceIn(0f, 0.05f)
        lastFrame = frameTimeNanos
        if (dt > 0f) step(dt)
        invalidate()
        Choreographer.getInstance().postFrameCallback(this)
    }

    private fun step(dt: Float) {
        val p = processor
        if (p == null) {
            force[0] = 0f
            force[1] = 0f
        } else {
            p.feltForce(display?.rotation ?: Surface.ROTATION_0, dt, force)
        }
        val fx = force[0]
        val fy = force[1]
        magnitude += (hypot(fx, fy) - magnitude) * min(1f, dt * 3f)

        // Semi-implicit Euler on a damped spring.
        velX += (gain * fx - SPRING * offX - DAMPING * velX) * dt
        velY += (gain * fy - SPRING * offY - DAMPING * velY) * dt
        offX += velX * dt
        offY += velY * dt

        if (abs(offX) > maxOffX) {
            offX = maxOffX * sign(offX)
            velX = 0f
        }
        if (abs(offY) > maxOffY) {
            offY = maxOffY * sign(offY)
            velY = 0f
        }
    }

    override fun onDraw(canvas: Canvas) {
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        val r = if (style.dynamic) {
            radius * (0.6f + 0.4f * min(1f, magnitude / DYNAMIC_FULL_FORCE))
        } else {
            radius
        }

        for (col in 0 until columns) {
            val inset = margin + col * columnGap
            val stagger = if (col % 2 == 1) spacing / 2f else 0f
            var y = posMod(offY + stagger, spacing) - spacing
            while (y < h + spacing) {
                dot(canvas, inset + offX, y, r)
                dot(canvas, w - inset + offX, y, r)
                y += spacing
            }
        }
    }

    private fun dot(canvas: Canvas, x: Float, y: Float, r: Float) {
        canvas.drawCircle(x, y, r, fill)
        if (ring.strokeWidth > 0f) canvas.drawCircle(x, y, r, ring)
    }

    private companion object {
        val SIZES_DP = floatArrayOf(3f, 4f, 5f, 6.5f, 8f)
        val SPACING_DP = floatArrayOf(72f, 56f, 44f)
        val SENSITIVITY = floatArrayOf(0.5f, 0.75f, 1f, 1.4f, 2f)

        // Spring at ~0.9 Hz, a little under critically damped.
        const val SPRING = 32f
        const val DAMPING = 8.5f

        // Steady offset = gain * force / SPRING: 2 m/s² (gentle braking) ≈ 48 dp.
        const val BASE_GAIN_DP = 48f * SPRING / 2f

        // Felt force (m/s²) at which "dynamic" dots reach full size.
        const val DYNAMIC_FULL_FORCE = 2.5f

        fun posMod(v: Float, m: Float): Float = ((v % m) + m) % m
    }
}
