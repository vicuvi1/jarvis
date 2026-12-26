package app.jarvis.phone

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.view.View
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import app.jarvis.phone.logic.readPcAddress
import com.google.zxing.BinaryBitmap
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.ReaderException
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeReader
import java.util.concurrent.Executors

const val SCANNED = "scanned"

/**
 * The camera, looking for the QR code of the PC's panel "Your phone". The pictures stay on the phone:
 * each one is only searched for a code here (ZXing), and only Jarvis's own code ends the search.
 */
class ScanActivity : ComponentActivity() {
    private val looking = Executors.newSingleThreadExecutor()
    private val reader = QRCodeReader()
    private lateinit var words: TextView
    private var found = false

    private val asking = registerForActivityResult(ActivityResultContracts.RequestPermission()) { allowed ->
        if (allowed) look() else words.setText(R.string.allow_camera)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContentView(R.layout.scan)
        WindowCompat.getInsetsController(window, window.decorView).isAppearanceLightStatusBars = false
        words = findViewById(R.id.scan_words)
        val content = findViewById<View>(R.id.content)
        ViewCompat.setOnApplyWindowInsetsListener(content) { _, insets ->
            val clear = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            content.setPadding(clear.left, clear.top, clear.right, clear.bottom)
            WindowInsetsCompat.CONSUMED
        }
        findViewById<View>(R.id.scan_close).setOnClickListener { finish() }
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) look()
        else asking.launch(Manifest.permission.CAMERA)
    }

    override fun onDestroy() {
        looking.shutdown()
        super.onDestroy()
    }

    private fun look() {
        val cameras = ProcessCameraProvider.getInstance(this)
        cameras.addListener({
            val preview = Preview.Builder().build().also { it.surfaceProvider = findViewById<PreviewView>(R.id.camera).surfaceProvider }
            val pictures = ImageAnalysis.Builder().setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build()
            pictures.setAnalyzer(looking, ::search)
            cameras.get().unbindAll()
            cameras.get().bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, preview, pictures)
        }, mainExecutor)
    }

    /** One picture from the camera. Runs on its own thread. */
    private fun search(picture: ImageProxy) {
        val text = picture.use(::codeIn)
        if (text == null || found) return
        val ours = readPcAddress(text, TEST_HOSTS) != null
        runOnUiThread {
            if (found) return@runOnUiThread
            if (!ours) return@runOnUiThread words.setText(R.string.not_our_code)
            found = true
            setResult(RESULT_OK, Intent().putExtra(SCANNED, text))
            finish()
        }
    }

    /** The text of a QR code in the picture, or null. Only the picture's brightness is needed. */
    private fun codeIn(picture: ImageProxy): String? {
        val grey = picture.planes[0]
        val row = ByteArray(grey.rowStride)
        val bright = ByteArray(picture.width * picture.height)
        for (line in 0 until picture.height) {
            grey.buffer.position(line * grey.rowStride)
            grey.buffer.get(row, 0, minOf(grey.rowStride, grey.buffer.remaining()))
            row.copyInto(bright, line * picture.width, 0, picture.width)
        }
        val source = PlanarYUVLuminanceSource(bright, picture.width, picture.height, 0, 0, picture.width, picture.height, false)
        return try {
            reader.decode(BinaryBitmap(HybridBinarizer(source))).text
        } catch (_: ReaderException) {
            null
        } finally {
            reader.reset()
        }
    }
}
