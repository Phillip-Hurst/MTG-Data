package app.matchuplab

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import org.json.JSONObject
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** melee.gg's window as window.py sees it. Python's thread calls these, and they answer in JSON. */
@SuppressLint("StaticFieldLeak") // the activity clears itself, and this process ends with the update
object Glass {
    private val main = Handler(Looper.getMainLooper())
    private const val PATIENCE = 10 * 60_000L // how long an update waits for somebody to come back to the app
    lateinit var app: Context

    @Volatile var activity: MeleeActivity? = null

    /** Why it's shut for good. Somebody who closes it has said no to every format in this update. */
    @Volatile private var closed = ""

    /** Is anything waiting for the window? A locked phone holds on to every ask for it and opens them all when it's unlocked,
     *  which was 120 windows, a quarter of an hour after the update had gone on without one. So one that's late shuts itself. */
    @Volatile var wanted = false
        private set
    private val shut = Runnable { activity?.done() }

    fun open(): String {
        main.removeCallbacks(shut)
        val end = System.currentTimeMillis() + PATIENCE
        var next = 0L
        while (activity == null && closed.isEmpty()) {
            wanted = true
            val now = System.currentTimeMillis()
            if (now > end) closed = app.getString(R.string.away)
            if (now > next) { // Android only shows a window for an app that's on screen, so this asks until it is
                next = now + 5000
                main.post { app.startActivity(Intent(app, MeleeActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)) }
            }
            Thread.sleep(200)
        }
        wanted = closed.isEmpty()
        return state()
    }

    fun go(url: String): String {
        on { it.go(url) }
        return state()
    }

    /** What a line of JavaScript comes to in the page, as JSON. */
    fun js(code: String): String {
        val got = arrayOf("null")
        val done = CountDownLatch(1)
        on(done) { it.web.evaluateJavascript(code) { said -> got[0] = said ?: "null"; done.countDown() } }
        done.await(30, TimeUnit.SECONDS)
        return got[0]
    }

    fun state(): String {
        val at = activity
        val why = closed.ifEmpty { if (at == null) app.getString(R.string.away) else "" }
        return JSONObject().put("closed", why).put("loading", at?.loading ?: false).put("status", at?.status ?: 0).put("error", at?.wrong ?: "").toString()
    }

    fun say(text: String) = on { it.say(text) }

    /** core/progress.py, through window.py: done of total, and what it's doing. */
    fun progress(done: Int, total: Int, what: String) = on { it.progress(done, total, what) }

    /** The page, for somebody to answer melee.gg's check for people (true), or the progress over it again (false). */
    fun reveal(page: Boolean) = on { it.reveal(page) }

    /** The scraper opens and closes it a few times in one update, so it goes a little after it's told to. */
    fun close() { main.postDelayed(shut, 6000) }

    fun stopped() {
        closed = app.getString(R.string.stopped)
        wanted = false
    }

    fun shut() {
        activity = null
        wanted = false
    }

    private fun on(waiting: CountDownLatch? = null, does: (MeleeActivity) -> Unit) {
        main.post { activity?.let(does) ?: waiting?.countDown() }
    }
}
