package app.matchuplab

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.view.WindowManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.addCallback
import androidx.activity.result.contract.ActivityResultContracts

/** Matchup Lab itself: the same pages a PC opens, from the server phone.py started. */
class LabActivity : ComponentActivity() {
    private lateinit var web: WebView
    private var chosen: ValueCallback<Array<Uri>>? = null

    private val choose = registerForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        chosen?.onReceiveValue(if (uri == null) null else arrayOf(uri))
        chosen = null
    }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val home = "http://127.0.0.1:${intent.getIntExtra("port", 0)}/"
        web = webView()
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                if (request.url.toString().startsWith(home)) return false
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, request.url)) // an event's page, a list: the phone's own browser has those
                } catch (e: android.content.ActivityNotFoundException) {
                    Toast.makeText(this@LabActivity, "There's no app to open that with.", Toast.LENGTH_LONG).show()
                }
                return true
            }

            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                Toast.makeText(this@LabActivity, "Android closed the page to get memory back.", Toast.LENGTH_LONG).show()
                finish()
                return true
            }
        }
        web.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(view: WebView, done: ValueCallback<Array<Uri>>, how: FileChooserParams): Boolean {
                chosen?.onReceiveValue(null)
                chosen = done
                choose.launch("*/*")
                return true
            }
        }
        web.setDownloadListener { _, _, _, _, _ -> Toast.makeText(this, "Downloads don't work in the test app yet.", Toast.LENGTH_LONG).show() }
        show(FrameLayout(this).apply { addView(web) })
        onBackPressedDispatcher.addCallback(this) { if (web.canGoBack()) web.goBack() else finish() }
        web.loadUrl(home + "format.html")
    }

    override fun onDestroy() {
        web.destroy()
        super.onDestroy()
    }
}
