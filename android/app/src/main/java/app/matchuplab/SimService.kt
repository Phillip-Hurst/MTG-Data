package app.matchuplab

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.app.Service
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.ServiceInfo
import android.os.Binder
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import androidx.core.app.NotificationChannelCompat
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import org.json.JSONObject
import kotlin.system.exitProcess

/**
 * A run's games, in processes of their own (android:process in the manifest), one core each. Android keeps them going
 * when you leave the app, and the server in the app's own process follows the chunks they save (matchup_lab.Away).
 *
 * This is the first of them, and the one Android is told about: the notification says it's going. It binds the
 * others (SimHelper2, SimHelper3), which makes them as important to Android as it is, and it ends after all of
 * them, because matchup_lab.share only comes back when every chunk is played or Stop was pressed.
 */
class SimService : Service() {
    private var awake: PowerManager.WakeLock? = null
    private val helpers = mutableListOf<ServiceConnection>()
    private lateinit var note: NotificationCompat.Builder

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        NotificationManagerCompat.from(this).createNotificationChannel(
            NotificationChannelCompat.Builder(CHANNEL, NotificationManagerCompat.IMPORTANCE_LOW).setName(getString(R.string.games)).build(),
        )
        val back = PendingIntent.getActivity(this, 0, packageManager.getLaunchIntentForPackage(packageName), PendingIntent.FLAG_IMMUTABLE)
        note = NotificationCompat.Builder(this, CHANNEL).setSmallIcon(android.R.drawable.ic_media_play)
            .setContentTitle(getString(R.string.playing)).setContentText(getString(R.string.playing_more))
            .setContentIntent(back).setOngoing(true).setOnlyAlertOnce(true)
        // specialUse: a run can outlast dataSync's 6 hours a day, and updates use those
        val type = if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0
        ServiceCompat.startForeground(this, ID, note.build(), type)
        val ask = intent?.getStringExtra("ask")
        if (ask == null || going) return START_NOT_STICKY
        going = true
        awake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "matchuplab:games").apply { acquire(LONGEST) }
        val workers = intent.getIntExtra("workers", 1)
        for ((i, helper) in HELPERS.withIndex()) {
            if (i + 2 > workers) break
            val link = object : ServiceConnection {
                override fun onServiceConnected(name: ComponentName, service: IBinder) {}
                override fun onServiceDisconnected(name: ComponentName) {} // Android took it: it starts it again, and it carries on
            }
            if (bindService(Intent(this, helper).putExtra("ask", ask).putExtra("n", i + 2), link, Context.BIND_AUTO_CREATE)) helpers += link
        }
        Py.ask(this, "simulate", ask, 1, this) { end(JSONObject(it).optInt("left", -1) == 0) }
        return START_NOT_STICKY
    }

    /** How far the run has got, in the notification. Python's thread calls it after each chunk this process plays. */
    @SuppressLint("MissingPermission") // without leave to show notifications Android drops this, and the games go on
    fun say(text: String) {
        NotificationManagerCompat.from(this).notify(ID, note.setContentText(text).build())
    }

    /** Android gives no time limit to this kind, but says so here if it ever does. */
    override fun onTimeout(startId: Int, type: Int) = end(false)

    /** done: every game of the run is played. The notification stays to say so; after a Stop it goes. */
    @SuppressLint("MissingPermission")
    private fun end(done: Boolean) {
        helpers.forEach { runCatching { unbindService(it) } }
        helpers.clear()
        awake?.takeIf { it.isHeld }?.release()
        ServiceCompat.stopForeground(this, if (done) ServiceCompat.STOP_FOREGROUND_DETACH else ServiceCompat.STOP_FOREGROUND_REMOVE)
        if (done) {
            val over = note.setContentTitle(getString(R.string.played)).setContentText(getString(R.string.played_more))
                .setSmallIcon(android.R.drawable.stat_sys_download_done).setOngoing(false).setAutoCancel(true)
            NotificationManagerCompat.from(this).notify(ID, over.build())
        }
        stopSelf()
        going = false
        Handler(Looper.getMainLooper()).postDelayed({ if (!going) exitProcess(0) }, 1000) // the next run starts fresh
    }

    companion object {
        private const val CHANNEL = "games"
        private const val ID = 2 // updates use 1
        private const val LONGEST = 12 * 3600 * 1000L
        private val HELPERS = listOf(SimHelper2::class.java, SimHelper3::class.java)

        /** A run going in this process, the service object or not: a run that starts as the last one ends keeps it. */
        @Volatile private var going = false

        @JvmStatic
        fun start(context: Context, ask: String, workers: Int) =
            ContextCompat.startForegroundService(context, Intent(context, SimService::class.java).putExtra("ask", ask).putExtra("workers", workers))
    }
}

/**
 * Another core's worth of a run's games. SimService binds it, and it plays for as long as that lasts. A process of its own
 * for each one, so there's a class for each one: the manifest gives a process to a class.
 */
open class SimHelper : Service() {
    override fun onBind(intent: Intent): IBinder {
        bound = true
        val ask = intent.getStringExtra("ask")
        if (ask != null) Py.ask(this, "simulate", ask, intent.getIntExtra("n", 2)) {}
        return Binder()
    }

    override fun onDestroy() {
        bound = false
        super.onDestroy()
        Handler(Looper.getMainLooper()).postDelayed({ if (!bound) exitProcess(0) }, 1000) // unbound: the run is over
    }

    companion object {
        @Volatile private var bound = false
    }
}

class SimHelper2 : SimHelper()

class SimHelper3 : SimHelper()
