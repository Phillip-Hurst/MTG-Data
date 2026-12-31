package app.matchuplab

import android.app.AlertDialog
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.Color
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.addCallback
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature

/**
 * melee.gg, while an update reads it. window.py works it through Glass. It's the phone's own browser under its own name. What's
 * on screen is how far the reading has got: the page is behind that, and comes out only if melee.gg asks whether you're a
 * person, so you can answer it.
 */
class MeleeActivity : ComponentActivity() {
    lateinit var web: WebView
    private lateinit var said: TextView
    private lateinit var cover: LinearLayout
    private lateinit var doing: TextView
    private lateinit var meter: ProgressBar
    private lateinit var count: TextView
    private var over = false

    // What the page is doing, for Glass. status: what melee.gg answered for the page itself, when that was an error.
    @Volatile var loading = false
    @Volatile var status = 0
    @Volatile var wrong = ""

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        if (!Glass.wanted) { // opened too late, or by Android, for an update that's over
            over = true
            finish()
            return
        }
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val dp = resources.displayMetrics.density
        said = TextView(this).apply {
            setTextColor(Color.parseColor("#E7E9EF"))
            textSize = 15f
            text = getString(R.string.reading)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        val stop = Button(this).apply {
            text = getString(R.string.stop)
            setOnClickListener { sure() }
        }
        val bar = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding((16 * dp).toInt(), (6 * dp).toInt(), (8 * dp).toInt(), (6 * dp).toInt())
            addView(said)
            addView(stop)
        }
        cover = progressCover(dp)
        web = webView(AwakeWebView(this))
        web.settings.setGeolocationEnabled(false) // its event search asks where you are, and lists nothing until it's told no
        web.webViewClient = Client()
        if (WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) {
            WebViewCompat.addDocumentStartJavaScript(web, assets.open("page.js").bufferedReader().use { it.readText() }, setOf("https://melee.gg"))
        } else {
            wrong = getString(R.string.old_browser)
        }
        val page = FrameLayout(this).apply {
            addView(web)
            addView(cover)
        }
        show(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(bar)
            addView(page, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        })
        onBackPressedDispatcher.addCallback(this) { sure() }
        Glass.activity = this
    }

    fun go(url: String) {
        if (wrong == getString(R.string.old_browser)) return
        status = 0
        wrong = ""
        loading = true
        web.loadUrl(url)
    }

    fun say(text: String) { said.text = text.ifEmpty { getString(R.string.reading) } }

    /** How far it's got: done of total, and what it's doing. A total of 0 is a bar that only says it's going. */
    fun progress(done: Int, total: Int, what: String) {
        doing.text = what.ifEmpty { getString(R.string.reading) }
        meter.isIndeterminate = total <= 0
        if (total <= 0) {
            count.text = ""
            return
        }
        val part = done.coerceIn(0, total)
        meter.progress = (1000L * part / total).toInt()
        count.text = getString(R.string.read_count, (100L * part / total).toInt(), part, total)
    }

    /** The page itself, for somebody to answer melee.gg's check for people, or the progress over it again. */
    fun reveal(page: Boolean) { cover.visibility = if (page) View.GONE else View.VISIBLE }

    private fun progressCover(dp: Float): LinearLayout {
        val muted = Color.parseColor("#9AA2B4")
        fun gap(top: Int) = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            .apply { topMargin = (top * dp).toInt() }
        doing = TextView(this).apply {
            text = getString(R.string.reading)
            textSize = 20f
            setTextColor(Color.parseColor("#E7E9EF"))
            gravity = Gravity.CENTER
        }
        meter = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 1000
            isIndeterminate = true
            val gold = ColorStateList.valueOf(Color.parseColor("#E3B553"))
            progressTintList = gold
            indeterminateTintList = gold
            progressBackgroundTintList = ColorStateList.valueOf(Color.parseColor("#2A2F3A"))
            contentDescription = getString(R.string.reading)
        }
        count = TextView(this).apply {
            textSize = 15f
            setTextColor(muted)
            gravity = Gravity.CENTER
        }
        val note = TextView(this).apply {
            text = getString(R.string.closes)
            textSize = 13f
            setTextColor(muted)
            gravity = Gravity.CENTER
        }
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#0E1014"))
            setPadding((32 * dp).toInt(), 0, (32 * dp).toInt(), (48 * dp).toInt())
            isClickable = true // the page under it isn't to be touched by accident
            addView(doing, gap(0))
            addView(meter, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, (12 * dp).toInt()).apply { topMargin = (20 * dp).toInt() })
            addView(count, gap(12))
            addView(note, gap(32))
        }
    }

    /** The update has what it came for. */
    fun done() {
        over = true
        Glass.shut()
        finish()
    }

    private fun sure() {
        AlertDialog.Builder(this).setMessage(R.string.stop_sure)
            .setPositiveButton(R.string.stop) { _, _ -> Glass.stopped(); finish() }
            .setNegativeButton(R.string.keep_reading, null).show()
    }

    private inner class Client : WebViewClient() {
        override fun onPageStarted(view: WebView, url: String, icon: Bitmap?) {
            status = 0 // a check for people sends the page round again
            loading = true
        }

        override fun onPageFinished(view: WebView, url: String) { loading = false }

        override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, answer: WebResourceResponse) {
            if (request.isForMainFrame) status = answer.statusCode
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) wrong = "melee.gg didn't load: ${error.description}"
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            over = true // Android wanted the memory. The next thing that needs the window opens another
            finish()
            return true
        }
    }

    override fun onDestroy() {
        if (Glass.activity === this) Glass.activity = null
        if (!over) Glass.stopped()
        if (::web.isInitialized) web.destroy()
        super.onDestroy()
    }
}
