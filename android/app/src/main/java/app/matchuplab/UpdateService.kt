package app.matchuplab

import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationChannelCompat
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlin.system.exitProcess

/**
 * An update: refresh.py, in a process of its own (android:process in the manifest). Android keeps it going when you leave the app,
 * and gets all its memory back when it's done. phone.py starts it, and the pages follow it through refresh's own account of itself.
 */
class UpdateService : Service() {
    private var going = false
    private var awake: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        NotificationManagerCompat.from(this).createNotificationChannel(
            NotificationChannelCompat.Builder(CHANNEL, NotificationManagerCompat.IMPORTANCE_LOW).setName(getString(R.string.updates)).build(),
        )
        val back = PendingIntent.getActivity(this, 0, packageManager.getLaunchIntentForPackage(packageName), PendingIntent.FLAG_IMMUTABLE)
        val note = NotificationCompat.Builder(this, CHANNEL).setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle(getString(R.string.updating)).setContentText(getString(R.string.updating_more)).setContentIntent(back).setOngoing(true).build()
        ServiceCompat.startForeground(this, 1, note, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        val ask = intent?.getStringExtra("ask")
        if (ask == null || going) return START_NOT_STICKY
        going = true
        awake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "matchuplab:update").apply { acquire(LONGEST) }
        Glass.app = applicationContext
        Py.ask(this, "update", ask, Glass) { end() }
        return START_NOT_STICKY
    }

    /** Android gives this kind of work 6 hours a day. */
    override fun onTimeout(startId: Int, type: Int) = end()

    private fun end() {
        awake?.takeIf { it.isHeld }?.release()
        Glass.activity?.finish()
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
        stopSelf()
        android.os.Handler(mainLooper).postDelayed({ exitProcess(0) }, 1000) // the next update starts fresh
    }

    companion object {
        private const val CHANNEL = "updates"
        private const val LONGEST = 4 * 3600 * 1000L

        @JvmStatic
        fun start(context: Context, ask: String) =
            ContextCompat.startForegroundService(context, Intent(context, UpdateService::class.java).putExtra("ask", ask))
    }
}
