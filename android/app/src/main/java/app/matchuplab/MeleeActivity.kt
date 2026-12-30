package app.matchuplab

import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Base64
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
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONObject
import org.json.JSONTokener

/**
 * Read one event and the event search from melee.gg, in a window you can see. It's the phone's own browser under its own name:
 * if melee.gg turns that away, that's the answer this check is for. If it asks whether you're a person, you can answer it.
 */
class MeleeActivity : ComponentActivity() {
    private lateinit var web: WebView
    private lateinit var said: TextView
    private val clock = Handler(Looper.getMainLooper())
    private val got = JSONObject()
    private var status = 0 // what melee.gg answered for the page itself, when that was an error
    private var part = "event"
    private var asked = false
    private var ends = 0L

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val dp = resources.displayMetrics.density
        said = TextView(this).apply {
            setTextColor(Color.parseColor("#E7E9EF"))
            textSize = 15f
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        val stop = Button(this).apply {
            text = getString(android.R.string.cancel)
            setOnClickListener { finish() }
        }
        val bar = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding((16 * dp).toInt(), (6 * dp).toInt(), (8 * dp).toInt(), (6 * dp).toInt())
            addView(said)
            addView(stop)
        }
        web = webView()
        web.webViewClient = Client()
        val script = assets.open("melee.js").bufferedReader().use { it.readText() }
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) {
            return finishWith("This phone's Android System WebView is too old for this check. Update it in the Play Store.")
        }
        WebViewCompat.addDocumentStartJavaScript(web, script, setOf("https://melee.gg"))
        show(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(bar)
            addView(web, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        })
        load("event", "https://melee.gg/Tournament/View/${intent.getStringExtra("event")}")
        clock.post(look)
    }

    private fun load(name: String, url: String) {
        part = name
        asked = false
        status = 0
        ends = System.currentTimeMillis() + 90_000
        say("Opening melee.gg")
        web.loadUrl(url)
    }

    private fun say(text: String) {
        said.text = text
    }

    private inner class Client : WebViewClient() {
        override fun onPageFinished(view: WebView, url: String) {
            if (status == 0 && !asked) {
                asked = true
                view.evaluateJavascript("window.__lab && document.title && void window.__lab.$part()", null)
            }
        }

        override fun onPageStarted(view: WebView, url: String, icon: android.graphics.Bitmap?) {
            asked = false // a check for people sends the page round again
            status = 0
        }

        override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, answer: WebResourceResponse) {
            if (request.isForMainFrame) status = answer.statusCode
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) finishWith("It didn't load: ${error.description}")
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            finishWith("Android closed the page to get memory back.")
            return true
        }
    }

    /** Twice a second: how far the page's script has got. */
    private val look = object : Runnable {
        override fun run() {
            if (isFinishing) return
            web.evaluateJavascript("JSON.stringify((window.__lab || {}).out || {})") { raw ->
                val out = try {
                    JSONObject(JSONTokener(raw).nextValue() as? String ?: "{}")
                } catch (e: org.json.JSONException) {
                    JSONObject()
                }
                when {
                    isFinishing -> Unit
                    out.optBoolean("done") && out.optString("part") == part -> next(out) // and not the page before's
                    System.currentTimeMillis() > ends ->
                        finishWith(if (status > 0) "melee.gg turned it away (it answered $status)." else "melee.gg didn't finish loading in 90 seconds.")
                    status > 0 -> say("melee.gg answered $status. If it's asking whether you're a person, you can answer it here.")
                    else -> say(out.optString("step", "Opening melee.gg"))
                }
            }
            clock.postDelayed(this, 500)
        }
    }

    private fun next(out: JSONObject) {
        got.put(part, out)
        if (part == "event") {
            // The page's own address for past Standard events, as melee_search.py makes it.
            val q = """{"context":2,"game":"MagicTheGathering","search":null,"filters":["Past"],"formats":["Standard"]}"""
            val coded = Base64.encodeToString(q.toByteArray(), Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)
            load("search", "https://melee.gg/Search?q=$coded")
        } else {
            finishWith(null)
        }
    }

    private fun finishWith(wrong: String?) {
        if (isFinishing) return
        got.put("ok", wrong == null || got.has("event"))
        if (wrong != null) got.put("said", wrong)
        setResult(RESULT_OK, Intent().putExtra("result", got.toString()))
        finish()
    }

    override fun onDestroy() {
        clock.removeCallbacksAndMessages(null)
        if (::web.isInitialized) web.destroy()
        super.onDestroy()
    }
}
