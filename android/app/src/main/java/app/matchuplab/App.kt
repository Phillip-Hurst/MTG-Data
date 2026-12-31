package app.matchuplab

import android.app.Application
import android.os.Build
import android.webkit.WebView

class App : Application() {
    override fun onCreate() {
        super.onCreate()
        // An update runs in a process of its own, and two processes can't share one set of browser files.
        if (Build.VERSION.SDK_INT >= 28 && getProcessName() != packageName) WebView.setDataDirectorySuffix("update")
    }
}
