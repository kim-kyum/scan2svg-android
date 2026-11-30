package io.github.kimkyum.scan2svg

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.os.Bundle
import android.view.Gravity
import android.view.Surface
import android.view.View
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import java.io.File
import java.util.concurrent.Executors
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * 스캔 전용 카메라: 화면에 비친 종이의 네 모서리를 실시간으로 찾아 초록 테두리로 보여 주고,
 * 종이가 화면에 잘 들어온 채 1초쯤 가만히 있으면 저절로 찍는다(자동 찍기는 끌 수 있다). 여러 장을 이어서 찍고 '완료'로 끝낸다.
 * 찍은 사진은 그대로 돌려주고, 펴기·보정은 변환 엔진이 한다(여기의 모서리는 화면 안내용).
 */
class ScanCameraActivity : ComponentActivity() {
    private lateinit var preview: PreviewView
    private lateinit var overlay: QuadOverlay
    private lateinit var hint: TextView
    private lateinit var countView: TextView
    private lateinit var autoBtn: TextView
    private var capture: ImageCapture? = null
    private val analysisPool = Executors.newSingleThreadExecutor()
    private val shots = ArrayList<String>()
    private var auto = true
    private var busy = false

    // 안정 판단: 최근 모서리들
    private val recent = ArrayDeque<FloatArray>()
    private var lastShotAt = 0L
    private var lastShotQuad: FloatArray? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = Color.BLACK
        auto = getPreferences(MODE_PRIVATE).getBoolean("auto", true)
        val root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        preview = PreviewView(this).apply { scaleType = PreviewView.ScaleType.FILL_CENTER }
        root.addView(preview, FrameLayout.LayoutParams(-1, -1))
        overlay = QuadOverlay(this)
        root.addView(overlay, FrameLayout.LayoutParams(-1, -1))
        hint = Ui.text(this, "종이를 화면에 맞춰 주세요", 17f, Color.WHITE, bold = true).apply {
            background = Ui.round(0x99000000.toInt(), Ui.dp(context, 18f))
            setPadding(Ui.dpi(context, 16), Ui.dpi(context, 8), Ui.dpi(context, 16), Ui.dpi(context, 8))
        }
        root.addView(hint, FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.CENTER_HORIZONTAL).apply { topMargin = Ui.dpi(this@ScanCameraActivity, 24) })

        val bottom = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(0x88000000.toInt())
            setPadding(Ui.dpi(context, 16), Ui.dpi(context, 12), Ui.dpi(context, 16), Ui.dpi(context, 20))
        }
        autoBtn = Ui.text(this, "", 15f, Color.WHITE, bold = true).apply {
            setPadding(Ui.dpi(context, 12), Ui.dpi(context, 10), Ui.dpi(context, 12), Ui.dpi(context, 10))
            setOnClickListener { auto = !auto; getPreferences(MODE_PRIVATE).edit().putBoolean("auto", auto).apply(); showAuto() }
        }
        showAuto()
        bottom.addView(autoBtn, LinearLayout.LayoutParams(0, -2, 1f))
        val shutter = View(this).apply {
            background = android.graphics.drawable.GradientDrawable().apply {
                shape = android.graphics.drawable.GradientDrawable.OVAL; setColor(Color.WHITE); setStroke(Ui.dpi(context, 5), 0xFF888888.toInt())
            }
            contentDescription = "찍기"
            setOnClickListener { shoot() }
        }
        bottom.addView(shutter, LinearLayout.LayoutParams(Ui.dpi(this, 72), Ui.dpi(this, 72)))
        countView = Ui.text(this, "", 15f, Color.WHITE, bold = true).apply {
            gravity = Gravity.END or Gravity.CENTER_VERTICAL
            setPadding(Ui.dpi(context, 12), Ui.dpi(context, 10), Ui.dpi(context, 12), Ui.dpi(context, 10))
            setOnClickListener { finishWithShots() }
        }
        bottom.addView(countView, LinearLayout.LayoutParams(0, -2, 1f))
        root.addView(bottom, FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM))
        setContentView(root)
        updateCount()

        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) startCamera()
        else requestPermissions(arrayOf(Manifest.permission.CAMERA), 1)
    }

    private fun showAuto() { autoBtn.text = if (auto) "자동 찍기 켬" else "자동 찍기 끔" }

    private fun updateCount() { countView.text = if (shots.isEmpty()) "닫기" else "완료 (${shots.size}장) ✓" }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) startCamera()
        else { setResult(RESULT_FIRST_USER); finish() }  // 권한이 없으면 기기 카메라 앱으로(DocActivity가 처리)
    }

    private fun startCamera() {
        val fut = ProcessCameraProvider.getInstance(this)
        fut.addListener({
            try {
                val provider = fut.get()
                @Suppress("DEPRECATION") val rot = windowManager.defaultDisplay.rotation
                val pv = Preview.Builder().build().also { it.setSurfaceProvider(preview.surfaceProvider) }
                // 찍는 사진은 카메라가 낼 수 있는 가장 큰 크기로(작으면 글자를 못 읽는다). 4:3이 센서 전체를 쓴다
                val sel = androidx.camera.core.resolutionselector.ResolutionSelector.Builder()
                    .setAspectRatioStrategy(androidx.camera.core.resolutionselector.AspectRatioStrategy.RATIO_4_3_FALLBACK_AUTO_STRATEGY)
                    .setResolutionStrategy(androidx.camera.core.resolutionselector.ResolutionStrategy.HIGHEST_AVAILABLE_STRATEGY)
                    .build()
                provider.unbindAll()
                if (SILENT) {
                    // 소리 없이 찍기: 한국에서 산 폰은 '사진 찍기'에 셔터 소리가 시스템에서 강제로 난다.
                    // 그래서 사진 찍기 대신, 카메라가 계속 보내는 영상(가장 큰 크기)에서 한 장을 떼어 JPEG로 저장한다
                    val an = ImageAnalysis.Builder().setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                        .setResolutionSelector(sel).build()
                    an.setAnalyzer(analysisPool) { img -> analyze(img) }
                    camera = provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, pv, an)
                } else {
                    val cap = ImageCapture.Builder().setCaptureMode(ImageCapture.CAPTURE_MODE_MAXIMIZE_QUALITY)
                        .setResolutionSelector(sel).setTargetRotation(rot).build()
                    @Suppress("DEPRECATION")
                    val an = ImageAnalysis.Builder().setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                        .setTargetResolution(android.util.Size(640, 480)).build()
                    an.setAnalyzer(analysisPool) { img -> analyze(img) }
                    provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, pv, cap, an)
                    capture = cap
                }
            } catch (e: Exception) {
                Ui.toast(this, "카메라를 열지 못했습니다: $e")
                setResult(RESULT_FIRST_USER); finish()
            }
        }, androidx.core.content.ContextCompat.getMainExecutor(this))
    }

    /** 미리보기 한 장에서 종이 모서리를 찾는다(밝은 종이 영역 → 네 극점). 화면 좌표로 바꿔 덮개에 그린다. */
    private var camera: androidx.camera.core.Camera? = null

    // 무음 찍기: 영상에서 연속 BURST장을 떼어 저장한다(첫 장 = 대표 파일, 나머지 = 대표_b1.jpg …).
    // 엔진이 여러 장을 서로 맞춰 겹친 뒤 평균을 내 잡음을 줄인다(사진 찍기의 여러 장 합성과 같은 원리)
    @Volatile private var burstFile: File? = null
    @Volatile private var burstIndex = 0

    private fun burstName(f: File, k: Int) = if (k == 0) f else File(f.parentFile, f.nameWithoutExtension + "_b$k.jpg")

    private fun analyze(img: ImageProxy) {
        try {
            val rot = img.imageInfo.rotationDegrees
            burstFile?.let { f ->
                val k = burstIndex
                val ok = try { YuvJpeg.save(img, burstName(f, k), rot); true } catch (e: Throwable) { false }
                if (!ok && k == 0) {
                    burstFile = null
                    runOnUiThread { busy = false; Ui.toast(this, "찍지 못했습니다") }
                } else {
                    burstIndex = k + 1
                    if (burstIndex >= BURST || !ok) {
                        burstFile = null
                        runOnUiThread { onSaved(f) }
                    }
                }
            }
            val q = PaperFinder.find(img)  // 사진(센서 방향) 좌표 [x0,y0,…] 0..1
            val vw = overlay.width.toFloat(); val vh = overlay.height.toFloat()
            val iw0 = img.width.toFloat(); val ih0 = img.height.toFloat()
            val (iw, ih) = if (rot % 180 == 0) iw0 to ih0 else ih0 to iw0
            val pts = q?.let { qq ->
                FloatArray(8).also { out ->
                    for (k in 0 until 4) {
                        var x = qq[2 * k] * iw0; var y = qq[2 * k + 1] * ih0
                        val (rx, ry) = when (rot) { 90 -> (ih0 - y) to x; 180 -> (iw0 - x) to (ih0 - y); 270 -> y to (iw0 - x); else -> x to y }
                        x = rx; y = ry
                        val s = max(vw / iw, vh / ih)
                        out[2 * k] = x * s + (vw - iw * s) / 2
                        out[2 * k + 1] = y * s + (vh - ih * s) / 2
                    }
                }
            }
            runOnUiThread { onQuad(pts, q != null && PaperFinder.lastTouchesEdge) }
        } catch (_: Throwable) {
        } finally {
            img.close()
        }
    }

    private fun onQuad(pts: FloatArray?, edge: Boolean) {
        overlay.quad = pts
        if (pts == null) {
            recent.clear()
            hint.text = "종이를 화면에 맞춰 주세요"
            overlay.steady = false
            return
        }
        recent.addLast(pts)
        while (recent.size > 10) recent.removeFirst()
        val size = hypot(overlay.width.toFloat(), overlay.height.toFloat())
        val first = recent.first()
        val moved = (0 until 8).maxOf { abs(first[it] - pts[it]) } / size
        val steady = recent.size >= 10 && moved < 0.012f
        overlay.steady = steady
        hint.text = when {
            busy -> "찍는 중…"
            edge -> "종이가 화면 밖으로 나갔어요 — 조금 멀리"
            steady && auto -> "찍어요!"
            auto -> "가만히 들고 있어요…"
            else -> "아래 단추로 찍으세요"
        }
        // 같은 종이를 거푸 찍지 않게: 찍은 뒤에는 종이가 바뀌거나(모서리가 크게 움직임) 3초가 지나야 다시
        val changed = lastShotQuad?.let { lq -> (0 until 8).maxOf { abs(lq[it] - pts[it]) } / size > 0.08f } ?: true
        if (auto && steady && !edge && !busy && changed && System.currentTimeMillis() - lastShotAt > 1500) shoot()
    }

    private fun onSaved(f: File) {
        busy = false
        shots.add(f.absolutePath)
        lastShotAt = System.currentTimeMillis()
        lastShotQuad = overlay.quad?.copyOf()
        recent.clear()
        updateCount()
        hint.text = "${shots.size}장 찍음 — 다음 장을 놓으세요"
    }

    private fun shoot() {
        if (busy) return
        val f = File(File(cacheDir, "camera").apply { mkdirs() }, "scan_${System.currentTimeMillis()}.jpg")
        if (SILENT) {  // 종이 가운데에 초점을 맞춘 뒤, 이어지는 영상 여러 장을 저장한다(소리 없음)
            busy = true
            hint.text = "찍는 중… 가만히 들고 있어요"
            var started = false
            val go = Runnable {
                if (started) return@Runnable
                started = true
                overlay.flash()
                burstIndex = 0
                burstFile = f
            }
            val cam = camera
            val q = overlay.quad
            if (cam != null && preview.width > 0) {
                val cx = q?.let { (it[0] + it[2] + it[4] + it[6]) / 4 } ?: preview.width / 2f
                val cy = q?.let { (it[1] + it[3] + it[5] + it[7]) / 4 } ?: preview.height / 2f
                try {
                    val pt = preview.meteringPointFactory.createPoint(cx, cy)
                    val act = androidx.camera.core.FocusMeteringAction.Builder(pt,
                        androidx.camera.core.FocusMeteringAction.FLAG_AF or androidx.camera.core.FocusMeteringAction.FLAG_AE)
                        .setAutoCancelDuration(3, java.util.concurrent.TimeUnit.SECONDS).build()
                    cam.cameraControl.startFocusAndMetering(act)
                        .addListener(go, androidx.core.content.ContextCompat.getMainExecutor(this))
                } catch (_: Exception) { go.run() }
                overlay.postDelayed(go, 1500)  // 초점이 늦으면 그냥 찍는다
            } else go.run()
            return
        }
        val cap = capture ?: return
        busy = true
        overlay.flash()
        cap.takePicture(ImageCapture.OutputFileOptions.Builder(f).build(), androidx.core.content.ContextCompat.getMainExecutor(this@ScanCameraActivity), object : ImageCapture.OnImageSavedCallback {
            override fun onImageSaved(o: ImageCapture.OutputFileResults) = onSaved(f)

            override fun onError(e: ImageCaptureException) {
                busy = false
                Ui.toast(this@ScanCameraActivity, "찍지 못했습니다: ${e.message}")
            }
        })
    }

    private fun finishWithShots() {
        if (shots.isEmpty()) { setResult(RESULT_CANCELED); finish(); return }
        setResult(RESULT_OK, Intent().putStringArrayListExtra(EXTRA_FILES, shots))
        finish()
    }

    @Deprecated("framework API")
    override fun onBackPressed() = finishWithShots()

    override fun onDestroy() {
        super.onDestroy()
        analysisPool.shutdown()
    }

    /** 찾은 종이 테두리를 그리는 덮개 */
    class QuadOverlay(ctx: android.content.Context) : View(ctx) {
        var quad: FloatArray? = null
            set(v) { field = v; invalidate() }
        var steady = false
            set(v) { field = v; invalidate() }
        private var flashUntil = 0L
        private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = 6f; strokeJoin = Paint.Join.ROUND }
        private val fill = Paint(Paint.ANTI_ALIAS_FLAG)

        fun flash() { flashUntil = System.currentTimeMillis() + 180; invalidate(); postDelayed({ invalidate() }, 200) }

        override fun onDraw(c: Canvas) {
            if (System.currentTimeMillis() < flashUntil) { c.drawColor(0x66FFFFFF); return }
            val q = quad ?: return
            val p = Path().apply {
                moveTo(q[0], q[1]); lineTo(q[2], q[3]); lineTo(q[4], q[5]); lineTo(q[6], q[7]); close()
            }
            val col = if (steady) 0xFF2ECC71.toInt() else 0xFF4DABF7.toInt()
            fill.color = (col and 0x00FFFFFF) or 0x33000000
            c.drawPath(p, fill)
            line.color = col
            c.drawPath(p, line)
        }
    }

    companion object {
        const val EXTRA_FILES = "files"
        /** 소리 없이 찍기(카메라 영상에서 한 장). false면 보통 사진 찍기(셔터 소리가 날 수 있다) */
        const val SILENT = true
        /** 무음 찍기 때 이어서 떼어 낼 영상 장수(엔진이 맞춰 겹쳐 평균) */
        const val BURST = 5
    }
}

/** 카메라 영상 한 장(YUV_420_888)을 JPEG 파일로. 회전은 EXIF에 적는다(엔진·보기 모두 EXIF를 따른다). */
object YuvJpeg {
    fun save(img: ImageProxy, f: File, rotation: Int) {
        val w = img.width; val h = img.height
        val nv21 = ByteArray(w * h * 3 / 2)
        val y = img.planes[0]; val u = img.planes[1]; val v = img.planes[2]
        // 밝기(Y): 줄 간격(rowStride)을 건너뛰며 복사
        val yb = y.buffer; val yr = y.rowStride; val yp = y.pixelStride
        var o = 0
        for (r in 0 until h) {
            if (yp == 1) { yb.position(r * yr); yb.get(nv21, o, w); o += w }
            else for (c in 0 until w) nv21[o++] = yb.get(r * yr + c * yp)
        }
        // 색(V,U 번갈아 = NV21)
        val ub = u.buffer; val vb = v.buffer
        val ur = u.rowStride; val up = u.pixelStride; val vr = v.rowStride; val vp = v.pixelStride
        for (r in 0 until h / 2) for (c in 0 until w / 2) {
            nv21[o++] = vb.get(r * vr + c * vp)
            nv21[o++] = ub.get(r * ur + c * up)
        }
        f.outputStream().use { out ->
            android.graphics.YuvImage(nv21, android.graphics.ImageFormat.NV21, w, h, null)
                .compressToJpeg(android.graphics.Rect(0, 0, w, h), 95, out)
        }
        val ori = when (rotation) {
            90 -> android.media.ExifInterface.ORIENTATION_ROTATE_90
            180 -> android.media.ExifInterface.ORIENTATION_ROTATE_180
            270 -> android.media.ExifInterface.ORIENTATION_ROTATE_270
            else -> android.media.ExifInterface.ORIENTATION_NORMAL
        }
        android.media.ExifInterface(f.absolutePath).apply {
            setAttribute(android.media.ExifInterface.TAG_ORIENTATION, ori.toString())
            saveAttributes()
        }
    }
}

/**
 * 미리보기(Y 밝기 평면)에서 종이 찾기. 작게 줄인 그림에서 가운데와 이어진 밝은 영역을 종이로 보고,
 * 네 극점(x+y 최소·최대, x−y 최소·최대)을 모서리로 쓴다. 단순하지만 책상 위의 종이에는 잘 맞고 빠르다(한 장 수 ms).
 */
object PaperFinder {
    @Volatile var lastTouchesEdge = false

    fun find(img: ImageProxy): FloatArray? {
        val plane = img.planes[0]
        val buf = plane.buffer
        val rs = plane.rowStride; val ps = plane.pixelStride
        val W = img.width; val H = img.height
        val step = max(1, max(W, H) / 160)
        val w = W / step; val h = H / step
        val g = IntArray(w * h)
        for (y in 0 until h) {
            val row = y * step * rs
            for (x in 0 until w) g[y * w + x] = buf.get(row + x * step * ps).toInt() and 0xFF
        }
        // 가운데 영역과 가장자리의 밝기
        var cs = 0L; var cn = 0
        for (y in h / 3 until 2 * h / 3) for (x in w / 3 until 2 * w / 3) { cs += g[y * w + x]; cn++ }
        val center = (cs / max(1, cn)).toInt()
        var es = 0L; var en = 0
        for (x in 0 until w) { es += g[x] + g[(h - 1) * w + x]; en += 2 }
        for (y in 0 until h) { es += g[y * w] + g[y * w + w - 1]; en += 2 }
        val edge = (es / max(1, en)).toInt()
        if (center - edge < 18) { lastTouchesEdge = false; return null }
        val t = (center + edge) / 2
        // 가운데에서 이어진 밝은 영역(4방향). 글자 같은 작은 어두운 점은 무시되도록 문턱을 조금 낮게
        val mask = BooleanArray(w * h) { g[it] >= t }
        val seen = BooleanArray(w * h)
        val stack = IntArray(4 * w * h + 8)
        var sp = 0
        val start = (h / 2) * w + w / 2
        if (!mask[start]) {
            // 가운데가 글자 위일 수 있다: 가까운 밝은 칸에서 시작
            var found = -1
            loop@ for (r in 1 until min(w, h) / 4) for (dy in -r..r) for (dx in -r..r) {
                val i = (h / 2 + dy) * w + (w / 2 + dx)
                if (i in mask.indices && mask[i]) { found = i; break@loop }
            }
            if (found < 0) return null
            stack[sp++] = found
        } else stack[sp++] = start
        var area = 0
        var minS = Int.MAX_VALUE; var maxS = Int.MIN_VALUE; var minD = Int.MAX_VALUE; var maxD = Int.MIN_VALUE
        var tl = 0; var br = 0; var tr = 0; var bl = 0
        var touches = false
        while (sp > 0) {
            val i = stack[--sp]
            if (seen[i] || !mask[i]) continue
            seen[i] = true
            area++
            val x = i % w; val y = i / w
            if (x == 0 || y == 0 || x == w - 1 || y == h - 1) touches = true
            val s = x + y; val d = x - y
            if (s < minS) { minS = s; tl = i }
            if (s > maxS) { maxS = s; br = i }
            if (d > maxD) { maxD = d; tr = i }
            if (d < minD) { minD = d; bl = i }
            if (x > 0) stack[sp++] = i - 1
            if (x < w - 1) stack[sp++] = i + 1
            if (y > 0) stack[sp++] = i - w
            if (y < h - 1) stack[sp++] = i + w
            if (sp >= stack.size - 4) break
        }
        if (area < 0.15 * w * h) return null
        lastTouchesEdge = touches
        fun pt(i: Int) = floatArrayOf((i % w + 0.5f) / w, (i / w + 0.5f) / h)
        val a = pt(tl); val b = pt(tr); val c = pt(br); val d = pt(bl)
        return floatArrayOf(a[0], a[1], b[0], b[1], c[0], c[1], d[0], d[1])
    }
}
