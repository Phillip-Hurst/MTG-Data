package app.matchuplab

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.graphics.Color
import android.view.View
import android.webkit.WebView
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat

/** Keep clear of the status bar, the navigation bar, a camera hole and the keyboard. */
fun Activity.show(view: View) {
    setContentView(view)
    ViewCompat.setOnApplyWindowInsetsListener(view) { v, insets ->
        val i = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime())
        v.setPadding(i.left, i.top, i.right, i.bottom)
        WindowInsetsCompat.CONSUMED
    }
}

/** A web view that goes on working when you leave the app. One that's told it isn't on screen puts its page to sleep: with the app
 *  left behind, melee.gg's event search stopped at 24 of 184, and its decklists stopped altogether. */
class AwakeWebView(context: Context) : WebView(context) {
    override fun onWindowVisibilityChanged(visibility: Int) = super.onWindowVisibilityChanged(View.VISIBLE)
}

/** A web view with scripts on and the way into the phone's own files shut. */
@SuppressLint("SetJavaScriptEnabled")
fun Activity.webView(view: WebView = WebView(this)): WebView = view.apply {
    setBackgroundColor(Color.parseColor("#0E1014"))
    settings.javaScriptEnabled = true
    settings.domStorageEnabled = true
    settings.allowContentAccess = false
    settings.allowFileAccess = false
}
