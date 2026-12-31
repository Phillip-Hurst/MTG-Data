package app.matchuplab

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.addCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.webkit.JavaScriptReplyProxy
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONObject

/** Matchup Lab itself: the pages a PC opens, with phone.css and phone.js on top, from the server phone.py started. */
class LabActivity : ComponentActivity() {
    private lateinit var web: WebView
    private lateinit var wait: TextView
    private var home = ""
    private var chosen: ValueCallback<Array<Uri>>? = null
    private var saving: Saving? = null

    private class Saving(val id: Int, val text: String, val page: JavaScriptReplyProxy)

    private val choose = registerForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        chosen?.onReceiveValue(if (uri == null) null else arrayOf(uri))
        chosen = null
    }

    private val saveAs = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { got ->
        val uri = got.data?.data
        saving?.let { s ->
            val wrong = if (uri == null) "Not saved." else try {
                contentResolver.openOutputStream(uri, "wt")!!.use { it.write(s.text.toByteArray()) }
                null
            } catch (e: Exception) {
                "It couldn't be saved there: ${e.message}"
            }
            reply(s.page, s.id, wrong)
        }
        saving = null
    }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        // Android 13 and on show an app's notifications only once you've said yes: a run's say how far it's got.
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 0)
        }
        web = webView()
        web.webViewClient = Pages()
        web.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(view: WebView, done: ValueCallback<Array<Uri>>, how: FileChooserParams): Boolean {
                chosen?.onReceiveValue(null)
                chosen = done
                choose.launch("*/*")
                return true
            }
        }
        wait = TextView(this).apply {
            text = getString(R.string.waiting)
            textSize = 16f
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor("#9AA2B4"))
            setBackgroundColor(Color.parseColor("#0E1014"))
        }
        show(FrameLayout(this).apply { addView(web); addView(wait) })
        onBackPressedDispatcher.addCallback(this) { back() }
        // The server's up already, unless Android closed the app behind this screen: then this starts it again.
        Py.ask(this, "start") {
            val said = JSONObject(it)
            if (isDestroyed) return@ask
            if (!said.optBoolean("ok")) { wait.text = getString(R.string.no_start, said.optString("said")); return@ask }
            home = "http://127.0.0.1:${said.getInt("port")}/"
            listen()
            web.loadUrl(home + (intent.getStringExtra("page") ?: "format.html"))
        }
    }

    /** What a page can ask for that a web page can't do here: the clipboard, and saving a file. Only the lab's own pages. */
    private fun listen() {
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) return
        WebViewCompat.addWebMessageListener(web, "Device", setOf(home.trimEnd('/'))) { _, message, _, top, page ->
            val ask = JSONObject(message.data ?: "{}")
            val id = ask.optInt("id")
            val clipboard = getSystemService(ClipboardManager::class.java)
            when (if (top) ask.optString("do") else "") {
                "paste" -> reply(page, id, null, clipboard.primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(this)?.toString() ?: "")
                "awake" -> { // phone.js: an update that hasn't read melee.gg yet needs the app on screen
                    val on = WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
                    if (ask.optBoolean("on")) window.addFlags(on) else window.clearFlags(on)
                    reply(page, id, null)
                }
                "copy" -> { clipboard.setPrimaryClip(ClipData.newPlainText("Matchup Lab", ask.optString("text"))); reply(page, id, null) }
                "save" -> {
                    saving = Saving(id, ask.optString("text"), page)
                    try {
                        saveAs.launch(Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                            .setType(ask.optString("type", "text/plain")).putExtra(Intent.EXTRA_TITLE, ask.optString("name")))
                    } catch (e: ActivityNotFoundException) {
                        saving = null
                        reply(page, id, "This phone has nowhere to save a file to.")
                    }
                }
            }
        }
    }

    private fun reply(page: JavaScriptReplyProxy, id: Int, wrong: String?, text: String = "") =
        page.postMessage(JSONObject().put("id", id).put("ok", wrong == null).put("said", wrong ?: "").put("text", text).toString())

    /** The page closes whatever it has open, or goes back a page. When there's nothing left of either, so does this screen. */
    private fun back() = web.evaluateJavascript("typeof goBack === 'function' && goBack(${web.canGoBack()})") { if (it != "true") finish() }

    private inner class Pages : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (request.url.toString().startsWith(home)) return false
            try {
                startActivity(Intent(Intent.ACTION_VIEW, request.url)) // an event's page, a list: the phone's own browser has those
            } catch (e: ActivityNotFoundException) {
                Toast.makeText(this@LabActivity, "There's no app to open that with.", Toast.LENGTH_LONG).show()
            }
            return true
        }

        override fun onPageFinished(view: WebView, url: String) { wait.visibility = View.GONE }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            Toast.makeText(this@LabActivity, "Android closed the page to get memory back.", Toast.LENGTH_LONG).show()
            finish()
            return true
        }
    }

    override fun onDestroy() {
        web.destroy()
        super.onDestroy()
    }
}
