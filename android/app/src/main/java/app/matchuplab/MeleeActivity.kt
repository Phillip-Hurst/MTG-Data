package app.matchuplab

import android.app.AlertDialog
import android.graphics.Bitmap
import android.graphics.Color
import android.os.Bundle
import android.view.Gravity
import android.view.WindowManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.addCallback
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature

/**
 * melee.gg, in a window you can see, while an update reads it. window.py works it through Glass. It's the phone's own browser under
 * its own name, and if melee.gg asks whether you're a person, you can answer it here.
 */
class MeleeActivity : ComponentActivity() {
    lateinit var web: WebView
    private lateinit var said: TextView
    private var over = false

    // What the page is doing, for Glass. status: what melee.gg answered for the page itself, when that was an error.
    @Volatile var loading = false
    @Volatile var status = 0
    @Volatile var wrong = ""

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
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
        web = webView()
        web.settings.setGeolocationEnabled(false) // its event search asks where you are, and lists nothing until it's told no
        web.webViewClient = Client()
        if (WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) {
            WebViewCompat.addDocumentStartJavaScript(web, assets.open("page.js").bufferedReader().use { it.readText() }, setOf("https://melee.gg"))
        } else {
            wrong = getString(R.string.old_browser)
        }
        show(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(bar)
            addView(web, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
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

    /** The update has what it came for. */
    fun done() {
        over = true
        Glass.activity = null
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
        web.destroy()
        super.onDestroy()
    }
}
