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
import kotlin.math.roundToInt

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
    private var silent = true   // 설정 '소리 없이 찍기'
    @Volatile private var lastRot = 0   // 분석 영상의 회전(센서 → 화면). 사진 찍기 때 quad.txt에 함께 적는다
    private var busy = false

    // 안정 판단: 최근 모서리들
    private val recent = ArrayDeque<FloatArray>()
    private var lastShotAt = 0L
    private var lastShotQuad: FloatArray? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Ui.applyTheme(this)
        window.statusBarColor = Color.BLACK
        auto = Settings.autoShoot(this)
        silent = Settings.silentShot(this)
        val root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        preview = PreviewView(this).apply { scaleType = PreviewView.ScaleType.FILL_CENTER }
        root.addView(preview, FrameLayout.LayoutParams(-1, -1))
        overlay = QuadOverlay(this)
        root.addView(overlay, FrameLayout.LayoutParams(-1, -1))
        hint = Ui.text(this, "종이를 화면에 맞춰 주세요", 17f, CAM_INK, bold = true).apply {
            background = Ui.round(0xCC1C1C1C.toInt(), Ui.dp(context, 18f), CAM_INK, Ui.dpi(context, 1))
            setPadding(Ui.dpi(context, 16), Ui.dpi(context, 8), Ui.dpi(context, 16), Ui.dpi(context, 8))
        }
        root.addView(hint, FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.CENTER_HORIZONTAL).apply { topMargin = Ui.dpi(this@ScanCameraActivity, 24) })

        val bottom = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(0xCC1C1C1C.toInt())
            setPadding(Ui.dpi(context, 16), Ui.dpi(context, 12), Ui.dpi(context, 16), Ui.dpi(context, 20))
        }
        // 자동 찍기 켜고 끄기: 눈에 띄는 단추(켜면 베이지로 칠함). 설정 창의 '카메라 자동 찍기'와 같은 값
        autoBtn = Ui.text(this, "", 15f, CAM_INK, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(Ui.dpi(context, 14), Ui.dpi(context, 10), Ui.dpi(context, 14), Ui.dpi(context, 10))
            setOnClickListener { auto = !auto; Settings.setAutoShoot(this@ScanCameraActivity, auto); showAuto() }
        }
        showAuto()
        bottom.addView(LinearLayout(this).apply {
            addView(autoBtn, LinearLayout.LayoutParams(-2, -2))
        }, LinearLayout.LayoutParams(0, -2, 1f))
        val shutter = View(this).apply {
            // 셔터: 베이지 팔각형(로우폴리 면) + 짙은 테두리(아이콘과 같은 느낌)
            background = Ui.PolyBox(CAM_INK, 999f, 0xFF1C1C1C.toInt(), Ui.dp(context, 3.5f))
            contentDescription = "찍기"
            setOnClickListener { shoot() }
        }
        bottom.addView(shutter, LinearLayout.LayoutParams(Ui.dpi(this, 72), Ui.dpi(this, 72)))
        countView = Ui.text(this, "", 15f, CAM_INK, bold = true).apply {
            gravity = Gravity.END or Gravity.CENTER_VERTICAL
            setPadding(Ui.dpi(context, 12), Ui.dpi(context, 10), Ui.dpi(context, 12), Ui.dpi(context, 10))
            setOnClickListener { finishWithShots() }
        }
        bottom.addView(countView, LinearLayout.LayoutParams(0, -2, 1f))
        root.addView(bottom, FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM))
        setContentView(root)
        updateCount()

        // 엔진(파이썬)을 미리 깨워 둔다: 처음 한 번은 몇 초 걸린다. 그동안은 빠른 찾기만 쓴다
        pyPool.execute {
            try { Pipeline.python(this).getModule("android_main"); pyReady = true } catch (_: Throwable) {}
        }
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) startCamera()
        else requestPermissions(arrayOf(Manifest.permission.CAMERA), 1)
    }

    private fun showAuto() {
        autoBtn.text = if (auto) "자동 찍기: 켬" else "자동 찍기: 끔"
        autoBtn.setTextColor(if (auto) 0xFF1C1C1C.toInt() else CAM_INK)
        autoBtn.background = Ui.round(if (auto) CAM_INK else 0x00000000, Ui.dp(this, 18f), CAM_INK, Ui.dpi(this, 2))
    }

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
                if (silent) {
                    // 소리 없이 찍기: 한국에서 산 폰은 '사진 찍기'에 셔터 소리가 시스템에서 강제로 난다.
                    // 그래서 사진 찍기 대신, 카메라가 계속 보내는 영상(가장 큰 크기)에서 한 장을 떼어 JPEG로 저장한다
                    val anb = ImageAnalysis.Builder().setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                        .setResolutionSelector(sel)
                    tuneForText(anb)
                    val an = anb.build()
                    an.setAnalyzer(analysisPool) { img -> analyze(img) }
                    camera = provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, pv, an)
                    f35 = focal35(camera)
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

    /**
     * 소리 없이 찍기(영상에서 떼어 냄)의 화질을 글자에 맞춘다. 영상은 사진 찍기보다 기기가 덜 다듬어 주므로:
     *  - 가장자리 또렷하게 하기(EDGE_MODE)는 최고 품질로
     *  - 잡음 지우기(NOISE_REDUCTION)는 가장 약하게: 잡음은 엔진이 12장을 겹쳐 지우고, 기기의 잡음 지우기는 작은 글자 획을 뭉갠다
     *  - 노출은 짧게(초당 30장을 지키는 범위): 손 떨림·흔들림 흐림이 줄고, 늘어난 잡음은 겹치기로 지운다
     * 기기가 지원하는 값만 쓴다(없으면 그대로).
     */
    @androidx.annotation.OptIn(androidx.camera.camera2.interop.ExperimentalCamera2Interop::class)
    private fun tuneForText(b: ImageAnalysis.Builder) {
        try {
            val cm = getSystemService(CAMERA_SERVICE) as android.hardware.camera2.CameraManager
            val id = cm.cameraIdList.firstOrNull {
                cm.getCameraCharacteristics(it).get(android.hardware.camera2.CameraCharacteristics.LENS_FACING) ==
                    android.hardware.camera2.CameraCharacteristics.LENS_FACING_BACK
            } ?: return
            val ch = cm.getCameraCharacteristics(id)
            val ext = androidx.camera.camera2.interop.Camera2Interop.Extender(b)
            ch.get(android.hardware.camera2.CameraCharacteristics.EDGE_AVAILABLE_EDGE_MODES)?.let { modes ->
                if (android.hardware.camera2.CameraMetadata.EDGE_MODE_HIGH_QUALITY in modes)
                    ext.setCaptureRequestOption(android.hardware.camera2.CaptureRequest.EDGE_MODE,
                        android.hardware.camera2.CameraMetadata.EDGE_MODE_HIGH_QUALITY)
            }
            ch.get(android.hardware.camera2.CameraCharacteristics.NOISE_REDUCTION_AVAILABLE_NOISE_REDUCTION_MODES)?.let { modes ->
                val m = listOf(android.hardware.camera2.CameraMetadata.NOISE_REDUCTION_MODE_MINIMAL,
                    android.hardware.camera2.CameraMetadata.NOISE_REDUCTION_MODE_FAST).firstOrNull { it in modes }
                if (m != null) ext.setCaptureRequestOption(android.hardware.camera2.CaptureRequest.NOISE_REDUCTION_MODE, m)
            }
            ch.get(android.hardware.camera2.CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES)
                ?.filter { it.upper >= 30 }?.maxByOrNull { it.lower }?.let {
                    ext.setCaptureRequestOption(android.hardware.camera2.CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, it)
                }
        } catch (_: Throwable) {}
    }

    /** 미리보기 한 장에서 종이 모서리를 찾는다(밝은 종이 영역 → 네 극점). 화면 좌표로 바꿔 덮개에 그린다. */
    private var camera: androidx.camera.core.Camera? = null

    // 무음 찍기: 영상에서 연속 BURST장을 떼어 저장한다(첫 장 = 대표 파일, 나머지 = 대표_b1.jpg …).
    // 엔진이 여러 장을 서로 맞춰 겹친 뒤 평균을 내 잡음을 줄인다(사진 찍기의 여러 장 합성과 같은 원리)
    /** 35mm 환산 초점거리(mm). 엔진의 입체 모델이 시작값으로 쓴다(사진 EXIF에 적는다). 모르면 0 */
    @Volatile private var f35 = 0

    @android.annotation.SuppressLint("UnsafeOptInUsageError")
    private fun focal35(cam: androidx.camera.core.Camera?): Int = try {
        val ch = androidx.camera.camera2.interop.Camera2CameraInfo.from(cam!!.cameraInfo)
        val fl = ch.getCameraCharacteristic(android.hardware.camera2.CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS)!![0]
        val sz = ch.getCameraCharacteristic(android.hardware.camera2.CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE)!!
        (fl * 43.27f / hypot(sz.width, sz.height)).roundToInt()
    } catch (_: Throwable) { 0 }

    // 정밀 찾기(파이썬)
    private val pyPool = Executors.newSingleThreadExecutor()
    private val pyBusy = java.util.concurrent.atomic.AtomicBoolean(false)
    @Volatile private var pyReady = false
    @Volatile private var pyQuad: FloatArray? = null
    @Volatile private var pyKAt: FloatArray? = null
    @Volatile private var pyAt = 0L
    @Volatile private var precise = false

    @Volatile private var burstFile: File? = null
    @Volatile private var burstIndex = 0

    // 장마다 손실 없는 원본(대표_bK.yuv)을 따로 쓰는 일꾼 한 명. 영상 받는 쪽은 바이트만 떠서 넘기고 곧바로 다음 장을 받는다
    private val writer = Executors.newSingleThreadExecutor()
    private val pending = java.util.concurrent.atomic.AtomicInteger(0)
    @Volatile private var burstFirst: ByteArray? = null
    @Volatile private var burstFail = false
    // 화면에 보여 준 종이 사각형(센서 방향 0..1). 찍을 때 함께 저장해 엔진이 이 사각형대로 자르는 것을 바탕으로 삼는다
    @Volatile private var shownQ: FloatArray? = null
    @Volatile private var shownAt = 0L
    @Volatile private var burstQuad: FloatArray? = null

    private fun analyze(img: ImageProxy) {
        try {
            val rot = img.imageInfo.rotationDegrees
            lastRot = rot
            val bf = burstFile
            if (bf != null) {
                // 여러 장 찍는 동안에는 종이 찾기를 쉬고 영상을 빠짐없이 받는다(이어진 장일수록 서로 잘 맞는다)
                if (pending.get() >= 3) return  // 쓰기가 밀리면 이 장은 건너뜀(메모리를 아끼려고)
                val k = burstIndex
                val w = img.width; val h = img.height
                val data = try { YuvJpeg.nv21(img) } catch (_: Throwable) { null }
                if (data == null) { burstFail = true } else {
                    if (k == 0) burstFirst = data
                    pending.incrementAndGet()
                    writer.execute {
                        try { YuvJpeg.saveRaw(data, w, h, rot, File(bf.parentFile, bf.nameWithoutExtension + "_b$k.yuv")) }
                        catch (_: Throwable) { if (k == 0) burstFail = true }
                        finally { pending.decrementAndGet() }
                    }
                }
                burstIndex = k + 1
                if (burstIndex >= BURST || burstFail) {
                    burstFile = null
                    val first = burstFirst
                    burstFirst = null
                    // 마지막에: 첫 장을 JPEG로(문서함 미리보기·원본용, 회전·초점거리는 EXIF로)
                    val bq = burstQuad
                    writer.execute {
                        val ok = first != null && try { YuvJpeg.saveJpeg(first, w, h, bf, rot, f35); true } catch (_: Throwable) { false }
                        if (ok && bq != null) try {  // 대표_quad.txt: "회전 x0 y0 … x3 y3"(센서 방향 0..1)
                            File(bf.parentFile, bf.nameWithoutExtension + "_quad.txt").writeText("$rot " + bq.joinToString(" "))
                        } catch (_: Throwable) {}
                        runOnUiThread {
                            if (ok) onSaved(bf) else { busy = false; Ui.toast(this, "찍지 못했습니다") }
                        }
                    }
                }
                return
            }
            val kq = PaperFinder.find(img)  // 빠른 찾기: 사진(센서 방향) 좌표 [x0,y0,…] 0..1
            val kEdge = PaperFinder.lastTouchesEdge
            // 정밀 찾기(엔진과 같은 방법, 파이썬): 쉬고 있으면 지금 장을 작게 넘긴다. 결과는 1초쯤 늦게 온다
            if (pyReady && pyBusy.compareAndSet(false, true)) {
                val (nv, sw, sh) = SmallNv21.make(img, 480)
                val kAt = kq?.copyOf()
                pyPool.execute {
                    try {
                        val s = Pipeline.python(this).getModule("android_main").callAttr("find_quad_nv21", nv, sw, sh).toString()
                        val v = s.split(',').mapNotNull { it.toFloatOrNull() }
                        pyQuad = if (v.size == 8) v.toFloatArray() else null
                        pyKAt = kAt
                        pyAt = System.currentTimeMillis()
                    } catch (_: Throwable) {
                    } finally { pyBusy.set(false) }
                }
            }
            // 보여 줄 것: 정밀 결과가 최근 것이고, 그 뒤로 빠른 찾기 결과가 거의 안 움직였으면(폰이 가만히 있음) 정밀 결과.
            // 빠른 찾기가 못 찾은 경우(흰 책상 등)에도 최근 정밀 결과를 쓴다
            val now = System.currentTimeMillis()
            val pq = pyQuad
            val fresh = pq != null && now - pyAt < 1600
            val still = kq != null && pyKAt != null && (0 until 8).maxOf { abs(kq[it] - pyKAt!![it]) } < 0.03f
            val usePy = fresh && (still || (kq == null && now - pyAt < 1000))
            val q = if (usePy) pq else kq
            val edgeHit = if (usePy) pq!!.any { it < 0.008f || it > 0.992f } else kEdge
            precise = usePy
            if (q != null) { shownQ = q.copyOf(); shownAt = now }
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
            runOnUiThread { onQuad(pts, q != null && edgeHit) }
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
        // 종이가 화면의 몇 %를 차지하나(신발끈 공식). 작으면 글자 한 자가 몇 화소밖에 안 돼 인식이 크게 나빠진다
        val area = abs((0 until 4).sumOf { k ->
            val j = (k + 1) % 4
            (pts[2 * k] * pts[2 * j + 1] - pts[2 * j] * pts[2 * k + 1]).toDouble()
        }) / 2 / max(1f, overlay.width.toFloat() * overlay.height)
        hint.text = when {
            busy -> "찍는 중…"
            edge -> "종이가 화면 밖으로 나갔어요 — 조금 멀리"
            area < 0.22 -> "종이가 작게 보여요 — 더 가까이 대면 글자가 선명해져요"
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
        if (silent) {  // 종이 가운데에 초점을 맞춘 뒤, 이어지는 영상 여러 장을 저장한다(소리 없음)
            busy = true
            hint.text = "찍는 중… 가만히 들고 있어요"
            var started = false
            val go = Runnable {
                if (started) return@Runnable
                started = true
                overlay.flash()
                burstIndex = 0
                burstFail = false
                burstQuad = if (System.currentTimeMillis() - shownAt < 2500) shownQ?.copyOf() else null
                burstFirst = null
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
        // 화면에 보여 준 종이 사각형도 함께 남긴다(무음 찍기와 같은 quad.txt: 엔진이 이 사각형대로 잘라 편다)
        val bq = if (System.currentTimeMillis() - shownAt < 2500) shownQ?.copyOf() else null
        val qRot = lastRot
        cap.takePicture(ImageCapture.OutputFileOptions.Builder(f).build(), androidx.core.content.ContextCompat.getMainExecutor(this@ScanCameraActivity), object : ImageCapture.OnImageSavedCallback {
            override fun onImageSaved(o: ImageCapture.OutputFileResults) {
                if (bq != null) try {
                    File(f.parentFile, f.nameWithoutExtension + "_quad.txt").writeText("$qRot " + bq.joinToString(" "))
                } catch (_: Throwable) {}
                onSaved(f)
            }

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
        pyPool.shutdown()
        writer.shutdown()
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
            val col = if (steady) CAM_INK else 0xFFA79F90.toInt()   // 찾는 중엔 흐린 베이지, 멈추면 밝은 베이지 펜
            fill.color = (col and 0x00FFFFFF) or 0x33000000
            c.drawPath(p, fill)
            line.color = col; line.strokeWidth = if (steady) 8f else 4f
            c.drawPath(p, line)
        }
    }

    companion object {
        /** 카메라 화면은 늘 어둡게: 아이콘 다크 모드판처럼 짙은 회색 + 베이지 펜 */
        val CAM_INK = 0xFFE8DDC7.toInt()
        const val EXTRA_FILES = "files"
        /** 무음 찍기 때 이어서 떼어 낼 영상 장수(엔진이 맞춰 겹쳐 합친다 — 폰 카메라의 여러 장 합성과 같은 원리, 장수도 비슷하게) */
        const val BURST = 12
    }
}

/** 카메라 영상 한 장(YUV_420_888)을 JPEG 파일로. 회전은 EXIF에 적는다(엔진·보기 모두 EXIF를 따른다). */
object YuvJpeg {
    /** 영상 한 장 → NV21 바이트(밝기 전부 + V,U 번갈아). 여러 장 합성용으로 손실 없이 빠르게 떠 둔다 */
    fun nv21(img: ImageProxy): ByteArray {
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
        // 대부분의 폰은 V 평면 버퍼가 이미 V,U,V,U… 로 놓여 있다 → 줄째로 복사(한 점씩보다 수십 배 빠르다)
        val interleaved = up == 2 && vp == 2 && ur == vr && vb.capacity() >= 2 &&
            (0 until 32).all { i -> val j = (i * 7919) % (ub.capacity() - 1); vb.get(j + 1) == ub.get(j) }
        if (interleaved) {
            for (r in 0 until h / 2) {
                val start = r * vr
                val n = min(w, vb.capacity() - start)
                vb.position(start); vb.get(nv21, o, n)
                if (n < w) nv21[o + w - 1] = ub.get(start + w - 2)  // 마지막 줄의 끝 U 한 바이트
                o += w
            }
        } else for (r in 0 until h / 2) for (c in 0 until w / 2) {
            nv21[o++] = vb.get(r * vr + c * vp)
            nv21[o++] = ub.get(r * ur + c * up)
        }
        return nv21
    }

    /** NV21을 손실 없이 파일로: 머리 16바이트("NV21", 가로, 세로, 회전 — 작은 끝 정수) + 바이트 그대로. 엔진이 읽는다 */
    fun saveRaw(nv21: ByteArray, w: Int, h: Int, rotation: Int, f: File) {
        val hd = java.nio.ByteBuffer.allocate(16).order(java.nio.ByteOrder.LITTLE_ENDIAN)
        hd.put("NV21".toByteArray()); hd.putInt(w); hd.putInt(h); hd.putInt(rotation)
        f.outputStream().use { it.write(hd.array()); it.write(nv21) }
    }

    fun save(img: ImageProxy, f: File, rotation: Int, focal35mm: Int = 0) =
        saveJpeg(nv21(img), img.width, img.height, f, rotation, focal35mm)

    fun saveJpeg(nv21: ByteArray, w: Int, h: Int, f: File, rotation: Int, focal35mm: Int = 0) {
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
            if (focal35mm > 0) setAttribute(android.media.ExifInterface.TAG_FOCAL_LENGTH_IN_35MM_FILM, focal35mm.toString())
            saveAttributes()
        }
    }
}

/**
 * 미리보기에서 빠르게 종이 찾기(매 장, 수 ms). 엔진의 '종이다움'과 같은 생각:
 *  종이다움 = 밝기 − 2.5×색 진하기(흰 종이는 밝고 색이 없다) → 가운데 종이와 비슷한 곳 → 글자 메우기(닫기)·가는 다리 끊기
 *  → 가운데에 가장 많이 걸친 덩어리 → 볼록 껍질 → 껍질 꼭짓점 넷으로 만든 가장 넓은 사각형.
 * 흰 책상처럼 이것으로 가를 수 없는 경우는 엔진의 정밀 찾기(파이썬, 뒤에서 따로)가 맡는다.
 */
object PaperFinder {
    @Volatile var lastTouchesEdge = false

    fun find(img: ImageProxy): FloatArray? {
        val W = img.width; val H = img.height
        val yPl = img.planes[0]; val uPl = img.planes[1]; val vPl = img.planes[2]
        val yb = yPl.buffer; val ub = uPl.buffer; val vb = vPl.buffer
        val yrs = yPl.rowStride; val yps = yPl.pixelStride
        val urs = uPl.rowStride; val ups = uPl.pixelStride; val vrs = vPl.rowStride; val vps = vPl.pixelStride
        val step = max(1, max(W, H) / 200)
        val w = W / step; val h = H / step
        val p0 = IntArray(w * h)
        for (y in 0 until h) {
            val sy = y * step
            for (x in 0 until w) {
                val sx = x * step
                val Y = yb.get(sy * yrs + sx * yps).toInt() and 0xFF
                val U = ub.get((sy / 2) * urs + (sx / 2) * ups).toInt() and 0xFF
                val V = vb.get((sy / 2) * vrs + (sx / 2) * vps).toInt() and 0xFF
                p0[y * w + x] = (Y - 5 * (abs(U - 128) + abs(V - 128)) / 2).coerceIn(0, 255)
            }
        }
        // 3×3 평균
        val P = IntArray(w * h)
        for (y in 0 until h) for (x in 0 until w) {
            var s = 0
            for (dy in -1..1) for (dx in -1..1) s += p0[(y + dy).coerceIn(0, h - 1) * w + (x + dx).coerceIn(0, w - 1)]
            P[y * w + x] = s / 9
        }
        // 가운데(35~65%) 종이다움의 75% 값을 기준으로
        val x0 = (w * 0.35).toInt(); val x1 = (w * 0.65).toInt(); val y0 = (h * 0.35).toInt(); val y1 = (h * 0.65).toInt()
        val hist = IntArray(256)
        var nC = 0
        for (y in y0 until y1) for (x in x0 until x1) { hist[P[y * w + x]]++; nC++ }
        var acc = 0; var ref = 255
        for (v in 0..255) { acc += hist[v]; if (acc >= 0.75 * nC) { ref = v; break } }
        if (ref < 70) { lastTouchesEdge = false; return null }
        val t = ref - max(18.0, 0.14 * ref)
        var m = BooleanArray(w * h) { P[it] >= t }
        fun morph(a: BooleanArray, dilate: Boolean): BooleanArray {
            val o = BooleanArray(w * h)
            for (y in 0 until h) for (x in 0 until w) {
                var r = !dilate
                loop@ for (dy in -1..1) for (dx in -1..1) {
                    val yy = y + dy; val xx = x + dx
                    val v = if (yy < 0 || yy >= h || xx < 0 || xx >= w) !dilate else a[yy * w + xx]
                    if (dilate && v) { r = true; break@loop }
                    if (!dilate && !v) { r = false; break@loop }
                }
                o[y * w + x] = r
            }
            return o
        }
        repeat(2) { m = morph(m, true) }   // 글자 메우기
        repeat(3) { m = morph(m, false) }  // 한 번 더 깎아 가는 다리(반사·그림자)를 끊고
        m = morph(m, true)
        // 덩어리 나누기(4방향) — 가운데 칸에 가장 많이 걸친 것
        val lab = IntArray(w * h)
        val stack = IntArray(w * h)
        var nLab = 0
        val inCenter = IntArray(w * h / 4 + 2)
        val areaOf = IntArray(w * h / 4 + 2)
        for (s in 0 until w * h) {
            if (!m[s] || lab[s] != 0) continue
            nLab++
            if (nLab >= inCenter.size) break
            var sp = 0
            stack[sp++] = s; lab[s] = nLab
            while (sp > 0) {
                val i = stack[--sp]
                areaOf[nLab]++
                val x = i % w; val y = i / w
                if (x in x0 until x1 && y in y0 until y1) inCenter[nLab]++
                if (x > 0 && m[i - 1] && lab[i - 1] == 0) { lab[i - 1] = nLab; stack[sp++] = i - 1 }
                if (x < w - 1 && m[i + 1] && lab[i + 1] == 0) { lab[i + 1] = nLab; stack[sp++] = i + 1 }
                if (y > 0 && m[i - w] && lab[i - w] == 0) { lab[i - w] = nLab; stack[sp++] = i - w }
                if (y < h - 1 && m[i + w] && lab[i + w] == 0) { lab[i + w] = nLab; stack[sp++] = i + w }
            }
        }
        var best = 0
        for (k in 1..min(nLab, inCenter.size - 1)) if (inCenter[k] > inCenter[best]) best = k
        if (best == 0 || areaOf[best] < 0.08 * w * h) { lastTouchesEdge = false; return null }
        // 줄마다 덩어리의 왼쪽·오른쪽 끝 → 볼록 껍질
        val pts = ArrayList<FloatArray>()
        var touches = false
        for (y in 0 until h) {
            var lo = -1; var hi = -1
            for (x in 0 until w) if (lab[y * w + x] == best) { if (lo < 0) lo = x; hi = x }
            if (lo < 0) continue
            if (y == 0 || y == h - 1 || lo == 0 || hi == w - 1) touches = true
            pts.add(floatArrayOf(lo + 0.5f, y + 0.5f)); if (hi != lo) pts.add(floatArrayOf(hi + 0.5f, y + 0.5f))
        }
        val hull = convexHull(pts)
        val q = bestQuad(hull) ?: return null
        lastTouchesEdge = touches
        return floatArrayOf(q[0] / w, q[1] / h, q[2] / w, q[3] / h, q[4] / w, q[5] / h, q[6] / w, q[7] / h)
    }

    private fun cross(o: FloatArray, a: FloatArray, b: FloatArray) = (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    /** 볼록 껍질(앤드루 단조 사슬) */
    fun convexHull(p0: List<FloatArray>): List<FloatArray> {
        val p = p0.sortedWith(compareBy({ it[0] }, { it[1] }))
        if (p.size < 3) return p
        val lo = ArrayList<FloatArray>(); val up = ArrayList<FloatArray>()
        for (q in p) { while (lo.size >= 2 && cross(lo[lo.size - 2], lo[lo.size - 1], q) <= 0) lo.removeAt(lo.size - 1); lo.add(q) }
        for (q in p.asReversed()) { while (up.size >= 2 && cross(up[up.size - 2], up[up.size - 1], q) <= 0) up.removeAt(up.size - 1); up.add(q) }
        lo.removeAt(lo.size - 1); up.removeAt(up.size - 1)
        return lo + up
    }

    /** 껍질 꼭짓점 넷으로 만든 가장 넓은 사각형. 순서: 화면에서 시계 방향, x+y가 가장 작은 점(왼쪽 위)부터 [x0,y0,…] */
    fun bestQuad(h0: List<FloatArray>): FloatArray? {
        var hull = h0
        if (hull.size < 4) return null
        if (hull.size > 40) hull = List(40) { hull[(it * (hull.size - 1) / 39.0).roundToInt()] }
        val n = hull.size
        fun area(q: Array<FloatArray>): Float {
            var s = 0f
            for (i in 0 until 4) { val a = q[i]; val b = q[(i + 1) % 4]; s += a[0] * b[1] - a[1] * b[0] }
            return abs(s) / 2
        }
        var best = -1f; var bq: Array<FloatArray>? = null
        // 대각선(i, k)을 고르고, 양쪽에서 대각선으로부터 가장 먼 점
        for (i in 0 until n) for (k in i + 2 until n) {
            val a = hull[i]; val c = hull[k]
            val nx = -(c[1] - a[1]); val ny = c[0] - a[0]
            var b: FloatArray? = null; var bd = -1f
            for (j in i + 1 until k) { val d = abs((hull[j][0] - a[0]) * nx + (hull[j][1] - a[1]) * ny); if (d > bd) { bd = d; b = hull[j] } }
            var e: FloatArray? = null; var ed = -1f
            for (j in (k + 1 until n) + (0 until i)) { val d = abs((hull[j][0] - a[0]) * nx + (hull[j][1] - a[1]) * ny); if (d > ed) { ed = d; e = hull[j] } }
            if (b == null || e == null) continue
            val q = arrayOf(a, b, c, e)
            val ar = area(q)
            if (ar > best) { best = ar; bq = q }
        }
        var q = bq ?: return null
        var s = 0f
        for (i in 0 until 4) { val a = q[i]; val b = q[(i + 1) % 4]; s += a[0] * b[1] - a[1] * b[0] }
        if (s < 0) q = q.reversedArray()
        val k0 = (0 until 4).minByOrNull { q[it][0] + q[it][1] }!!
        return FloatArray(8) { val p = q[(k0 + it / 2) % 4]; p[it % 2] }
    }
}

/** 미리보기 한 장을 작은 NV21(긴 변 약 side px)로 — 파이썬 정밀 찾기에 넘긴다 */
object SmallNv21 {
    fun make(img: ImageProxy, side: Int): Triple<ByteArray, Int, Int> {
        val W = img.width; val H = img.height
        val step = max(1, max(W, H) / side)
        var w = W / step; var h = H / step
        w -= w % 2; h -= h % 2
        val out = ByteArray(w * h * 3 / 2)
        val yPl = img.planes[0]; val uPl = img.planes[1]; val vPl = img.planes[2]
        val yb = yPl.buffer; val ub = uPl.buffer; val vb = vPl.buffer
        var o = 0
        for (y in 0 until h) { val r = y * step * yPl.rowStride; for (x in 0 until w) out[o++] = yb.get(r + x * step * yPl.pixelStride) }
        for (y in 0 until h / 2) {
            val sy = y * 2 * step / 2
            for (x in 0 until w / 2) {
                val sx = x * 2 * step / 2
                out[o++] = vb.get(sy * vPl.rowStride + sx * vPl.pixelStride)
                out[o++] = ub.get(sy * uPl.rowStride + sx * uPl.pixelStride)
            }
        }
        return Triple(out, w, h)
    }
}
