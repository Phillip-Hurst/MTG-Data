package app.matchuplab

import android.app.ActivityManager
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.webkit.WebViewCompat
import org.json.JSONObject

/** The four checks. The screen is assets/checks.html, and this is what it can ask the phone for. */
class MainActivity : ComponentActivity() {
    private lateinit var web: WebView
    private var port = 0
    private var meleeAsk = 0

    private val melee = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { got ->
        val said = got.data?.getStringExtra("result")
            ?: JSONObject().put("ok", false).put("said", "Closed before it finished.").toString()
        answer(meleeAsk, said)
    }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) // the games stop when Android puts the app to sleep
        web = webView()
        web.webChromeClient = WebChromeClient()
        web.webViewClient = object : WebViewClient() {
            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                recreate() // Android closed the screen to get memory back. Python and its server are still up.
                return true
            }
        }
        web.addJavascriptInterface(Bridge(), "Phone") // this view only ever shows checks.html
        show(FrameLayout(this).apply { addView(web) })
        web.loadUrl("file:///android_asset/checks.html")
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
                "start" -> Py.ask(this@MainActivity, "start") {
                    port = JSONObject(it).optInt("port")
                    answer(id, it)
                }
                "site", "on_file", "played" -> Py.ask(this@MainActivity, what, *(if (what == "played") arrayOf() else arrayOf<Any>(arg))) { answer(id, it) }
                "play" -> Py.ask(this@MainActivity, "play", arg.toInt()) { answer(id, it) }
                "open" -> runOnUiThread { startActivity(Intent(this@MainActivity, LabActivity::class.java).putExtra("port", port)) }
                "melee" -> runOnUiThread {
                    meleeAsk = id
                    melee.launch(Intent(this@MainActivity, MeleeActivity::class.java).putExtra("event", arg))
                }
                "share" -> runOnUiThread {
                    val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, arg)
                    startActivity(Intent.createChooser(send, "Send the results"))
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
