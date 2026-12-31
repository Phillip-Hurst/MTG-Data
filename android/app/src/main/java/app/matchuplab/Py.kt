package app.matchuplab

import android.content.Context
import android.os.Handler
import android.os.Looper
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors

/** Python, off the main thread. phone.py answers everything in JSON. */
object Py {
    private val pool = Executors.newCachedThreadPool()
    private val main = Handler(Looper.getMainLooper())
    private lateinit var phone: PyObject

    @Synchronized
    private fun module(context: Context): PyObject {
        if (!::phone.isInitialized) {
            if (!Python.isStarted()) Python.start(AndroidPlatform(context.applicationContext))
            phone = Python.getInstance().getModule("phone")
        }
        return phone
    }

    /** Call phone.py's [name] and give the answer back on the main thread. */
    fun ask(context: Context, name: String, vararg args: Any, then: (String) -> Unit) {
        val app = context.applicationContext
        pool.execute {
            val said = try {
                val sent = if (name == "start") arrayOf<Any>(archive(app).path, app.filesDir.path, stamp(app)) else args
                module(app).callAttr(name, *sent).toString()
            } catch (e: Throwable) {
                JSONObject().put("ok", false).put("said", "${e.javaClass.simpleName}: ${e.message}".take(300)).toString()
            }
            main.post { then(said) }
        }
    }

    private fun stamp(app: Context) = app.packageManager.getPackageInfo(app.packageName, 0).lastUpdateTime.toString()

    /** lab.zip as a file: Python opens a zip from a path, and an asset hasn't got one. */
    @Synchronized
    private fun archive(app: Context): File {
        val zip = File(app.cacheDir, "lab-${stamp(app)}.zip")
        if (!zip.exists()) {
            val part = File(app.cacheDir, "lab.part")
            app.assets.open("lab.zip").use { from -> part.outputStream().use { from.copyTo(it) } }
            part.renameTo(zip)
            app.cacheDir.listFiles { f -> f.name.startsWith("lab-") && f != zip }?.forEach { it.delete() } // an older install's
        }
        return zip
    }
}
