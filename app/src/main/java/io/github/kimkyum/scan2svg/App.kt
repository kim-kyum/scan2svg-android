package io.github.kimkyum.scan2svg

import android.app.Activity
import android.app.ActivityManager
import android.app.AlertDialog
import android.app.ApplicationExitInfo
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.os.Build
import android.util.Log
import com.chaquo.python.android.PyApplication
import java.io.File
import java.io.PrintWriter
import java.io.StringWriter
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 앱 전체. 앱이 멈추면(자바·코틀린 예외) 그 내용을 파일로 남겨 두고, 다음에 열 때 보여 준다.
 * 파이썬·그림 라이브러리 같은 네이티브 코드에서 멈춘 경우는 안드로이드 11+가 남기는 종료 기록(ApplicationExitInfo)으로 알린다.
 */
class App : PyApplication() {
    override fun onCreate() {
        super.onCreate()
        val prev = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            try {
                CrashLog.write(this, t, e)
            } catch (_: Throwable) {
            }
            prev?.uncaughtException(t, e)
        }
    }
}

object CrashLog {
    private fun file(ctx: Context) = File(ctx.filesDir, "crash.txt")
    private fun doingFile(ctx: Context) = File(ctx.filesDir, "doing.txt")
    private fun pyFault(ctx: Context) = File(File(ctx.cacheDir, "scan2svg"), "py_fault.txt")

    /** 지금 하는 일을 파일에 적어 둔다(네이티브 오류로 앱이 갑자기 죽어도 다음 실행 때 알 수 있게). null이면 지운다. */
    fun mark(ctx: Context, what: String?) {
        try {
            if (what == null) doingFile(ctx).delete()
            else doingFile(ctx).writeText("${stamp(System.currentTimeMillis())}  $what")
        } catch (_: Exception) {
        }
    }
    private fun prefs(ctx: Context) = ctx.getSharedPreferences("crash", Context.MODE_PRIVATE)

    /** 지금 하던 일(변환 중인 쪽 등). 멈춘 기록에 함께 적는다. */
    @Volatile var context: String = ""

    fun write(ctx: Context, t: Thread, e: Throwable) {
        val sw = StringWriter()
        e.printStackTrace(PrintWriter(sw))
        val head = "${stamp(System.currentTimeMillis())}  스레드 ${t.name}\n" + info(ctx) +
            (if (context.isNotEmpty()) "하던 일: $context\n" else "")
        file(ctx).writeText(head + "\n" + sw.toString().take(30000))
    }

    private fun stamp(ms: Long) = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.KOREA).format(Date(ms))

    private fun info(ctx: Context): String {
        val v = try {
            ctx.packageManager.getPackageInfo(ctx.packageName, 0).versionName
        } catch (_: Exception) {
            "?"
        }
        return "앱 $v · ${Build.MANUFACTURER} ${Build.MODEL} · Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})\n"
    }

    /** 지난번 실행이 비정상으로 끝났으면 그 기록(없으면 null). 한 번 읽으면 지운다. */
    fun takePending(ctx: Context): String? {
        val parts = mutableListOf<String>()
        val f = file(ctx)
        if (f.exists()) {
            parts += f.readText()
            f.delete()
        }
        if (Build.VERSION.SDK_INT >= 30) {
            try {
                val am = ctx.getSystemService(ActivityManager::class.java)
                val seen = prefs(ctx).getLong("exit_seen", 0L)
                val list = am.getHistoricalProcessExitReasons(ctx.packageName, 0, 5)
                val newest = list.maxOfOrNull { it.timestamp } ?: 0L
                for (x in list.filter { it.timestamp > seen }.sortedBy { it.timestamp }) {
                    val why = when (x.reason) {
                        ApplicationExitInfo.REASON_CRASH -> if (parts.isNotEmpty()) null else "앱 오류로 종료"
                        ApplicationExitInfo.REASON_CRASH_NATIVE -> "네이티브 코드 오류로 종료(파이썬·그림 처리 쪽)"
                        ApplicationExitInfo.REASON_ANR -> "앱이 응답하지 않아 종료"
                        ApplicationExitInfo.REASON_LOW_MEMORY -> "기기 메모리가 모자라 종료"
                        ApplicationExitInfo.REASON_EXCESSIVE_RESOURCE_USAGE -> "자원을 너무 많이 써서 종료"
                        ApplicationExitInfo.REASON_INITIALIZATION_FAILURE -> "앱 시작 실패"
                        else -> null
                    } ?: continue
                    var extra = ""
                    if (x.reason == ApplicationExitInfo.REASON_CRASH_NATIVE && Build.VERSION.SDK_INT >= 31) {
                        extra = try { x.traceInputStream?.use { nativeFrames(it.readBytes()) } ?: "" } catch (_: Exception) { "" }
                    }
                    parts += "${stamp(x.timestamp)}  $why\n" + info(ctx) +
                        "기록: ${x.description ?: "-"} (상태 ${x.status}, 메모리 ${x.pss / 1024}MB)" +
                        (if (extra.isNotEmpty()) "\n$extra" else "")
                }
                if (newest > seen) prefs(ctx).edit().putLong("exit_seen", newest).apply()
            } catch (e: Exception) {
                Log.w(Pipeline.TAG, "exit info", e)
            }
        }
        if (parts.isNotEmpty()) {
            doingFile(ctx).takeIf { it.exists() }?.let { parts += "멈출 때 하던 일: " + it.readText(); it.delete() }
            pyFault(ctx).takeIf { it.exists() && it.length() > 0 }?.let {
                parts += "파이썬 위치:\n" + it.readText().take(6000)
                it.writeText("")
            }
        }
        return if (parts.isEmpty()) null else parts.joinToString("\n\n")
    }

    /** 네이티브 멈춤 기록(tombstone, protobuf)에서 읽을 수 있는 라이브러리·함수 이름만 뽑는다 */
    private fun nativeFrames(b: ByteArray): String {
        val runs = mutableListOf<String>()
        val sb = StringBuilder()
        for (x in b) {
            val c = x.toInt() and 0xFF
            if (c in 0x20..0x7E) sb.append(c.toChar()) else {
                if (sb.length >= 5) runs += sb.toString()
                sb.setLength(0)
            }
        }
        val keep = runs.filter { it.contains(".so") || it.startsWith("SIG") || it.contains("Abort") || it.contains("abort") ||
            it.contains("::") || it.startsWith("_Z") || it.contains("Fatal") }
        return keep.distinct().take(30).joinToString("\n") { "  " + it.take(160) }
    }

    /** 지난번에 멈춘 기록이 있으면 알려 주고, 복사·공유할 수 있게 한다. */
    fun showIfAny(a: Activity) {
        val txt = takePending(a) ?: return
        AlertDialog.Builder(a)
            .setTitle("지난번에 앱이 멈췄습니다")
            .setMessage("아래 기록을 복사해 보내 주시면 원인을 고칠 수 있습니다.\n\n" + txt.take(4000))
            .setPositiveButton("복사") { _, _ ->
                a.getSystemService(ClipboardManager::class.java)
                    .setPrimaryClip(ClipData.newPlainText("scan2svg 오류 기록", txt))
            }
            .setNeutralButton("공유") { _, _ ->
                a.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain")
                    .putExtra(Intent.EXTRA_TEXT, txt), "오류 기록 보내기"))
            }
            .setNegativeButton("닫기", null)
            .show()
    }
}
