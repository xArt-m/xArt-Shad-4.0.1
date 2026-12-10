package com.xart.shad

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat

/** Keeps the process alive (foreground + partial wake-lock) while a send job runs. */
class KeepAliveService : Service() {
    private var wl: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val text = intent?.getStringExtra("text") ?: "xArt Shad"
        ensureChannel(this)
        val n = NotificationCompat.Builder(this, CH)
            .setContentTitle("xArt Shad")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_sys_upload)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .build()
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } else startForeground(ID, n)
        if (wl == null) {
            val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
            wl = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "xart:send").apply { acquire(6 * 60 * 60 * 1000L) }
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        try { wl?.let { if (it.isHeld) it.release() } } catch (_: Throwable) { }
        wl = null
        super.onDestroy()
    }

    companion object {
        private const val CH = "xart_send"
        private const val ID = 4201
        private const val ID_DONE = 4202

        fun ensureChannel(c: Context) {
            if (Build.VERSION.SDK_INT >= 26) {
                val nm = c.getSystemService(NotificationManager::class.java)
                if (nm.getNotificationChannel(CH) == null)
                    nm.createNotificationChannel(NotificationChannel(CH, "xArt Shad", NotificationManager.IMPORTANCE_LOW))
            }
        }

        fun start(c: Context, text: String) {
            val i = Intent(c, KeepAliveService::class.java).putExtra("text", text)
            if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(i) else c.startService(i)
        }

        fun stop(c: Context) { c.stopService(Intent(c, KeepAliveService::class.java)) }

        fun notifyDone(c: Context, title: String, text: String) {
            ensureChannel(c)
            val n: Notification = NotificationCompat.Builder(c, CH)
                .setContentTitle(title).setContentText(text)
                .setSmallIcon(android.R.drawable.stat_sys_upload_done).setAutoCancel(true).build()
            try { (c.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).notify(ID_DONE, n) } catch (_: Throwable) { }
        }
    }
}
