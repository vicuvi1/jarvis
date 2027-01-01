package app.jarvis.phone

import android.app.KeyguardManager
import android.content.Intent
import android.os.Bundle
import android.view.View
import android.view.WindowManager
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat

/**
 * Jarvis calls and the phone is locked or its screen is off: the incoming call, over the lock screen.
 * Otherwise Android shows the call as a notification on top of what the user is doing (Notices.ring).
 */
class RingActivity : ComponentActivity() {

    private val close: () -> Unit = { finish() }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setShowWhenLocked(true)
        setTurnScreenOn(true)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(R.layout.ring)
        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.ring)) { screen, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            screen.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
        val call = RingService.ringing ?: return finish()
        // Why Jarvis calls can be private: a locked phone doesn't show it
        val locked = getSystemService(KeyguardManager::class.java).run { isKeyguardLocked || isDeviceLocked }
        findViewById<TextView>(R.id.ring_words).text = if (locked) "" else call.words
        findViewById<View>(R.id.ring_answer).setOnClickListener {
            RingService.overTheLock?.invoke()
            startActivity(MainActivity.answerIntent(this, call.id))
            finish()
        }
        findViewById<View>(R.id.ring_decline).setOnClickListener {
            startService(RingService.declineIntent(this))
            finish()
        }
        RingService.onSilence = close
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        recreate()
    }

    override fun onDestroy() {
        // Android can destroy this screen after the one of the next call was made: that one keeps its own
        if (RingService.onSilence === close) RingService.onSilence = null
        super.onDestroy()
    }
}
