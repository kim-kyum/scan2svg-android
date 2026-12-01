package io.github.kimkyum.scan2svg

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager

/**
 * 변환할 쪽이 남아 있는 동안 켜 두는 포그라운드 서비스: 다른 앱으로 옮기거나 화면을 꺼도 변환이 이어진다.
 * (안드로이드는 뒤로 간 앱의 프로세스를 얼리거나 없앤다 — 알림이 떠 있는 서비스가 있으면 그러지 않는다.)
 * 일 자체는 Engine의 작업 줄이 한다. 이 서비스는 프로세스를 살려 두고(CPU 깨움 유지), 남은 쪽 수를 알림에 보여 줄 뿐.
 */
class ConvertService : Service() {
    private var wake: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val n = note(this, Engine.pending())
        try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
            else startForeground(ID, n)
        } catch (_: Throwable) {
            stopSelf(); return START_NOT_STICKY
        }
        running = true
        if (wake == null) {
            wake = (getSystemService(POWER_SERVICE) as PowerManager)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "scanote:convert").apply { setReferenceCounted(false); acquire(6 * 60 * 60 * 1000L) }
        }
        if (Engine.pending() == 0) stopSelf()
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        running = false
        try { wake?.release() } catch (_: Throwable) {}
        wake = null
        super.onDestroy()
    }

    companion object {
        private const val ID = 7301
        private const val CH = "convert"
        @Volatile private var running = false

        private fun note(ctx: Context, left: Int): Notification {
            val nm = ctx.getSystemService(NOTIFICATION_SERVICE) as NotificationManager
            if (Build.VERSION.SDK_INT >= 26 && nm.getNotificationChannel(CH) == null) {
                nm.createNotificationChannel(NotificationChannel(CH, "변환", NotificationManager.IMPORTANCE_LOW).apply {
                    description = "사진을 편집할 수 있는 문서로 바꾸는 동안 보입니다"
                })
            }
            val open = PendingIntent.getActivity(ctx, 0, Intent(ctx, LibraryActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            val b = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(ctx, CH) else @Suppress("DEPRECATION") Notification.Builder(ctx)
            return b.setSmallIcon(R.drawable.ic_document_scanner)
                .setContentTitle("Scanote 변환 중")
                .setContentText(if (left > 0) "${left}쪽 남음 — 다른 앱을 써도 계속됩니다" else "마무리하는 중")
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setContentIntent(open)
                .build()
        }

        /** Engine의 대기 줄이 바뀔 때마다: 남은 쪽이 있으면 서비스를 켜거나 알림을 고치고, 없으면 끈다. */
        fun sync(ctx: Context) {
            val app = ctx.applicationContext
            val left = Engine.pending()
            try {
                if (left > 0) {
                    if (running) {
                        (app.getSystemService(NOTIFICATION_SERVICE) as NotificationManager).notify(ID, note(app, left))
                    } else {
                        androidx.core.content.ContextCompat.startForegroundService(app, Intent(app, ConvertService::class.java))
                    }
                } else if (running) {
                    app.stopService(Intent(app, ConvertService::class.java))
                }
            } catch (_: Throwable) {
                // 뒤에 있을 때는 서비스를 새로 켤 수 없다(안드로이드 12부터) — 그때는 앱이 앞에 있는 동안만 변환이 돈다
            }
        }
    }
}
