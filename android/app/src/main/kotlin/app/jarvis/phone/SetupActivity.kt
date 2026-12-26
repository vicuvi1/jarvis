package app.jarvis.phone

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.os.Bundle
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.net.toUri
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import app.jarvis.phone.logic.readPcAddress

/**
 * The first start: which PC is Jarvis on? Scan the code of the PC's panel "Your phone", or type the
 * address under it. After that the page's own pairing takes over (the code from the PC, and a PIN).
 */
class SetupActivity : ComponentActivity() {
    private lateinit var typed: EditText
    private lateinit var wrong: TextView

    private val scan = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val found = result.data?.getStringExtra(SCANNED)
        if (result.resultCode == Activity.RESULT_OK && found != null) connect(found)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContentView(R.layout.setup)
        typed = findViewById(R.id.address)
        wrong = findViewById(R.id.wrong)
        val content = findViewById<View>(R.id.content)
        ViewCompat.setOnApplyWindowInsetsListener(content) { _, insets ->
            val clear = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime())
            content.setPadding(clear.left, clear.top, clear.right, clear.bottom)
            WindowInsetsCompat.CONSUMED
        }
        findViewById<View>(R.id.scan).setOnClickListener { scan.launch(Intent(this, ScanActivity::class.java)) }
        findViewById<View>(R.id.connect).setOnClickListener { connect(typed.text.toString()) }
        findViewById<View>(R.id.open_tailscale).setOnClickListener { openTailscale() }
        typed.setOnEditorActionListener { _, action, _ ->
            if (action == EditorInfo.IME_ACTION_GO) connect(typed.text.toString())
            action == EditorInfo.IME_ACTION_GO
        }
    }

    private fun connect(text: String) {
        val address = readPcAddress(text, TEST_HOSTS)
        if (address == null) {
            wrong.setText(R.string.wrong_address)
            return
        }
        Kept(this).address = address.origin
        startActivity(Intent(this, MainActivity::class.java).putExtra(PAIRING_CODE, address.code))
        finish()
    }

    private fun openTailscale() {
        try {
            startActivity(packageManager.getLaunchIntentForPackage(TAILSCALE) ?: Intent(Intent.ACTION_VIEW, GET_TAILSCALE.toUri()))
        } catch (_: ActivityNotFoundException) {
            wrong.setText(R.string.nothing_opens_it)
        }
    }
}
