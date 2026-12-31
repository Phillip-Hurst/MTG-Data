package app.matchuplab

import android.app.ActivityManager
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.activity.ComponentActivity
import androidx.webkit.WebViewCompat
import org.json.JSONObject

/** The first screen: into Matchup Lab, how to use it, and a report to send when something isn't working. The screen is
 *  assets/home.html, and this is what it can ask the phone for. */
class MainActivity : ComponentActivity() {
    private lateinit var web: WebView

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        web = webView()
        web.webChromeClient = WebChromeClient()
        web.webViewClient = object : WebViewClient() {
            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                recreate() // Android closed the screen to get memory back. Python and its server are still up.
                return true
            }
        }
        web.addJavascriptInterface(Bridge(), "Phone") // this view only ever shows home.html
        show(FrameLayout(this).apply { addView(web) })
        web.loadUrl("file:///android_asset/home.html")
    }

    private fun answer(id: Int, json: String) = runOnUiThread {
        if (!isDestroyed) web.evaluateJavascript("answer($id, ${JSONObject.quote(json)})", null)
    }

    override fun onDestroy() {
        web.destroy()
        super.onDestroy()
    }

    private inner class Bridge {
        @JavascriptInterface
        fun ask(id: Int, what: String, arg: String) {
            when (what) {
                "phone" -> answer(id, about().toString())
                "start" -> Py.ask(this@MainActivity, "start") { answer(id, it) }
                "report" -> Py.ask(this@MainActivity, what) { answer(id, it) }
                "open" -> runOnUiThread { startActivity(Intent(this@MainActivity, LabActivity::class.java).putExtra("page", arg)) }
                "share" -> runOnUiThread {
                    val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, arg)
                    startActivity(Intent.createChooser(send, getString(R.string.send)))
                }
            }
        }
    }

    private fun about(): JSONObject {
        val memory = ActivityManager.MemoryInfo().also { getSystemService(ActivityManager::class.java).getMemoryInfo(it) }
        return JSONObject()
            .put("ok", true)
            .put("model", "${Build.MANUFACTURER} ${Build.MODEL}")
            .put("android", Build.VERSION.RELEASE)
            .put("cores", Runtime.getRuntime().availableProcessors())
            .put("memory", memory.totalMem / 1_000_000)
            .put("browser", WebViewCompat.getCurrentWebViewPackage(this)?.versionName ?: "none")
            .put("app", BuildConfig.VERSION_NAME)
    }
}
