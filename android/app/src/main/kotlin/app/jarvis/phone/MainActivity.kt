package app.jarvis.phone

import android.Manifest
import android.annotation.SuppressLint
import android.app.AlertDialog
import android.app.KeyguardManager
import android.app.NotificationManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Color
import android.net.Uri
import android.net.http.SslError
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.PermissionRequest
import android.webkit.RenderProcessGoneDetail
import android.webkit.SslErrorHandler
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.ImageView
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.addCallback
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.net.toUri
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsAnimationCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.updateLayoutParams
import app.jarvis.phone.logic.FromPage
import app.jarvis.phone.logic.ToPage
import app.jarvis.phone.logic.goodRing

private const val TO_BACK_MS = 1000L // the page first goes on listening for the name, which needs the app in front
private const val LOAD_MS = 15000L // a PC that sleeps never says no: after this long the app says so itself
const val PAIRING_CODE = "code"
const val TAILSCALE = "com.tailscale.ipn"
const val GET_TAILSCALE = "https://tailscale.com/download"

/**
 * The app's window: the phone page that the PC serves (plugins/companion/web), in a frame that makes it
 * an app. Around the page the app does what a page can't: it keeps clear of the phone's bars and the
 * keyboard, opens the camera and the file picker, and holds the live line (LineService) for the page.
 * When the PC can't be reached at all it says so itself.
 */
class MainActivity : ComponentActivity() {

    companion object {
        private const val RING = "ring"

        /** "Answer": the page takes Jarvis's call. */
        fun answerIntent(context: Context, ring: String): Intent = Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP).putExtra(RING, ring)
    }

    private lateinit var kept: Kept
    private lateinit var page: WebView
    private lateinit var cover: View
    private lateinit var unreachable: View
    private lateinit var bridge: Bridge
    private val main = Handler(Looper.getMainLooper())
    private var origin = ""
    private var failed = false
    private var shown = false // the page has spoken since it was loaded, so it hears what the app says
    private var inFront = false
    private var fresh = false // the page was loaded by the app: there is nothing to go back to
    private var safe = "" // where the phone's bars are, as the page was told last
    private var keyboardMoves = false
    private var pickFor: ValueCallback<Array<Uri>>? = null
    private var photo: Uri? = null
    private var afterAsking: (() -> Unit)? = null

    private val asking = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        afterAsking?.also { afterAsking = null }?.invoke()
    }
    private val pickPhoto = registerForActivityResult(ActivityResultContracts.PickVisualMedia()) { picked(it) }
    private val pickFile = registerForActivityResult(ActivityResultContracts.GetContent()) { picked(it) }
    private val takePhoto = registerForActivityResult(ActivityResultContracts.TakePicture()) { taken -> picked(photo.takeIf { taken }) }

    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        enableEdgeToEdge(SystemBarStyle.auto(Color.TRANSPARENT, Color.TRANSPARENT), SystemBarStyle.auto(Color.TRANSPARENT, Color.TRANSPARENT))
        super.onCreate(savedInstanceState)
        kept = Kept(this)
        origin = kept.address
        if (origin.isEmpty()) {
            startActivity(Intent(this, SetupActivity::class.java))
            return finish()
        }
        window.isNavigationBarContrastEnforced = false
        setContentView(R.layout.main)
        page = findViewById(R.id.page)
        cover = findViewById(R.id.cover)
        unreachable = findViewById(R.id.unreachable)
        findViewById<View>(R.id.try_again).setOnClickListener { load() }
        findViewById<View>(R.id.open_tailscale).setOnClickListener { openTailscale() }
        findViewById<View>(R.id.another_pc).setOnClickListener { askAboutAnotherPc() }
        look(kept.dark ?: (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES))
        setUpPage()
        keepClear()
        onBackPressedDispatcher.addCallback(this) { if (page.canGoBack()) page.goBack() else moveTaskToBack(true) }
        LineService.toPage = ::tellPage
        AppUpdate.toPage = bridge::tell
        Notices(this).dropOffer()
        val ring = goodRing(intent.getStringExtra(RING)).takeIf { savedInstanceState == null }
        overTheLock(ring != null)
        RingService.overTheLock = { overTheLock(true) }
        RingService.pageIsOpen = { inFront && shown && !failed }
        if (ring == null) load(intent.getStringExtra(PAIRING_CODE)) else answer(ring)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        goodRing(intent.getStringExtra(RING))?.let(::answer)
    }

    /** Jarvis called and the user answered, perhaps over the lock screen: the app then shows there until the call is over. */
    private fun answer(ring: String) {
        RingService.silence()
        overTheLock(true)
        if (shown && !failed) bridge.tell(ToPage.answer(ring)) else load(ring = ring)
    }

    /** After a call over the lock screen the app isn't left open behind it: Android would show it there for a moment
     *  whenever something else over the lock closes, and the PC would take the page for open. */
    private val toBack = Runnable { if (getSystemService(KeyguardManager::class.java).isKeyguardLocked) moveTaskToBack(true) }

    private fun overTheLock(on: Boolean) {
        main.removeCallbacks(toBack)
        setShowWhenLocked(on)
        setTurnScreenOn(on)
    }

    override fun onStart() {
        super.onStart()
        LineService.showLevel = true
        inFront = true
    }

    override fun onStop() {
        LineService.showLevel = false
        inFront = false
        super.onStop()
    }

    override fun onDestroy() {
        if (::page.isInitialized) {
            LineService.toPage = null
            AppUpdate.toPage = null
            RingService.overTheLock = null
            RingService.pageIsOpen = null
            RingService.pageRings("")
            main.removeCallbacksAndMessages(null)
            if (LineService.now?.session?.byName == false) LineService.now?.end() // a call ends with its window
            (page.parent as ViewGroup).removeView(page)
            page.destroy()
        }
        super.onDestroy()
    }

    /** The page's light or dark: the phone's own bars and what shows before the page follow it. */
    private fun look(dark: Boolean) {
        val bars = WindowCompat.getInsetsController(window, window.decorView)
        bars.isAppearanceLightStatusBars = !dark
        bars.isAppearanceLightNavigationBars = !dark
        val ground = getColor(if (dark) R.color.ground_dark else R.color.ground_light)
        window.decorView.setBackgroundColor(ground)
        page.setBackgroundColor(ground)
        cover.setBackgroundColor(ground)
        findViewById<ImageView>(R.id.cover_mark).setColorFilter(getColor(if (dark) R.color.accent_dark else R.color.accent_light))
    }

    // The page

    @SuppressLint("SetJavaScriptEnabled") // the page is the PC's own, and only its address is ever loaded
    private fun setUpPage() {
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        page.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            safeBrowsingEnabled = false // it would ask Google about the PC's address
            mediaPlaybackRequiresUserGesture = false
            textZoom = (resources.configuration.fontScale * 100).toInt() // the phone's own text size
        }
        page.overScrollMode = View.OVER_SCROLL_NEVER
        page.webViewClient = Loading()
        page.webChromeClient = Asking()
        bridge = Bridge(page, origin, ::fromPage)
    }

    /** code: from the QR code, for the page's own pairing. ring: Jarvis's call, which the page then takes. */
    private fun load(code: String? = null, ring: String? = null) {
        if (ring == null) overTheLock(false) // only a call of Jarvis shows over the lock screen, never the chat
        failed = false
        shown = false
        fresh = true
        unreachable.visibility = View.GONE
        cover.visibility = View.VISIBLE
        main.removeCallbacks(tooLate)
        main.postDelayed(tooLate, LOAD_MS)
        page.loadUrl(when {
            ring != null -> "$origin/?call=1&ring=$ring"
            code.isNullOrEmpty() -> "$origin/"
            else -> "$origin/#code=$code"
        })
    }

    private val tooLate = Runnable { cantReach() }

    private fun cantReach() {
        failed = true
        main.removeCallbacks(tooLate)
        page.stopLoading()
        cover.visibility = View.GONE
        unreachable.visibility = View.VISIBLE
    }

    private fun ours(address: Uri) = address.toString().startsWith("$origin/") || address.toString() == origin

    private inner class Loading : WebViewClient() {
        /** Only the PC's page stays here; any other link opens in the phone's browser. */
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (ours(request.url)) return false
            if (request.url.scheme in setOf("https", "http", "mailto", "tel")) open(Intent(Intent.ACTION_VIEW, request.url))
            return true
        }

        override fun onPageCommitVisible(view: WebView, url: String) {
            if (failed) return
            main.removeCallbacks(tooLate)
            cover.visibility = View.GONE
        }

        override fun onPageFinished(view: WebView, url: String) {
            if (fresh) view.clearHistory()
            fresh = false
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) cantReach()
        }

        override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
            if (request.isForMainFrame) cantReach()
        }

        /** A certificate that isn't right is never accepted. */
        override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
            handler.cancel()
            cantReach()
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            finish()
            startActivity(Intent(this@MainActivity, MainActivity::class.java))
            return true
        }
    }

    private inner class Asking : WebChromeClient() {
        /** The page's own microphone (a voice note): only for the PC's page, and only the microphone. */
        override fun onPermissionRequest(request: PermissionRequest) {
            val microphone = arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE)
            if (!ours(request.origin) || !request.resources.contentEquals(microphone)) return request.deny()
            ask(Manifest.permission.RECORD_AUDIO) {
                if (has(Manifest.permission.RECORD_AUDIO)) request.grant(microphone) else request.deny()
            }
        }

        /** The page's "Camera", "Photos" and "File to the PC". */
        override fun onShowFileChooser(view: WebView, chosen: ValueCallback<Array<Uri>>, wanted: FileChooserParams): Boolean {
            pickFor?.onReceiveValue(null)
            pickFor = chosen
            val kinds = wanted.acceptTypes.filter { it.isNotEmpty() }
            when {
                wanted.isCaptureEnabled -> ask(Manifest.permission.CAMERA) {
                    if (!has(Manifest.permission.CAMERA)) return@ask picked(null)
                    takePhoto.launch(Files.newPhoto(this@MainActivity).also { photo = it })
                }
                kinds.isNotEmpty() && kinds.all { it.startsWith("image/") } ->
                    pickPhoto.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                else -> pickFile.launch("*/*")
            }
            return true
        }
    }

    private fun picked(file: Uri?) {
        pickFor?.onReceiveValue(if (file == null) null else arrayOf(file))
        pickFor = null
    }

    // The phone's bars and the keyboard

    /** The page reaches under the phone's bars and is told where they are; the keyboard makes it shorter. */
    private fun keepClear() {
        val root = findViewById<View>(R.id.root)
        ViewCompat.setOnApplyWindowInsetsListener(root) { _, insets ->
            if (!keyboardMoves) place(insets)
            WindowInsetsCompat.CONSUMED
        }
        ViewCompat.setWindowInsetsAnimationCallback(root, object : WindowInsetsAnimationCompat.Callback(DISPATCH_MODE_STOP) {
            override fun onPrepare(animation: WindowInsetsAnimationCompat) {
                keyboardMoves = animation.typeMask and WindowInsetsCompat.Type.ime() != 0
            }

            override fun onProgress(insets: WindowInsetsCompat, running: MutableList<WindowInsetsAnimationCompat>): WindowInsetsCompat {
                if (keyboardMoves) place(insets)
                return insets
            }

            override fun onEnd(animation: WindowInsetsAnimationCompat) {
                keyboardMoves = false
                ViewCompat.getRootWindowInsets(root)?.let(::place)
            }
        })
    }

    private fun place(insets: WindowInsetsCompat) {
        val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
        val keyboard = insets.getInsets(WindowInsetsCompat.Type.ime()).bottom
        page.updateLayoutParams<ViewGroup.MarginLayoutParams> { bottomMargin = keyboard }
        unreachable.setPadding(bars.left, bars.top, bars.right, bars.bottom)
        val dot = resources.displayMetrics.density
        val told = ToPage.insets((bars.top / dot).toInt(), (bars.right / dot).toInt(),
            if (keyboard > 0) 0 else (bars.bottom / dot).toInt(), (bars.left / dot).toInt())
        if (told != safe) bridge.tell(told)
        safe = told
    }

    // What the page asks for

    private fun tellPage(json: String) {
        bridge.tell(json)
        if (LineService.now?.session?.byName != false) window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }

    private fun fromPage(asked: FromPage) {
        shown = true
        when (asked) {
            is FromPage.Ring -> waitForCalls(asked)
            is FromPage.Rings -> RingService.pageRings(asked.id)
            FromPage.Done -> {
                overTheLock(false)
                main.postDelayed(toBack, TO_BACK_MS)
            }
            is FromPage.Look -> {
                kept.dark = asked.dark
                look(asked.dark)
                bridge.tell(safe)
            }
            is FromPage.Microphone -> ask(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS) {
                val allowed = has(Manifest.permission.RECORD_AUDIO)
                bridge.tell(ToPage.microphone(allowed))
                if (allowed && asked.byName) askAboutBattery(R.string.battery_title, R.string.battery_text)
            }
            FromPage.Listens -> {
                if (LineService.now?.session?.byName == false) LineService.now?.end() // a call of the page before this one
                bridge.tell(ToPage.listens(kept.listening))
            }
            is FromPage.Open -> open(asked)
            FromPage.Session -> bridge.tell(ToPage.session(LineService.now?.session))
            FromPage.AppSettings -> open(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, "package:$packageName".toUri()))
            FromPage.Quiet -> LineService.now?.quiet()
            FromPage.Close -> endLine()
            FromPage.Forget -> {
                endLine()
                stopWaiting()
            }
            FromPage.Tailscale -> openTailscale()
            FromPage.Version -> bridge.tell(ToPage.version(BuildConfig.VERSION_NAME))
            FromPage.Update -> AppUpdate.start(this, origin)
            is FromPage.Save -> Files.save(this, origin, asked.id, asked.name, asked.token) { said, bad -> bridge.tell(ToPage.toast(said, bad)) }
        }
    }

    private fun open(asked: FromPage.Open) {
        val running = LineService.now
        if (asked.byName && running?.session?.byName == true) { // it listens already: the page only opened again
            bridge.tell(ToPage.opened(asked.n))
            return running.tellPage()
        }
        if (!has(Manifest.permission.RECORD_AUDIO)) return bridge.tell(ToPage.notOpened(0, getString(R.string.allow_microphone), asked.n))
        if (!asked.byName) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) // a call keeps the screen on
        try {
            LineService.start(this, origin, asked.token, asked.byName, asked.n)
        } catch (_: IllegalStateException) { // the page asked while the app wasn't in front
            bridge.tell(ToPage.notOpened(0, getString(R.string.open_first), asked.n))
        }
    }

    /** Jarvis may call this phone, also while the app is closed (RingService), or may not any more. */
    private fun waitForCalls(asked: FromPage.Ring) {
        if (!asked.on) {
            stopWaiting()
            return bridge.tell(ToPage.rings(false))
        }
        ask(*(if (asked.ask) arrayOf(Manifest.permission.POST_NOTIFICATIONS) else emptyArray())) {
            val allowed = has(Manifest.permission.POST_NOTIFICATIONS)
            if (allowed) {
                if (kept.token != asked.token) kept.token = asked.token
                RingService.start(this)
            }
            bridge.tell(ToPage.rings(allowed))
            if (allowed && asked.ask) askAboutTheLock { askAboutBattery(R.string.ring_battery_title, R.string.ring_battery_text) }
        }
    }

    private fun stopWaiting() {
        RingService.stop(this)
        kept.token = ""
    }

    private fun endLine() {
        LineService.now?.end()
        kept.listening = false
        window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }

    // Permissions

    private fun has(permission: String) = checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    /** Asks for what is missing, then goes on either way: `then` looks at what was granted. */
    private fun ask(vararg permissions: String, then: () -> Unit) {
        val missing = permissions.filterNot(::has)
        if (missing.isEmpty()) return then()
        afterAsking = then
        asking.launch(missing.toTypedArray())
    }

    /** From Android 14 on the user can take away an app's right to open over the lock screen: a call then only makes
     *  a sound there. `then` comes after the question, or at once when there is nothing to ask. */
    private fun askAboutTheLock(then: () -> Unit) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.UPSIDE_DOWN_CAKE ||
            getSystemService(NotificationManager::class.java).canUseFullScreenIntent()) return then()
        AlertDialog.Builder(this)
            .setTitle(R.string.ring_lock_title)
            .setMessage(R.string.ring_lock_text)
            .setNegativeButton(R.string.not_now, null)
            .setPositiveButton(R.string.allow) { _, _ ->
                open(Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, "package:$packageName".toUri()))
            }
            .setOnDismissListener { then() }
            .ask()
    }

    /** Samsung and others stop apps that run long. Asked once, with the reason, before Android's own question. */
    @SuppressLint("BatteryLife") // the app isn't in a store, and listening all day is what it is for
    private fun askAboutBattery(title: Int, text: Int) {
        if (kept.askedAboutBattery || getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)) return
        kept.askedAboutBattery = true
        AlertDialog.Builder(this)
            .setTitle(title)
            .setMessage(text)
            .setNegativeButton(R.string.not_now, null)
            .setPositiveButton(R.string.allow) { _, _ ->
                open(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, "package:$packageName".toUri()))
            }
            .ask()
    }

    /** Shows Android's own question box with the page's font, and buttons written as the page writes them. */
    private fun AlertDialog.Builder.ask() {
        val box = show()
        val sans = resources.getFont(R.font.sans)
        box.findViewById<TextView>(android.R.id.message)?.typeface = sans
        for (which in listOf(AlertDialog.BUTTON_POSITIVE, AlertDialog.BUTTON_NEGATIVE)) {
            box.getButton(which).typeface = sans
            box.getButton(which).isAllCaps = false
        }
    }

    // When the PC can't be reached

    private fun openTailscale() {
        open(packageManager.getLaunchIntentForPackage(TAILSCALE) ?: Intent(Intent.ACTION_VIEW, GET_TAILSCALE.toUri()))
    }

    private fun askAboutAnotherPc() {
        AlertDialog.Builder(this)
            .setTitle(R.string.another_title)
            .setMessage(R.string.another_text)
            .setNegativeButton(R.string.cancel, null)
            .setPositiveButton(R.string.disconnect) { _, _ -> forgetThisPc() }
            .ask()
    }

    /** Everything about the PC goes: its address, and what its page kept here (the device's token too). */
    private fun forgetThisPc() {
        LineService.now?.end()
        RingService.stop(this)
        kept.forgetEverything()
        WebStorage.getInstance().deleteAllData()
        startActivity(Intent(this, SetupActivity::class.java))
        finish()
    }

    private fun open(intent: Intent) {
        try {
            startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            bridge.tell(ToPage.toast(getString(R.string.nothing_opens_it), true))
        }
    }
}
