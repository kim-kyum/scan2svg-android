package io.github.kimkyum.scan2svg

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.pdf.PdfRenderer
import android.media.ExifInterface
import android.os.Handler
import android.os.Looper
import android.os.ParcelFileDescriptor
import android.view.GestureDetector
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import java.io.File
import java.util.concurrent.Executors
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * 한 쪽을 보여 주고 그 위에 필기하는 화면.
 *  - 두 손가락: 확대·축소·이동, 한 손가락: 이동, 손가락 두 번 톡: 맞춤 ↔ 2배
 *  - 펜(스타일러스): 필기. 펜이 닿아 있는 동안 손(손바닥) 터치는 무시한다.
 *  - S펜 옆 버튼을 누른 채 쓰거나 펜 뒤쪽(지우개 끝)으로 문지르면 지우개
 *  - 펜을 그은 끝에서 잠깐 멈추면 반듯한 도형으로 바뀐다
 */
@SuppressLint("ViewConstructor")
class PageView(ctx: Context) : View(ctx) {
    enum class Mode { VECTOR, SCAN, PHOTO }

    interface Callback {
        fun onInkChanged()
        fun onSelectionChanged(count: Int)
        /** 고르기 도구: 쪽 좌표 (x, y)를 톡 눌렀다 */
        fun onSelectTap(x: Float, y: Float) {}
        /** 고르기 도구: 펜(또는 길게 누른 손가락)으로 (x0,y0)에서 (x1,y1)까지 끌었다(글자 범위 고르기) */
        fun onSelectDrag(x0: Float, y0: Float, x1: Float, y1: Float, done: Boolean) {}
        /** 고르기 도구: 고른 것을 (dx, dy)만큼 끌어 옮겼다 */
        fun onSelectMoved(dx: Float, dy: Float) {}
        /** 고르기 도구: 쪽 좌표 (x, y)를 두 번 톡(글자면 그 문단을 바로 고치기) */
        fun onSelectDoubleTap(x: Float, y: Float) {}
    }

    /** 확대·이동이 바뀔 때(문단 고치기 칸이 쪽을 따라가게) */
    var onViewChanged: (() -> Unit)? = null

    /** 쪽 좌표의 상자 → 화면 좌표 */
    fun pageToView(r: RectF): RectF { val o = RectF(r); m.mapRect(o); return o }

    /** 쪽 좌표 1 = 화면 몇 px */
    fun viewScale(): Float = scale()

    // 고르기 도구: 고른 요소 표시(쪽 좌표)
    var marks: List<RectF> = emptyList()
        set(v) { field = v; markOffset[0] = 0f; markOffset[1] = 0f; invalidate() }
    var marksMovable = false
    private val markOffset = FloatArray(2)
    private var selDragging = false

    // 끌어 옮기기: 고른 것 왼쪽 위의 손잡이(✥)를 눌러야만 끈다. 끄는 동안 고른 자리의 그림(쪽 비트맵)을 잘라 손가락을 따라 그리고
    // 원래 자리는 종이색으로 비운다 → 놓기 전에 무엇이 어떻게 움직이는지 바로 보인다. 놓은 뒤에는 엔진이 새 쪽을 그릴 때까지 그대로 둔다.
    // 끌기를 시작할 때 그 자리의 '지금 보이는 그림'을 한 장 떠 두고(ghostBmp) 그것을 옮겨 그린다. 쪽 그림(base)이 끄는 도중에
    // 새로 와도(앞 옮기기의 저장이 끝남) 떠 둔 그림은 그대로라 글이 사라지지 않는다. 원래 자리들(covers)은 종이색으로 덮는다.
    // 1035부터: Editor가 '고른 요소의 픽셀만' 칠한 그림(maskProvider)을 주면 그 픽셀만 떠서 옮기고 그 픽셀만 비운다
    // (파란 상자 안에 걸친 다른 요소는 제자리에 그대로 보인다). 없으면 예전처럼 상자째.
    private class Cover(val r: RectF, val mask: Bitmap?)
    private val covers = mutableListOf<Cover>()   // 덮을 자리(쪽 좌표)
    var maskProvider: (() -> Pair<Bitmap, RectF>?)? = null
    private var ghostBmp: Bitmap? = null
    private val ghostSrc = RectF()                // 떠 둔 자리(쪽 좌표)
    private val ghostD = FloatArray(2)            // 옮긴 거리(쪽 좌표)
    private var ghostHold = false                 // 놓았고 새 그림을 기다리는 중
    private var ghostWaitRender = false
    private var ghostGen = 0
    private val dragBase = FloatArray(2)          // 끌기 시작 때의 markOffset(앞 옮기기가 아직 저장 중이면 0이 아니다)
    private var reloadedDuringDrag = false
    // 끌다 말았을 때 되돌릴 앞 상태
    private var prevCovers = 0
    private var prevBmp: Bitmap? = null
    private val prevSrc = RectF()
    private val prevD = FloatArray(2)

    fun isDragging() = selDragging
    private val handlePaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val handleLine = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND }

    /** 손잡이 가운데(화면 좌표). 고른 것이 없거나 옮길 수 없으면 null */
    private fun handleCenter(): FloatArray? {
        if (!marksMovable || marks.isEmpty() || tool != TOOL_SELECT) return null
        val u = RectF(marks[0]); for (r in marks) u.union(r)
        u.offset(markOffset[0], markOffset[1])
        m.mapRect(u)
        val off = Ui.dp(context, 20f)
        val x = (u.left - off).coerceIn(off, width - off)
        val y = (if (u.top - off > off) u.top - off else u.bottom + off).coerceIn(off, height - off)
        return floatArrayOf(x, y)
    }

    private fun clearGhost() {
        covers.clear(); ghostBmp = null; prevBmp = null
        ghostHold = false; ghostWaitRender = false; invalidate()
    }

    /** 지금 화면의 쪽 그림 중 r(쪽 좌표) 부분을 떠 온다. 화면 밖은 잘라 내고, 실제로 뜬 쪽 좌표 자리를 out에 */
    private fun snapshot(r: RectF, out: RectF, mask: Bitmap? = null): Bitmap? {
        val full = RectF(r); m.mapRect(full)
        val sr = RectF(full)
        if (!sr.intersect(0f, 0f, width.toFloat(), height.toFloat())) return null
        val w = sr.width().toInt(); val h = sr.height().toInt()
        if (w < 2 || h < 2) return null
        return try {
            val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
            val c = Canvas(bmp)
            c.translate(-sr.left, -sr.top)
            drawPageContent(c)
            if (mask != null) {   // 고른 요소의 픽셀만 남긴다
                val p = Paint(Paint.FILTER_BITMAP_FLAG).apply { xfermode = android.graphics.PorterDuffXfermode(android.graphics.PorterDuff.Mode.DST_IN) }
                c.drawBitmap(mask, null, full, p)
            }
            out.set(sr.left, sr.top, sr.left + w, sr.top + h); inv.mapRect(out)
            bmp
        } catch (e: Throwable) { null }
    }

    /** 끌다 말았다(조금만 움직임·두 손가락): 끌기 전 모습으로 */
    private fun cancelDrag() {
        selDragging = false
        markOffset[0] = dragBase[0]; markOffset[1] = dragBase[1]
        while (covers.size > prevCovers) covers.removeAt(covers.size - 1)
        ghostBmp = prevBmp; ghostSrc.set(prevSrc); ghostD[0] = prevD[0]; ghostD[1] = prevD[1]
        prevBmp = null
        ghostHold = ghostBmp != null || covers.isNotEmpty()
        // 끄는 동안 앞 옮기기의 새 쪽 그림이 이미 왔다면 떠 둔 그림은 더 필요 없다
        if (reloadedDuringDrag) clearGhost()
        reloadedDuringDrag = false
        invalidate()
        callback?.onSelectMoved(0f, 0f)   // 미뤄 둔 다시 고르기를 하게
    }

    private fun needsTile(): Boolean {
        val b = base ?: return false
        return vectorView() && width > 0 && scale() * viewW > b.width * 1.15f
    }
    private var selPending = false
    private var selExtending = false
    private var selDown = FloatArray(2)
    private var selDownScreen = FloatArray(2)
    private var selDownTime = 0L
    private val markFill = Paint().apply { color = 0x333B82F6 }

    var callback: Callback? = null

    // 쪽
    private var pdfFile: File? = null
    private var scanFile: File? = null
    private var photoFile: File? = null
    var mode = Mode.VECTOR
        private set
    private var pageW = 1000f
    private var pageH = 1414f
    private var base: Bitmap? = null
    private var baseRect = RectF()
    private var loadToken = 0

    // 확대 영역의 선명한 그림(재구성 보기에서만)
    private var tile: Bitmap? = null
    private var tileMatrix: Matrix? = null
    private var renderer: PdfRenderer? = null
    private var rendererFd: ParcelFileDescriptor? = null
    private val renderPool = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())

    // 보기 변환: 쪽 좌표 → 화면
    private val m = Matrix()
    private val inv = Matrix()
    private var fitted = false

    // 필기
    var strokes: MutableList<Stroke> = mutableListOf()
        private set
    private val undoStack = ArrayDeque<List<Stroke>>()
    private val redoStack = ArrayDeque<List<Stroke>>()
    var tool = TOOL_PEN
        set(v) { field = v; clearSelection(); invalidate() }
    var penColor = Color.BLACK
    var penWidth = 3f          // 쪽 좌표(픽셀) 단위
    var hlColor = 0xFFFFD400.toInt()
    var hlWidth = 28f
    var fingerDraws = false
    var inkEnabled = true

    private var cur: FloatArray? = null
    private var curN = 0
    private var curTool = TOOL_PEN
    private var snapped: Stroke? = null
    private var erasing = false
    private var eraseBefore: List<Stroke>? = null
    private var lasso: FloatArray? = null
    private var lassoN = 0
    private var selection: Set<Int> = emptySet()
    private var moving = false
    private var moveFrom = FloatArray(2)
    private var moveD = FloatArray(2)
    private var stylusDown = false
    private var lastStylus = 0L

    private val paperPaint = Paint().apply { color = Color.WHITE }
    private val coverPaint = Paint(Paint.FILTER_BITMAP_FLAG).apply { color = Color.WHITE }   // ALPHA_8 그림을 종이색으로
    private val shadowPaint = Paint().apply { color = 0x33000000 }
    private val bmpPaint = Paint(Paint.FILTER_BITMAP_FLAG or Paint.ANTI_ALIAS_FLAG)
    private val lassoPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE; color = 0xFF3B82F6.toInt(); strokeWidth = 2f
        pathEffect = android.graphics.DashPathEffect(floatArrayOf(10f, 8f), 0f)
    }
    private val selPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE; color = 0xFF3B82F6.toInt(); strokeWidth = 2f
    }
    private val eraserPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE; color = 0x88666666.toInt(); strokeWidth = 2f
    }
    private var eraserAt: FloatArray? = null

    // ───────────── 쪽 불러오기 ─────────────

    /** 쪽을 바꾼다. 그림은 백그라운드에서 읽는다. */
    // 불러온 PDF 쪽: 스캔 보기에서 그림 대신 원본 PDF의 그 쪽을 그대로(확대해도 선명하게) 그린다
    private var srcPdf: File? = null
    private var srcIndex = 0
    /** 노트 쪽의 속지 무늬: "", plain, lined, grid, dot */
    var paper = ""
        set(v) { field = v; invalidate() }

    fun setPage(pdf: File?, scan: File?, photo: File?, w: Int, h: Int, mode: Mode, ink: MutableList<Stroke>,
                source: File? = null, sourceIndex: Int = 0, paperKind: String = "") {
        pdfFile = pdf; scanFile = scan; photoFile = photo
        srcPdf = source?.takeIf { it.exists() }; srcIndex = sourceIndex; paper = paperKind
        if (w > 0 && h > 0) { pageW = w.toFloat(); pageH = h.toFloat() }
        strokes = ink
        undoStack.clear(); redoStack.clear()
        clearSelection()
        selDragging = false; clearGhost()
        fitted = false
        setMode(mode, force = true)
    }

    /** 같은 쪽의 파일이 바뀌었을 때(편집 뒤) 다시 읽는다. 확대 상태는 그대로 둔다. */
    fun reload() {
        keepView = true
        if (selDragging) reloadedDuringDrag = true   // 끄는 중: 떠 둔 그림은 그대로, 놓은 뒤의 저장이 끝날 때 지운다
        else if (ghostHold) ghostWaitRender = true   // 옮긴 그림은 새 쪽 그림이 올 때까지
        setMode(mode, force = true)
    }

    private var keepView = false

    fun setMode(md: Mode, force: Boolean = false) {
        if (md == mode && !force) return
        val pageChanged = force
        mode = md
        val token = ++loadToken
        tile = null; tileMatrix = null
        val pdf = pdfFile; val scan = scanFile; val photo = photoFile
        val src = srcPdf; val si = srcIndex
        val vw = max(width, 800)
        bg {
            if (pageChanged) closeRenderer()
            var bmp: Bitmap? = null
            var w = pageW
            var h = pageH
            try {
                val vecFile = if (md == Mode.VECTOR) pdf else if (md == Mode.SCAN) src else null
                val vecIndex = if (md == Mode.VECTOR) 0 else si
                when {
                    md != Mode.PHOTO && vecFile != null && vecFile.exists() -> {
                        val r = openRenderer(vecFile)
                        r?.openPage(vecIndex.coerceIn(0, r.pageCount - 1))?.use { pg ->
                            val bw = min(2000, max(1200, (vw * 1.5f).toInt()))
                            val bh = (bw.toFloat() * pg.height / pg.width).toInt()
                            bmp = Bitmap.createBitmap(bw, bh, Bitmap.Config.ARGB_8888).also {
                                it.eraseColor(Color.WHITE)
                                pg.render(it, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                            }
                        }
                    }
                    md == Mode.VECTOR -> {}
                    md == Mode.SCAN -> if (scan != null && scan.exists()) bmp = decode(scan, 3000)
                    md == Mode.PHOTO -> if (photo != null && photo.exists()) {
                        bmp = decode(photo, 3000)?.let { rotateByExif(photo, it) }
                        bmp?.let { w = it.width.toFloat(); h = it.height.toFloat() }
                    }
                }
            } catch (e: Throwable) {
                android.util.Log.w(Pipeline.TAG, "page load failed", e)
            }
            main.post {
                if (token != loadToken) { bmp?.recycle(); return@post }
                val old = base
                base = bmp
                if (old != null && old !== bmp) old.recycle()
                // 확대 타일을 그릴 보기면 타일이 올 때 지운다(아니면 타일은 오지 않으므로 지금)
                if (ghostWaitRender && !needsTile()) clearGhost()
                if (md == Mode.PHOTO) {
                    viewW = w; viewH = h
                } else {
                    viewW = pageW; viewH = pageH
                }
                baseRect.set(0f, 0f, viewW, viewH)
                if (keepView) keepView = false
                else if (!fitted || md == Mode.PHOTO || pageChanged) fit()
                scheduleTile()
                invalidate()
            }
        }
        invalidate()
    }

    // 현재 보기의 좌표 크기(사진 보기에서는 사진 크기, 그 밖에는 쪽 크기)
    private var viewW = pageW
    private var viewH = pageH

    private fun decode(f: File, maxSide: Int): Bitmap? {
        val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(f.absolutePath, o)
        var s = 1
        while (max(o.outWidth, o.outHeight) / s > maxSide) s *= 2
        return BitmapFactory.decodeFile(f.absolutePath, BitmapFactory.Options().apply { inSampleSize = s })
    }

    private fun rotateByExif(f: File, b: Bitmap): Bitmap {
        val deg = try {
            when (ExifInterface(f.absolutePath).getAttributeInt(ExifInterface.TAG_ORIENTATION, 1)) {
                ExifInterface.ORIENTATION_ROTATE_90 -> 90f
                ExifInterface.ORIENTATION_ROTATE_180 -> 180f
                ExifInterface.ORIENTATION_ROTATE_270 -> 270f
                else -> 0f
            }
        } catch (e: Exception) { 0f }
        if (deg == 0f) return b
        val r = Bitmap.createBitmap(b, 0, 0, b.width, b.height, Matrix().apply { postRotate(deg) }, true)
        if (r !== b) b.recycle()
        return r
    }

    private var rendererFile: File? = null
    private var tileIndex = 0

    private fun openRenderer(f: File): PdfRenderer? {
        if (renderer != null && rendererFile == f) return renderer
        closeRenderer()
        return try {
            val fd = ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY)
            rendererFd = fd
            rendererFile = f
            PdfRenderer(fd).also { renderer = it }
        } catch (e: Exception) {
            null
        }
    }

    private fun closeRenderer() {
        try { renderer?.close() } catch (e: Exception) {}
        try { rendererFd?.close() } catch (e: Exception) {}
        renderer = null; rendererFd = null; rendererFile = null
    }

    /** 확대 타일을 PDF로 다시 그릴 수 있는 보기인가(재구성 보기, 또는 불러온 PDF의 스캔 보기) */
    private fun vectorView() = mode == Mode.VECTOR || (mode == Mode.SCAN && srcPdf != null)

    fun release() {
        loadToken++
        released = true
        main.removeCallbacks(tileRunnable)
        bg { closeRenderer() }
        renderPool.shutdown()
    }

    // 화면을 닫은 뒤(release) 늦게 도착한 그리기 요청이 앱을 멈추지 않게
    @Volatile private var released = false
    private fun bg(work: () -> Unit) {
        if (released && renderPool.isShutdown) return
        try {
            renderPool.execute(work)
        } catch (e: java.util.concurrent.RejectedExecutionException) {
        }
    }

    // ───────────── 확대·이동 ─────────────

    fun fit() {
        if (width == 0 || height == 0) return
        val s = min(width / viewW, height / viewH) * 0.98f
        m.reset()
        m.postScale(s, s)
        m.postTranslate((width - viewW * s) / 2, max(0f, (height - viewH * s) / 2))
        fitted = true
        afterMove()
    }

    override fun onSizeChanged(w: Int, h: Int, ow: Int, oh: Int) {
        super.onSizeChanged(w, h, ow, oh)
        // 고르기 막대 같은 것이 위에 나타나 화면 높이만 조금 바뀐 때는 확대 상태를 그대로 둔다
        // (전에는 늘 '맞춤'으로 돌아가서, 글자를 누를 때마다 쪽 전체 보기로 튀었다)
        val wasFit = ow == 0 || oh == 0 || !fitted ||
            abs(scale() - min(ow / viewW, oh / viewH) * 0.98f) < 0.02f * scale()
        if (wasFit) { fit(); return }
        // 화면 가운데에 있던 쪽의 점이 계속 가운데에 오도록 옮긴다
        m.postTranslate((w - ow) / 2f, (h - oh) / 2f)
        clampPan()
        afterMove()
    }

    private fun scale(): Float {
        val v = FloatArray(9)
        m.getValues(v)
        return v[Matrix.MSCALE_X]
    }

    private fun afterMove() {
        m.invert(inv)
        tile = null
        scheduleTile()
        invalidate()
        onViewChanged?.invoke()
    }

    private val tileRunnable = Runnable { renderTile() }
    private fun scheduleTile() {
        main.removeCallbacks(tileRunnable)
        if (vectorView()) main.postDelayed(tileRunnable, 220)
    }

    /** 확대했을 때 보이는 영역만 화면 해상도로 다시 그린다. */
    private fun renderTile() {
        val b = base ?: return
        val s = scale()
        if (s * viewW <= b.width * 1.15f || width == 0 || height == 0) return
        val mm = Matrix(m)
        val token = loadToken
        val w = width; val h = height
        val pw = pageW
        val idx = if (mode == Mode.VECTOR) 0 else srcIndex
        bg {
            val r = renderer ?: return@bg
            try {
                r.openPage(idx.coerceIn(0, r.pageCount - 1)).use { pg ->
                    val k = pw / pg.width  // PDF 포인트 → 쪽 좌표
                    val t = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
                    t.eraseColor(Color.TRANSPARENT)
                    val pm = Matrix()
                    pm.postScale(k, k)
                    pm.postConcat(mm)
                    // 쪽 밖은 흰색으로 칠하지 않도록, 흰 바탕은 onDraw의 종이가 맡는다
                    pg.render(t, null, pm, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                    main.post {
                        if (token == loadToken && mm == m) {
                            tile = t; tileMatrix = mm
                            if (ghostWaitRender) clearGhost()
                            invalidate()
                        } else t.recycle()
                    }
                }
            } catch (e: Throwable) {
                android.util.Log.w(Pipeline.TAG, "tile failed", e)
            }
        }
    }

    private val scaleDet = ScaleGestureDetector(ctx, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScale(d: ScaleGestureDetector): Boolean {
            val s = scale()
            val f = (s * d.scaleFactor).coerceIn(fitScale() * 0.5f, fitScale() * 12f) / s
            m.postScale(f, f, d.focusX, d.focusY)
            afterMove()
            return true
        }
    })

    private fun fitScale() = if (width == 0) 1f else min(width / viewW, height / viewH)

    private val gestureDet = GestureDetector(ctx, object : GestureDetector.SimpleOnGestureListener() {
        override fun onDoubleTap(e: MotionEvent): Boolean {
            // 고르기 도구에서는 톡톡 눌러 고르는 일이 잦다: 두 번 톡으로 쪽 전체 보기로 바뀌지 않게(두 번 톡은 selectTouch가 직접 잡는다)
            if (tool == TOOL_SELECT) return false
            if (scale() > fitScale() * 1.3f) fit() else {
                m.postScale(2.2f, 2.2f, e.x, e.y); afterMove()
            }
            return true
        }
    })

    private var panX = 0f
    private var panY = 0f
    private var panPointers = 0

    // ───────────── 터치 ─────────────

    override fun onGenericMotionEvent(e: MotionEvent): Boolean {
        if (e.getToolType(0) == MotionEvent.TOOL_TYPE_STYLUS || e.getToolType(0) == MotionEvent.TOOL_TYPE_ERASER) {
            lastStylus = System.currentTimeMillis()  // 펜이 화면 위에 떠 있으면 손바닥 터치를 무시하기 위해
            if (e.actionMasked == MotionEvent.ACTION_HOVER_MOVE && (tool == TOOL_ERASER || isEraserEvent(e))) {
                eraserAt = toPage(e.x, e.y); invalidate()
            } else if (e.actionMasked == MotionEvent.ACTION_HOVER_EXIT) {
                eraserAt = null; invalidate()
            }
        }
        return super.onGenericMotionEvent(e)
    }

    private fun isEraserEvent(e: MotionEvent) =
        e.getToolType(0) == MotionEvent.TOOL_TYPE_ERASER || (e.buttonState and MotionEvent.BUTTON_STYLUS_PRIMARY) != 0

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(e: MotionEvent): Boolean {
        val stylus = e.getToolType(0) == MotionEvent.TOOL_TYPE_STYLUS || e.getToolType(0) == MotionEvent.TOOL_TYPE_ERASER
        val draws = inkEnabled && mode != Mode.PHOTO && (stylus || (fingerDraws && e.pointerCount == 1 && panPointers == 0))
        if (stylus) {
            lastStylus = System.currentTimeMillis()
            stylusDown = e.actionMasked != MotionEvent.ACTION_UP && e.actionMasked != MotionEvent.ACTION_CANCEL
        } else if (stylusDown || System.currentTimeMillis() - lastStylus < 400) {
            return true  // 펜을 쓰는 중의 손바닥
        }
        if (tool == TOOL_SELECT && mode != Mode.PHOTO) return selectTouch(e, stylus)
        if (draws && (cur != null || erasing || lasso != null || moving || e.actionMasked == MotionEvent.ACTION_DOWN)) {
            if (e.pointerCount > 1 && !stylus) { cancelDrawing(); return gesture(e) }
            draw(e, stylus)
            return true
        }
        return gesture(e)
    }

    private var lastTapUp = 0L
    private val lastTapXY = FloatArray(2)
    private var selDoubleDown = false
    private fun markTapUp(e: MotionEvent) { lastTapUp = System.currentTimeMillis(); lastTapXY[0] = e.x; lastTapXY[1] = e.y }

    private fun selectTouch(e: MotionEvent, stylus: Boolean): Boolean {
        if (e.pointerCount > 1) {
            selPending = false; selExtending = false
            if (selDragging) cancelDrag()
            return gesture(e)
        }
        val p = toPage(e.x, e.y)
        if (selDoubleDown) {   // 두 번 톡의 두 번째 누름: 뗄 때까지 다른 일은 하지 않는다
            if (e.actionMasked == MotionEvent.ACTION_UP || e.actionMasked == MotionEvent.ACTION_CANCEL) selDoubleDown = false
            return true
        }
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                val now = System.currentTimeMillis()
                if (now - lastTapUp < 320 && hypot(e.x - lastTapXY[0], e.y - lastTapXY[1]) < Ui.dp(context, 28f)) {
                    lastTapUp = 0L; selDoubleDown = true
                    callback?.onSelectDoubleTap(p[0], p[1])
                    return true
                }
                selDown = p; selDownScreen = floatArrayOf(e.x, e.y); selDownTime = now
                val hc = handleCenter()
                if (hc != null && hypot(e.x - hc[0], e.y - hc[1]) < Ui.dp(context, 30f)) {
                    // 손잡이를 눌렀을 때만 끌기(고른 것 안을 눌러도 옮겨지지 않는다)
                    // 앞 옮기기가 아직 저장 중이면 고른 표시는 markOffset만큼 옮겨진 채다 → 거기서 이어서 끈다
                    dragBase[0] = markOffset[0]; dragBase[1] = markOffset[1]
                    val mk = try { maskProvider?.invoke() } catch (_: Throwable) { null }
                    val r = mk?.second?.let { RectF(it) } ?: RectF(marks[0]).also { u -> for (q in marks) u.union(q); u.inset(-3f, -3f) }
                    r.offset(markOffset[0], markOffset[1])
                    prevCovers = covers.size; prevBmp = ghostBmp; prevSrc.set(ghostSrc); prevD[0] = ghostD[0]; prevD[1] = ghostD[1]
                    val src = RectF()
                    val snap = snapshot(r, src, mk?.first)   // 앞 옮기기의 떠 둔 그림까지 포함해 지금 보이는 그대로
                    if (snap != null) {
                        covers.add(if (mk != null) Cover(RectF(r), mk.first) else Cover(RectF(src), null))
                        ghostBmp = snap; ghostSrc.set(src)
                    }
                    ghostD[0] = 0f; ghostD[1] = 0f
                    ghostHold = false; ghostWaitRender = false; reloadedDuringDrag = false
                    selDragging = true
                    invalidate()
                } else {
                    selPending = true
                    gesture(e)
                }
            }
            MotionEvent.ACTION_MOVE -> when {
                selDragging -> {
                    ghostD[0] = p[0] - selDown[0]; ghostD[1] = p[1] - selDown[1]
                    markOffset[0] = dragBase[0] + ghostD[0]; markOffset[1] = dragBase[1] + ghostD[1]
                    invalidate()
                }
                selExtending -> callback?.onSelectDrag(selDown[0], selDown[1], p[0], p[1], false)
                selPending -> {
                    val moved = hypot(e.x - selDownScreen[0], e.y - selDownScreen[1]) > Ui.dp(context, 8f)
                    if (moved) {
                        if (stylus || System.currentTimeMillis() - selDownTime > 450) {
                            selExtending = true; selPending = false
                            callback?.onSelectDrag(selDown[0], selDown[1], p[0], p[1], false)
                        } else {
                            selPending = false
                            gesture(e)
                        }
                    }
                }
                else -> gesture(e)
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                val up = e.actionMasked == MotionEvent.ACTION_UP
                when {
                    selDragging -> {
                        val dx = ghostD[0]; val dy = ghostD[1]
                        if (up && hypot(dx, dy) * scale() > Ui.dp(context, 4f)) {
                            selDragging = false
                            prevBmp = null
                            ghostHold = true   // 엔진이 옮긴 쪽을 다시 그릴 때까지 옮긴 그림을 그대로 보여 준다
                            val gen = ++ghostGen   // 저장이 아주 늦거나 실패해도 언젠가는 걷는다
                            postDelayed({ if (gen == ghostGen && ghostHold && !selDragging) clearGhost() }, 30000)
                            callback?.onSelectMoved(dx, dy)
                        } else cancelDrag()
                    }
                    selExtending -> {
                        selExtending = false
                        if (up) callback?.onSelectDrag(selDown[0], selDown[1], p[0], p[1], true)
                    }
                    selPending -> {
                        selPending = false
                        gesture(e)
                        if (up) { callback?.onSelectTap(p[0], p[1]); markTapUp(e) }
                    }
                    else -> gesture(e)
                }
            }
            else -> gesture(e)
        }
        return true
    }

    private fun gesture(e: MotionEvent): Boolean {
        scaleDet.onTouchEvent(e)
        gestureDet.onTouchEvent(e)
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN, MotionEvent.ACTION_POINTER_DOWN, MotionEvent.ACTION_POINTER_UP -> {
                val skip = if (e.actionMasked == MotionEvent.ACTION_POINTER_UP) e.actionIndex else -1
                var sx = 0f; var sy = 0f; var c = 0
                for (i in 0 until e.pointerCount) if (i != skip) { sx += e.getX(i); sy += e.getY(i); c++ }
                panX = sx / max(1, c); panY = sy / max(1, c); panPointers = c
            }
            MotionEvent.ACTION_MOVE -> {
                var sx = 0f; var sy = 0f
                for (i in 0 until e.pointerCount) { sx += e.getX(i); sy += e.getY(i) }
                sx /= e.pointerCount; sy /= e.pointerCount
                if (!scaleDet.isInProgress || e.pointerCount > 1) {
                    m.postTranslate(sx - panX, sy - panY)
                    clampPan()
                    afterMove()
                }
                panX = sx; panY = sy
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> panPointers = 0
        }
        return true
    }

    private fun clampPan() {
        val r = RectF(0f, 0f, viewW, viewH)
        m.mapRect(r)
        var dx = 0f; var dy = 0f
        val mx = width * 0.5f; val my = height * 0.5f
        if (r.right < mx) dx = mx - r.right
        if (r.left > width - mx) dx = width - mx - r.left
        if (r.bottom < my) dy = my - r.bottom
        if (r.top > height - my) dy = height - my - r.top
        m.postTranslate(dx, dy)
    }

    private fun toPage(x: Float, y: Float): FloatArray {
        val p = floatArrayOf(x, y)
        inv.mapPoints(p)
        return p
    }

    private val snapRunnable = Runnable { trySnap() }
    private var holdX = 0f
    private var holdY = 0f

    private fun draw(e: MotionEvent, stylus: Boolean) {
        val effTool = when {
            stylus && isEraserEvent(e) -> TOOL_ERASER
            else -> tool
        }
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                when (effTool) {
                    TOOL_ERASER -> {
                        erasing = true
                        eraseBefore = strokes.toList()
                        eraseAt(e.x, e.y)
                    }
                    TOOL_LASSO -> {
                        val p = toPage(e.x, e.y)
                        val b = selectionBounds()
                        if (b != null && b.contains(p[0], p[1])) {
                            moving = true; moveFrom = p; moveD = floatArrayOf(0f, 0f)
                        } else {
                            clearSelection()
                            lasso = FloatArray(512); lassoN = 0
                            addLasso(p)
                        }
                    }
                    else -> {
                        clearSelection()
                        curTool = effTool
                        cur = FloatArray(768); curN = 0; snapped = null
                        addPoint(e.x, e.y, pressure(e, stylus))
                        holdX = e.x; holdY = e.y
                        main.postDelayed(snapRunnable, SNAP_MS)
                    }
                }
            }
            MotionEvent.ACTION_MOVE -> {
                if (erasing) {
                    for (h in 0 until e.historySize) eraseAt(e.getHistoricalX(h), e.getHistoricalY(h))
                    eraseAt(e.x, e.y)
                } else if (moving) {
                    val p = toPage(e.x, e.y)
                    moveD = floatArrayOf(p[0] - moveFrom[0], p[1] - moveFrom[1])
                    invalidate()
                } else if (lasso != null) {
                    for (h in 0 until e.historySize) addLasso(toPage(e.getHistoricalX(h), e.getHistoricalY(h)))
                    addLasso(toPage(e.x, e.y))
                    invalidate()
                } else if (cur != null && snapped == null) {
                    for (h in 0 until e.historySize) {
                        addPoint(e.getHistoricalX(h), e.getHistoricalY(h),
                            if (stylus) e.getHistoricalPressure(h) else FINGER_PRESSURE)
                    }
                    addPoint(e.x, e.y, pressure(e, stylus))
                    if (hypot(e.x - holdX, e.y - holdY) > HOLD_SLOP) {
                        holdX = e.x; holdY = e.y
                        main.removeCallbacks(snapRunnable)
                        main.postDelayed(snapRunnable, SNAP_MS)
                    }
                    invalidate()
                }
            }
            MotionEvent.ACTION_UP -> {
                main.removeCallbacks(snapRunnable)
                when {
                    erasing -> {
                        erasing = false
                        val before = eraseBefore
                        eraseBefore = null
                        if (before != null && (before.size != strokes.size || before.indices.any { before[it] !== strokes[it] })) pushUndo(before)
                    }
                    moving -> {
                        moving = false
                        if (abs(moveD[0]) + abs(moveD[1]) > 0.5f) {
                            val before = strokes.toList()
                            for (i in selection) strokes[i] = strokes[i].moved(moveD[0], moveD[1])
                            pushUndo(before)
                        }
                        moveD = floatArrayOf(0f, 0f)
                    }
                    lasso != null -> {
                        val poly = lasso!!.copyOf(lassoN * 2)
                        lasso = null
                        selection = Ink.lassoSelect(strokes, poly)
                        callback?.onSelectionChanged(selection.size)
                    }
                    cur != null -> commitStroke()
                }
                invalidate()
            }
            MotionEvent.ACTION_CANCEL -> cancelDrawing()
        }
    }

    private fun pressure(e: MotionEvent, stylus: Boolean) = if (stylus) e.pressure else FINGER_PRESSURE

    private fun addPoint(x: Float, y: Float, p: Float) {
        var a = cur ?: return
        val q = toPage(x, y)
        if (curN > 0) {
            val dx = q[0] - a[3 * curN - 3]
            val dy = q[1] - a[3 * curN - 2]
            if (dx * dx + dy * dy < 0.04f) return
        }
        if (3 * curN + 3 > a.size) { a = a.copyOf(a.size * 2); cur = a }
        a[3 * curN] = q[0]; a[3 * curN + 1] = q[1]; a[3 * curN + 2] = p.coerceIn(0f, 1f)
        curN++
    }

    private fun addLasso(p: FloatArray) {
        var a = lasso ?: return
        if (2 * lassoN + 2 > a.size) { a = a.copyOf(a.size * 2); lasso = a }
        a[2 * lassoN] = p[0]; a[2 * lassoN + 1] = p[1]; lassoN++
    }

    private fun currentStroke(): Stroke? {
        val a = cur ?: return null
        if (curN == 0) return null
        return if (curTool == TOOL_HL) Stroke(Stroke.TOOL_HL, hlColor, hlWidth, a.copyOf(curN * 3), 0.4f)
        else Stroke(Stroke.TOOL_PEN, penColor, penWidth, a.copyOf(curN * 3))
    }

    private fun trySnap() {
        val s = currentStroke() ?: return
        val r = Ink.recognize(s) ?: return
        snapped = r
        performHapticFeedback(android.view.HapticFeedbackConstants.LONG_PRESS)
        invalidate()
    }

    private fun commitStroke() {
        val s = snapped ?: currentStroke()
        cur = null; curN = 0; snapped = null
        if (s == null) return
        val before = strokes.toList()
        strokes.add(s)
        pushUndo(before)
    }

    private fun cancelDrawing() {
        main.removeCallbacks(snapRunnable)
        cur = null; curN = 0; snapped = null
        if (erasing) {
            eraseBefore?.let { strokes = it.toMutableList() }
            erasing = false; eraseBefore = null
        }
        lasso = null; moving = false
        invalidate()
    }

    private fun eraseAt(x: Float, y: Float) {
        val p = toPage(x, y)
        eraserAt = p
        val r = ERASER_PX / scale()
        var changed = false
        if (partialErase) {
            val next = mutableListOf<Stroke>()
            for (s in strokes) {
                if (Ink.hits(s, p[0], p[1], r)) { next += splitStroke(s, p[0], p[1], r); changed = true } else next += s
            }
            if (changed) { strokes.clear(); strokes.addAll(next) }
        } else {
            val it = strokes.iterator()
            while (it.hasNext()) if (Ink.hits(it.next(), p[0], p[1], r)) { it.remove(); changed = true }
        }
        if (changed) callback?.onInkChanged()
        invalidate()
    }

    // ───────────── 되돌리기·선택 ─────────────

    private fun pushUndo(before: List<Stroke>) {
        undoStack.addLast(before)
        if (undoStack.size > 200) undoStack.removeFirst()
        redoStack.clear()
        callback?.onInkChanged()
    }

    fun canUndo() = undoStack.isNotEmpty()
    fun canRedo() = redoStack.isNotEmpty()

    fun undo() {
        val prev = undoStack.removeLastOrNull() ?: return
        redoStack.addLast(strokes.toList())
        strokes = prev.toMutableList()
        clearSelection()
        callback?.onInkChanged()
        invalidate()
    }

    fun redo() {
        val next = redoStack.removeLastOrNull() ?: return
        undoStack.addLast(strokes.toList())
        strokes = next.toMutableList()
        clearSelection()
        callback?.onInkChanged()
        invalidate()
    }

    /** 필기 전체를 바꾼다(되돌리기 가능). */
    fun replaceAll(list: List<Stroke>) {
        val before = strokes.toList()
        strokes = list.toMutableList()
        selection = emptySet()
        callback?.onSelectionChanged(0)
        pushUndo(before)
        invalidate()
    }

    fun clearSelection() {
        if (selection.isNotEmpty()) {
            selection = emptySet()
            callback?.onSelectionChanged(0)
        }
        invalidate()
    }

    fun deleteSelection() {
        if (selection.isEmpty()) return
        val before = strokes.toList()
        strokes = strokes.filterIndexed { i, _ -> i !in selection }.toMutableList()
        selection = emptySet()
        pushUndo(before)
        callback?.onSelectionChanged(0)
        invalidate()
    }

    fun duplicateSelection() {
        if (selection.isEmpty()) return
        val before = strokes.toList()
        val start = strokes.size
        for (i in selection.sorted()) strokes.add(strokes[i].moved(24f, 24f))
        selection = (start until strokes.size).toSet()
        pushUndo(before)
        callback?.onSelectionChanged(selection.size)
        invalidate()
    }

    fun scaleSelection(f: Float) {
        val b = selectionBounds() ?: return
        val before = strokes.toList()
        for (i in selection) strokes[i] = strokes[i].scaled(b.centerX(), b.centerY(), f)
        pushUndo(before)
        invalidate()
    }

    fun recolorSelection(color: Int) {
        if (selection.isEmpty()) return
        val before = strokes.toList()
        for (i in selection) {
            val s = strokes[i]
            strokes[i] = Stroke(s.tool, color, s.width, s.pts, s.alpha)
        }
        pushUndo(before)
        invalidate()
    }

    private fun selectionBounds(): RectF? {
        if (selection.isEmpty()) return null
        val r = RectF()
        var first = true
        for (i in selection) {
            if (i >= strokes.size) continue
            if (first) { r.set(strokes[i].bounds); first = false } else r.union(strokes[i].bounds)
        }
        if (first) return null
        r.inset(-8f, -8f)
        return r
    }

    // ───────────── 그리기 ─────────────

    /** 쪽 그림(종이·쪽 비트맵·확대 타일·옮기는 그림)을 화면 좌표로. 끌기 시작 때 그 자리를 떠 올 때도 쓴다 */
    private fun drawPageContent(c: Canvas) {
        val vr = RectF(0f, 0f, viewW, viewH)
        m.mapRect(vr)
        c.drawRect(vr, paperPaint)
        val b = base
        if (b != null && !b.isRecycled) c.drawBitmap(b, null, vr, bmpPaint)
        val t = tile
        if (t != null && tileMatrix == m && !t.isRecycled) {
            c.save(); c.clipRect(vr); c.drawBitmap(t, 0f, 0f, null); c.restore()
        }
        if (mode == Mode.PHOTO || (covers.isEmpty() && ghostBmp == null)) return
        c.save(); c.clipRect(vr)
        for (cv in covers) {   // 원래 자리들을 비우고(고른 요소의 픽셀만, 또는 상자째)
            val r = RectF(cv.r); m.mapRect(r)
            val mk = cv.mask
            if (mk != null && !mk.isRecycled) c.drawBitmap(mk, null, r, coverPaint) else c.drawRect(r, paperPaint)
        }
        ghostBmp?.let { g ->
            if (!g.isRecycled) {
                val d = RectF(ghostSrc); d.offset(ghostD[0], ghostD[1]); m.mapRect(d)   // 떠 둔 그림을 옮긴 곳에
                c.drawBitmap(g, null, d, bmpPaint)
            }
        }
        c.restore()
    }

    override fun onDraw(c: Canvas) {
        c.drawColor(0xFFD9CEB8.toInt())   // 쪽 둘레: 책상 같은 진한 베이지(Ui 색과 맞춤)
        val page = RectF(0f, 0f, viewW, viewH)
        val vr = RectF(page)
        m.mapRect(vr)
        c.drawRect(vr.left + 4, vr.top + 6, vr.right + 4, vr.bottom + 6, shadowPaint)
        drawPageContent(c)
        if (mode == Mode.PHOTO) return

        c.save()
        c.concat(m)
        c.clipRect(page)
        if (paper.isNotEmpty() && paper != "plain") drawPaper(c)
        if (marks.isNotEmpty()) {
            selPaint.strokeWidth = 2f / scale()
            for (r0 in marks) {
                val r = RectF(r0)
                r.offset(markOffset[0], markOffset[1])
                c.drawRect(r, markFill)
                c.drawRect(r, selPaint)
            }
        }
        val sel = selection
        for ((i, s) in strokes.withIndex()) {
            if (moving && i in sel) {
                c.save(); c.translate(moveD[0], moveD[1]); Ink.draw(c, s); c.restore()
            } else Ink.draw(c, s)
        }
        (snapped ?: currentStroke())?.let { Ink.draw(c, it) }
        lasso?.let {
            if (lassoN > 1) {
                val p = Path()
                p.moveTo(it[0], it[1])
                for (k in 1 until lassoN) p.lineTo(it[2 * k], it[2 * k + 1])
                lassoPaint.strokeWidth = 2f / scale()
                c.drawPath(p, lassoPaint)
            }
        }
        selectionBounds()?.let {
            val r = RectF(it)
            if (moving) r.offset(moveD[0], moveD[1])
            selPaint.strokeWidth = 2f / scale()
            c.drawRect(r, selPaint)
        }
        eraserAt?.let {
            if (tool == TOOL_ERASER || erasing) {
                eraserPaint.strokeWidth = 1.5f / scale()
                c.drawCircle(it[0], it[1], ERASER_PX / scale(), eraserPaint)
            }
        }
        c.restore()
        // 옮기기 손잡이(✥): 이것을 눌러 끌어야 옮겨진다
        handleCenter()?.let { (hx, hy) ->
            val r = Ui.dp(context, 17f)
            handlePaint.color = Ui.ACCENT
            c.drawCircle(hx, hy, r, handlePaint)
            handleLine.color = Ui.ON_ACCENT; handleLine.strokeWidth = Ui.dp(context, 2f)
            val a = r * 0.62f; val h = r * 0.22f
            c.drawLine(hx - a, hy, hx + a, hy, handleLine); c.drawLine(hx, hy - a, hx, hy + a, handleLine)
            for ((dx, dy) in listOf(1f to 0f, -1f to 0f, 0f to 1f, 0f to -1f)) {   // 네 방향 화살촉
                val ex = hx + dx * a; val ey = hy + dy * a
                c.drawLine(ex, ey, ex - dx * h + dy * h, ey - dy * h + dx * h, handleLine)
                c.drawLine(ex, ey, ex - dx * h - dy * h, ey - dy * h - dx * h, handleLine)
            }
        }
    }

    private val paperLine = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val paperDot = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFFA9B6C6.toInt() }

    /** 노트 속지(Store.paperSvg와 같은 무늬) */
    private fun drawPaper(c: Canvas) {
        val s = Store.PAPER_STEP
        when (paper) {
            "lined" -> {
                paperLine.color = 0xFFB9C7D8.toInt(); paperLine.strokeWidth = 2f
                var y = s * 3; while (y < viewH - s) { c.drawLine(s * 1.5f, y, viewW - s * 1.5f, y, paperLine); y += s }
            }
            "grid" -> {
                paperLine.color = 0xFFD5DEE9.toInt(); paperLine.strokeWidth = 1.5f
                var y = s; while (y < viewH) { c.drawLine(0f, y, viewW, y, paperLine); y += s }
                var x = s; while (x < viewW) { c.drawLine(x, 0f, x, viewH, paperLine); x += s }
            }
            "dot" -> {
                var y = s; while (y < viewH) { var x = s; while (x < viewW) { c.drawCircle(x, y, 2.6f, paperDot); x += s }; y += s }
            }
        }
    }

    // ───────────── 부분 지우개·복사·붙여넣기 ─────────────

    /** true: 지우개가 닿은 부분만 지운다(획을 나눔). false: 닿은 획을 통째로 지운다 */
    var partialErase = false

    /** 획에서 (x, y) 반지름 r 안의 점을 빼고 남은 조각들 */
    private fun splitStroke(s: Stroke, x: Float, y: Float, r: Float): List<Stroke> {
        val out = mutableListOf<Stroke>()
        val n = s.n
        var start = -1
        val rr = r + s.width / 2
        fun flush(end: Int) {
            if (start >= 0 && end > start) out += Stroke(s.tool, s.color, s.width, s.pts.copyOfRange(3 * start, 3 * end), s.alpha)
            start = -1
        }
        for (i in 0 until n) {
            val inside = hypot(s.pts[3 * i] - x, s.pts[3 * i + 1] - y) <= rr
            if (inside) flush(i) else if (start < 0) start = i
        }
        flush(n)
        return out
    }

    fun copySelection(): Int {
        if (selection.isEmpty()) return 0
        clipboard = selection.sorted().mapNotNull { strokes.getOrNull(it) }
        return clipboard.size
    }

    fun canPaste() = clipboard.isNotEmpty()

    /** 복사한 필기를 이 쪽에 붙인다(같은 쪽이면 조금 비켜서). 붙인 것을 골라 둔다. */
    fun paste() {
        if (clipboard.isEmpty()) return
        val before = strokes.toList()
        val start = strokes.size
        val same = clipboard.any { c -> strokes.any { it.pts.contentEquals(c.pts) } }
        for (s in clipboard) strokes.add(if (same) s.moved(30f, 30f) else s)
        selection = (start until strokes.size).toSet()
        pushUndo(before)
        callback?.onSelectionChanged(selection.size)
        invalidate()
    }

    companion object {
        /** 쪽·묶음을 넘어 붙일 수 있게 앱 안에서 하나 */
        var clipboard: List<Stroke> = emptyList()
        const val TOOL_PEN = 0
        const val TOOL_HL = 1
        const val TOOL_ERASER = 2
        const val TOOL_LASSO = 3
        const val TOOL_SELECT = 4
        const val FINGER_PRESSURE = 0.6f
        const val SNAP_MS = 650L
        const val HOLD_SLOP = 6f
        const val ERASER_PX = 14f
    }
}
