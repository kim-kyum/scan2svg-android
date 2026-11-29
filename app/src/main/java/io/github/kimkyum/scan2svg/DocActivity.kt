package io.github.kimkyum.scan2svg

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.PopupMenu
import android.widget.ScrollView
import android.widget.TextView
import java.io.File
import java.util.concurrent.Executors

/**
 * 묶음 하나를 보는 화면: 쪽 보기(확대·축소), 필기, 쪽 추가·삭제·순서, 내보내기.
 */
class DocActivity : Activity(), Engine.Listener, PageView.Callback {
    private lateinit var doc: Doc
    private var index = 0
    private lateinit var pageView: PageView
    private lateinit var status: TextView
    private lateinit var counter: TextView
    private lateinit var titleView: TextView
    private lateinit var strip: LinearLayout
    private lateinit var selBar: LinearLayout
    private lateinit var selLabel: TextView
    private lateinit var undoBtn: View
    private lateinit var redoBtn: View
    private lateinit var colorDot: View
    private lateinit var editBar: LinearLayout
    private lateinit var editor: Editor
    private lateinit var progress: android.widget.ProgressBar
    private lateinit var statusBox: LinearLayout
    private val modeButtons = HashMap<PageView.Mode, View>()
    private val toolButtons = HashMap<Int, View>()
    private val main = Handler(Looper.getMainLooper())
    private val thumbPool = Executors.newSingleThreadExecutor()
    private var pendingPhoto: File? = null
    private var shownPage: String? = null
    private var shownStatus: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = Ui.BG
        val id = intent.getStringExtra(EXTRA_DOC)
        val d = id?.let { Store.get(this, it) }
        if (d == null) { finish(); return }
        doc = d
        savedInstanceState?.getString("pendingPhoto")?.let { pendingPhoto = File(it) }
        getPreferences(MODE_PRIVATE).getString("pendingPhoto", null)?.let { if (pendingPhoto == null) pendingPhoto = File(it) }
        buildUi()
        restoreTools()
        showPage(0)
        if (savedInstanceState == null) when (intent.getStringExtra(EXTRA_START)) {
            START_CAMERA -> takePhoto()
            START_IMPORT -> importPhotos()
            START_SAMPLE -> addSample()
        }
    }

    override fun onSaveInstanceState(out: Bundle) {
        super.onSaveInstanceState(out)
        pendingPhoto?.let { out.putString("pendingPhoto", it.absolutePath) }
    }

    override fun onResume() {
        super.onResume()
        Engine.addListener(this)
        refreshStrip()
        updateStatus()
    }

    override fun onPause() {
        super.onPause()
        Engine.removeListener(this)
        saveInkNow()
        saveTools()
    }

    override fun onDestroy() {
        super.onDestroy()
        if (::pageView.isInitialized) pageView.release()
        thumbPool.shutdown()
    }

    // ───────────── 화면 구성 ─────────────

    private fun buildUi() {
        val ctx = this
        val root = Ui.col(ctx).apply { setBackgroundColor(Ui.BG) }

        // 윗줄: 제목, 보기, 도구
        val bar = Ui.row(ctx).apply { setPadding(Ui.dpi(ctx, 6), Ui.dpi(ctx, 6), Ui.dpi(ctx, 6), Ui.dpi(ctx, 6)) }
        fun add(v: View, gapAfter: Int = 4) {
            // 구분선처럼 크기를 정해 둔 뷰는 그 크기를 지킨다(wrap_content면 높이를 다 차지한다)
            val lp = (v.layoutParams as? LinearLayout.LayoutParams) ?: Ui.lp().apply { marginEnd = Ui.dpi(ctx, gapAfter) }
            bar.addView(v, lp)
        }
        add(Ui.icon(ctx, R.drawable.ic_arrow_back, "문서함으로") { finish() })
        titleView = Ui.text(ctx, doc.title, 17f, bold = true).apply {
            maxWidth = Ui.dpi(ctx, 200); isSingleLine = true
            ellipsize = android.text.TextUtils.TruncateAt.END
            setPadding(Ui.dpi(ctx, 6), 0, Ui.dpi(ctx, 10), 0)
            setOnClickListener { rename() }
        }
        add(titleView)
        for ((m, res, label) in listOf(Triple(PageView.Mode.VECTOR, R.drawable.ic_format_shapes, "재구성 보기"),
                Triple(PageView.Mode.SCAN, R.drawable.ic_document_scanner, "스캔 보기(보정한 사진)"),
                Triple(PageView.Mode.PHOTO, R.drawable.ic_image, "원본 사진 보기"))) {
            val b = Ui.icon(ctx, res, label) { setViewMode(m) }
            modeButtons[m] = b
            add(b, 0)
        }
        add(sep())
        for ((t, res, label) in listOf(Triple(PageView.TOOL_SELECT, R.drawable.ic_arrow_selector_tool, "고르기·고치기(글자·도형)"),
                Triple(PageView.TOOL_PEN, R.drawable.ic_stylus, "펜"), Triple(PageView.TOOL_HL, R.drawable.ic_ink_highlighter, "형광펜"),
                Triple(PageView.TOOL_ERASER, R.drawable.ic_ink_eraser, "지우개"), Triple(PageView.TOOL_LASSO, R.drawable.ic_lasso_select, "올가미(필기 고르기)"))) {
            val b = Ui.icon(ctx, res, label) { setTool(t) }
            toolButtons[t] = b
            add(b, 0)
        }
        // 지금 펜 색·굵기를 보여 주는 동그라미 단추(누르면 색·굵기 고르기)
        val colorBtn = LinearLayout(ctx).apply {
            gravity = Gravity.CENTER
            contentDescription = "펜 색·굵기"
            if (android.os.Build.VERSION.SDK_INT >= 26) tooltipText = "펜 색·굵기"
            layoutParams = LinearLayout.LayoutParams(Ui.dpi(ctx, 44), Ui.dpi(ctx, 44))
            setOnClickListener { pickPen(it) }
        }
        colorDot = View(ctx)
        colorBtn.addView(colorDot, LinearLayout.LayoutParams(Ui.dpi(ctx, 22), Ui.dpi(ctx, 22)))
        add(colorBtn, 0)
        add(sep())
        undoBtn = Ui.icon(ctx, R.drawable.ic_undo, "되돌리기") { undo() }
        redoBtn = Ui.icon(ctx, R.drawable.ic_redo, "다시 하기") { redo() }
        add(undoBtn, 0); add(redoBtn, 0)
        add(sep())
        add(Ui.icon(ctx, R.drawable.ic_add_photo_alternate, "쪽 추가") { addPagesMenu() }, 0)
        add(Ui.icon(ctx, R.drawable.ic_download, "저장하기(원본·스캔·재구성·PDF)") { Saver.dialog(this, doc, index) { saveInkNow() } }, 0)
        add(Ui.icon(ctx, R.drawable.ic_more_vert, "더 보기") { moreMenu() })
        root.addView(HorizontalScrollView(ctx).apply {
            isHorizontalScrollBarEnabled = false
            addView(bar)
            setBackgroundColor(Ui.SURFACE)
        })

        // 고르기 막대(재구성 요소를 고른 뒤)
        editBar = Ui.row(ctx).apply {
            setPadding(Ui.dpi(ctx, 8), Ui.dpi(ctx, 2), Ui.dpi(ctx, 8), Ui.dpi(ctx, 2))
            visibility = View.GONE
        }
        root.addView(HorizontalScrollView(ctx).apply {
            isHorizontalScrollBarEnabled = false
            setBackgroundColor(Ui.SURFACE2)
            addView(editBar)
        })

        // 선택 막대(올가미로 고른 뒤)
        selBar = Ui.row(ctx).apply {
            setBackgroundColor(Ui.SURFACE2)
            setPadding(Ui.dpi(ctx, 10), Ui.dpi(ctx, 4), Ui.dpi(ctx, 10), Ui.dpi(ctx, 4))
            visibility = View.GONE
        }
        selLabel = Ui.text(ctx, "", 14f)
        selBar.addView(selLabel, Ui.lp(0, -2, 1f))
        for ((res, label, act) in listOf<Triple<Int, String, (View) -> Unit>>(
            Triple(R.drawable.ic_delete, "지우기") { _ -> pageView.deleteSelection() },
            Triple(R.drawable.ic_content_copy, "복제") { _ -> pageView.duplicateSelection() },
            Triple(R.drawable.ic_text_increase, "크게") { _ -> pageView.scaleSelection(1.2f) },
            Triple(R.drawable.ic_text_decrease, "작게") { _ -> pageView.scaleSelection(1 / 1.2f) },
            Triple(R.drawable.ic_palette, "색") { v -> pickColorFor(v) },
            Triple(R.drawable.ic_close, "고르기 해제") { _ -> pageView.clearSelection() })) {
            selBar.addView(Ui.icon(ctx, res, label, 40) { act(it); updateUndo() })
        }
        root.addView(selBar)

        // 쪽
        val frame = FrameLayout(ctx)
        pageView = PageView(ctx).also { it.callback = this }
        frame.addView(pageView, FrameLayout.LayoutParams(-1, -1))
        editor = Editor(this, pageView, editBar) { msg -> busyMsg = msg; updateStatus(); updateUndo() }
        statusBox = Ui.col(ctx).apply {
            background = Ui.round(0xCC000000.toInt(), Ui.dp(ctx, 12f))
            setPadding(Ui.dpi(ctx, 12), Ui.dpi(ctx, 6), Ui.dpi(ctx, 12), Ui.dpi(ctx, 6))
        }
        status = Ui.text(ctx, "", 13f)
        progress = android.widget.ProgressBar(ctx, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 1000
            progressTintList = android.content.res.ColorStateList.valueOf(Ui.ACCENT)
            visibility = View.GONE
        }
        statusBox.addView(status)
        statusBox.addView(progress, LinearLayout.LayoutParams(Ui.dpi(ctx, 260), Ui.dpi(ctx, 6)).apply { topMargin = Ui.dpi(ctx, 4) })
        frame.addView(statusBox, FrameLayout.LayoutParams(-2, -2, Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL).apply {
            bottomMargin = Ui.dpi(ctx, 10)
        })
        // 가운데: [왼쪽 칸] 쪽 [오른쪽 칸], 아래 칸 — 쪽 띠(미리보기·넘기기)는 아래·왼쪽·오른쪽 어디에나 붙일 수 있다
        val middle = Ui.row(ctx, Gravity.TOP)
        leftSlot = FrameLayout(ctx); rightSlot = FrameLayout(ctx); bottomSlot = FrameLayout(ctx)
        middle.addView(leftSlot, LinearLayout.LayoutParams(-2, -1))
        middle.addView(frame, LinearLayout.LayoutParams(0, -1, 1f))
        middle.addView(rightSlot, LinearLayout.LayoutParams(-2, -1))
        root.addView(middle, Ui.lp(-1, 0, 1f))
        root.addView(bottomSlot, Ui.lp(-1, -2))
        strip = Ui.row(ctx)
        counter = Ui.text(ctx, "", 14f).apply { setPadding(Ui.dpi(ctx, 8), 0, Ui.dpi(ctx, 8), 0); gravity = Gravity.CENTER }
        statusFrame = frame
        dock = getPreferences(MODE_PRIVATE).getInt("dock", DOCK_BOTTOM)
        statusSide = getPreferences(MODE_PRIVATE).getInt("statusSide", 0)
        applyDock()
        // 상태(진행) 알림을 옆으로 밀면 왼쪽·가운데·오른쪽으로 옮겨 간다
        val fling = android.view.GestureDetector(ctx, object : android.view.GestureDetector.SimpleOnGestureListener() {
            override fun onDown(e: android.view.MotionEvent) = true
            override fun onSingleTapUp(e: android.view.MotionEvent): Boolean { showLog(); return true }
            override fun onFling(e1: android.view.MotionEvent?, e2: android.view.MotionEvent, vx: Float, vy: Float): Boolean {
                if (Math.abs(vx) < Math.abs(vy)) return false
                statusSide = (statusSide + if (vx > 0) 1 else -1).coerceIn(-1, 1)
                getPreferences(MODE_PRIVATE).edit().putInt("statusSide", statusSide).apply()
                placeStatus(); return true
            }
        })
        statusBox.setOnTouchListener { _, e -> fling.onTouchEvent(e) }

        setContentView(root)
    }

    // ───────────── 쪽 띠 붙이기(아래·왼쪽·오른쪽) ─────────────

    private lateinit var leftSlot: FrameLayout
    private lateinit var rightSlot: FrameLayout
    private lateinit var bottomSlot: FrameLayout
    private lateinit var statusFrame: FrameLayout
    private var dock = DOCK_BOTTOM
    private var statusSide = 0   // -1 왼쪽, 0 가운데, 1 오른쪽

    private fun setDock(d: Int) {
        dock = d
        getPreferences(MODE_PRIVATE).edit().putInt("dock", d).apply()
        applyDock()
    }

    private fun applyDock() {
        val ctx = this
        for (slot in listOf(leftSlot, rightSlot, bottomSlot)) slot.removeAllViews()
        (strip.parent as? ViewGroup)?.removeView(strip)
        (counter.parent as? ViewGroup)?.removeView(counter)
        val side = dock != DOCK_BOTTOM
        strip.orientation = if (side) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
        val panel: LinearLayout
        // 띠를 옆으로(또는 아래로) 밀어 옮기기
        val swipe = android.view.GestureDetector(ctx, object : android.view.GestureDetector.SimpleOnGestureListener() {
            override fun onDown(e: android.view.MotionEvent) = false
            override fun onFling(e1: android.view.MotionEvent?, e2: android.view.MotionEvent, vx: Float, vy: Float): Boolean {
                val horiz = Math.abs(vx) > Math.abs(vy) * 1.3f
                when {
                    !side && horiz -> setDock(if (vx < 0) DOCK_LEFT else DOCK_RIGHT)
                    side && horiz && dock == DOCK_LEFT && vx > 0 -> setDock(DOCK_RIGHT)
                    side && horiz && dock == DOCK_RIGHT && vx < 0 -> setDock(DOCK_LEFT)
                    else -> return false
                }
                return true
            }
        })
        val dockBtn = Ui.icon(ctx, when (dock) { DOCK_BOTTOM -> R.drawable.ic_dock_to_left; DOCK_LEFT -> R.drawable.ic_dock_to_right
            else -> R.drawable.ic_dock_to_bottom }, "쪽 띠 옮기기(아래 → 왼쪽 → 오른쪽)") {
            setDock(when (dock) { DOCK_BOTTOM -> DOCK_LEFT; DOCK_LEFT -> DOCK_RIGHT; else -> DOCK_BOTTOM })
        }
        if (side) {
            panel = Ui.col(ctx).apply {
                setBackgroundColor(Ui.SURFACE)
                gravity = Gravity.CENTER_HORIZONTAL
                setPadding(Ui.dpi(ctx, 4), Ui.dpi(ctx, 4), Ui.dpi(ctx, 4), Ui.dpi(ctx, 4))
            }
            panel.addView(dockBtn)
            panel.addView(Ui.icon(ctx, R.drawable.ic_expand_less, "앞 쪽") { showPage(index - 1) })
            val sc = android.widget.ScrollView(ctx).apply { isVerticalScrollBarEnabled = false; addView(strip) }
            panel.addView(sc, LinearLayout.LayoutParams(-2, 0, 1f))
            panel.addView(counter)
            panel.addView(Ui.icon(ctx, R.drawable.ic_expand_more, "다음 쪽") { showPage(index + 1) })
            (if (dock == DOCK_LEFT) leftSlot else rightSlot).addView(panel, FrameLayout.LayoutParams(Ui.dpi(ctx, 72), -1))
            sc.setOnTouchListener { _, e -> swipe.onTouchEvent(e); false }
        } else {
            panel = Ui.row(ctx).apply {
                setBackgroundColor(Ui.SURFACE)
                setPadding(Ui.dpi(ctx, 6), Ui.dpi(ctx, 4), Ui.dpi(ctx, 6), Ui.dpi(ctx, 4))
            }
            panel.addView(Ui.icon(ctx, R.drawable.ic_chevron_left, "앞 쪽") { showPage(index - 1) })
            val sc = HorizontalScrollView(ctx).apply { addView(strip); isHorizontalScrollBarEnabled = false }
            panel.addView(sc, Ui.lp(0, -2, 1f))
            panel.addView(counter)
            panel.addView(Ui.icon(ctx, R.drawable.ic_chevron_right, "다음 쪽") { showPage(index + 1) })
            panel.addView(dockBtn)
            bottomSlot.addView(panel, FrameLayout.LayoutParams(-1, -2))
        }
        panel.setOnTouchListener { _, e -> swipe.onTouchEvent(e); true }
        placeStatus()
    }

    private fun placeStatus() {
        val lp = statusBox.layoutParams as? FrameLayout.LayoutParams ?: return
        val h = when (statusSide) { -1 -> Gravity.START; 1 -> Gravity.END; else -> Gravity.CENTER_HORIZONTAL }
        lp.gravity = Gravity.BOTTOM or h
        lp.marginStart = Ui.dpi(this, 10); lp.marginEnd = Ui.dpi(this, 10)
        statusBox.layoutParams = lp
    }

    private fun sep() = View(this).apply {
        setBackgroundColor(0x33FFFFFF)
        layoutParams = LinearLayout.LayoutParams(Ui.dpi(context, 1), Ui.dpi(context, 26)).apply {
            marginStart = Ui.dpi(context, 6); marginEnd = Ui.dpi(context, 8)
        }
    }

    // ───────────── 쪽 보기 ─────────────

    private fun current(): Page? = doc.pages.getOrNull(index)

    private fun showPage(i: Int) {
        if (doc.pages.isEmpty()) {
            index = 0
            pageView.setPage(null, null, null, 0, 0, PageView.Mode.PHOTO, mutableListOf())
            editor.setPage(doc, null)
            updateCounter(); updateStatus(); refreshStrip()
            return
        }
        saveInkNow()
        index = i.coerceIn(0, doc.pages.size - 1)
        val p = doc.pages[index]
        val mode = when {
            !p.done && p.scanReady -> PageView.Mode.SCAN
            !p.done -> PageView.Mode.PHOTO
            p.bg == Page.BG_SCAN -> PageView.Mode.SCAN
            else -> PageView.Mode.VECTOR
        }
        pageView.setPage(p.pdf(doc), p.scan(doc), p.src(doc), p.widthPx, p.heightPx, mode, Ink.load(p.ink(doc)))
        editor.setPage(doc, p)
        shownPage = p.id
        shownStatus = p.stage
        updateModeButtons(); updateCounter(); updateStatus(); updateUndo(); highlightStrip()
    }

    private fun setViewMode(m: PageView.Mode) {
        val p = current() ?: return
        if (m == PageView.Mode.VECTOR && !p.done) {
            Ui.toast(this, "재구성은 아직 변환 중입니다 — 스캔 보기에서 먼저 필기할 수 있습니다"); return
        }
        if (m == PageView.Mode.SCAN && !p.scannable) {
            Ui.toast(this, "스캔을 준비하는 중입니다"); return
        }
        if (m != PageView.Mode.PHOTO && p.done) {
            val bg = if (m == PageView.Mode.SCAN) Page.BG_SCAN else Page.BG_VECTOR
            if (p.bg != bg) { p.bg = bg; Store.save(doc) }
        }
        pageView.setMode(m)
        updateModeButtons()
        updateStatus()
    }

    private fun updateModeButtons() {
        for ((m, b) in modeButtons) Ui.setActive(b, m == pageView.mode)
    }

    private fun updateCounter() {
        counter.text = if (doc.pages.isEmpty()) "0쪽" else "${index + 1} / ${doc.pages.size}"
    }

    private var busyMsg: String? = null

    private fun updateStatus() {
        val p = current()
        val prog = p?.let { Engine.progress(doc.id, it.id) }
        val text = when {
            busyMsg != null -> busyMsg!!
            p == null -> "쪽이 없습니다. 위의 쪽 추가(사진 아이콘)로 사진을 넣으세요."
            prog != null -> "변환 중 ${(prog.first * 100).toInt()}% · ${prog.second}"
            p.status == Page.STATUS_DONE && pageView.tool == PageView.TOOL_SELECT ->
                "글자나 도형을 톡 눌러 고르세요 · 펜으로 끌면 여러 글자 · 고른 것을 끌어 옮기기"
            p.status == Page.STATUS_DONE && pageView.mode == PageView.Mode.PHOTO -> "찍은 사진 그대로 — 확대해서 흔들림·초점을 확인하세요"
            p.status == Page.STATUS_DONE && pageView.mode == PageView.Mode.SCAN -> "스캔 보기 — 이 쪽은 PDF에 사진으로 들어갑니다"
            p.status == Page.STATUS_DONE -> p.message
            else -> p.message.ifEmpty { "변환 대기 중" }
        }
        status.text = text
        statusBox.visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
        if (prog != null && busyMsg == null) {
            progress.visibility = View.VISIBLE
            progress.progress = (prog.first * 1000).toInt()
        } else progress.visibility = View.GONE
    }

    override fun onPageChanged(docId: String, pageId: String) {
        if (docId != doc.id) return
        val p = doc.page(pageId) ?: return
        val st = shownStatus ?: ""
        if (p.id == shownPage && p.stage != st && (p.done || st.startsWith(Page.STATUS_DONE) ||
                (p.scanReady && !st.endsWith("+scan")))) {
            showPage(index)   // 스캔이 준비되거나 재구성이 끝나면 바꿔 보여 준다(필기는 그대로)
        } else if (p.id == shownPage) {
            shownStatus = p.stage
        }
        updateStatus()
        updateThumbLabel(pageId)
    }

    // ───────────── 미리보기 띠 ─────────────

    private fun refreshStrip() {
        if (!::strip.isInitialized) return
        strip.removeAllViews()
        for ((k, p) in doc.pages.withIndex()) {
            val cell = Ui.col(this).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                tag = p.id
                setPadding(Ui.dpi(context, 3), Ui.dpi(context, 3), Ui.dpi(context, 3), Ui.dpi(context, 3))
                setOnClickListener { showPage(doc.pages.indexOfFirst { it.id == p.id }) }
            }
            val img = ImageView(this).apply {
                scaleType = ImageView.ScaleType.CENTER_CROP
                setBackgroundColor(Color.WHITE)
            }
            cell.addView(img, LinearLayout.LayoutParams(Ui.dpi(this, 40), Ui.dpi(this, 56)))
            cell.addView(Ui.text(this, label(k, p), 11f, Ui.DIM))
            strip.addView(cell)
            shownThumb[p.id] = p.stage
            thumbPool.execute {
                val b = thumb(p)
                runOnUiThread { img.setImageBitmap(b) }
            }
        }
        highlightStrip()
        updateCounter()
    }

    private fun label(k: Int, p: Page) = "${k + 1}" + when (p.status) {
        Page.STATUS_DONE -> ""
        Page.STATUS_FAILED -> " ✕"
        Page.STATUS_RUNNING -> Engine.progress(doc.id, p.id)?.let { " ${(it.first * 100).toInt()}%" } ?: " …"
        else -> " ⏳"
    }

    private fun updateThumbLabel(pageId: String) {
        for (i in 0 until strip.childCount) {
            val cell = strip.getChildAt(i) as LinearLayout
            if (cell.tag == pageId) {
                val k = doc.pages.indexOfFirst { it.id == pageId }
                val p = doc.pages.getOrNull(k) ?: return
                (cell.getChildAt(1) as TextView).text = label(k, p)
                if (p.scannable && p.stage != shownThumb[p.id]) thumbPool.execute {
                    val b = thumb(p)
                    runOnUiThread { (cell.getChildAt(0) as ImageView).setImageBitmap(b) }
                }
                shownThumb[p.id] = p.stage
            }
        }
    }

    private fun highlightStrip() {
        for (i in 0 until strip.childCount) {
            strip.getChildAt(i).background = if (i == index) Ui.round(Ui.ACCENT, Ui.dp(this, 6f)) else null
        }
    }

    private val shownThumb = HashMap<String, String>()

    /** 미리보기: 변환이 끝난 쪽은 page.pdf(편집 반영)를 작게 그리고, 아니면 찍은 사진 */
    private fun thumb(p: Page): Bitmap? = try {
        if (p.done && p.pdf(doc).exists()) {
            android.os.ParcelFileDescriptor.open(p.pdf(doc), android.os.ParcelFileDescriptor.MODE_READ_ONLY).use { fd ->
                android.graphics.pdf.PdfRenderer(fd).use { r ->
                    r.openPage(0).use { pg ->
                        val w = 160; val h = (w.toFloat() * pg.height / pg.width).toInt()
                        Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888).also {
                            it.eraseColor(Color.WHITE)
                            pg.render(it, null, null, android.graphics.pdf.PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                        }
                    }
                }
            }
        } else listOf(p.preview(doc), p.scan(doc), p.src(doc)).firstOrNull { it.exists() }?.let { decodeSmall(it, 80) }
    } catch (e: Throwable) {
        null
    }

    private fun decodeSmall(f: File, target: Int): Bitmap? {
        if (!f.exists()) return null
        val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(f.absolutePath, o)
        var s = 1
        while (maxOf(o.outWidth, o.outHeight) / s > target * 3) s *= 2
        return BitmapFactory.decodeFile(f.absolutePath, BitmapFactory.Options().apply { inSampleSize = s })
    }

    // ───────────── 필기 도구 ─────────────

    private val colors = listOf(
        "검정" to Color.BLACK, "파랑" to 0xFF1A4FD6.toInt(), "빨강" to 0xFFD62828.toInt(), "초록" to 0xFF2B8A3E.toInt(),
        "보라" to 0xFF7048E8.toInt(), "주황" to 0xFFE8590C.toInt(), "회색" to 0xFF868E96.toInt(),
    )
    private val hlColors = listOf(
        "노랑" to 0xFFFFD400.toInt(), "연두" to 0xFF8CE99A.toInt(), "하늘" to 0xFF74C0FC.toInt(), "분홍" to 0xFFFFA8D8.toInt(),
    )

    private fun setTool(t: Int) {
        if (t == PageView.TOOL_SELECT) {
            val p = current()
            if (p == null || !p.done) { Ui.toast(this, "변환이 끝난 쪽에서 고를 수 있습니다"); return }
            if (pageView.mode != PageView.Mode.VECTOR) setViewMode(PageView.Mode.VECTOR)
        } else editor.clear()
        pageView.tool = t
        for ((k, b) in toolButtons) Ui.setActive(b, k == t)
        updateColorButton()
        updateUndo()
        updateStatus()
    }

    private fun updateColorButton() {
        val c = if (pageView.tool == PageView.TOOL_HL) pageView.hlColor else pageView.penColor
        colorDot.background = android.graphics.drawable.GradientDrawable().apply {
            shape = android.graphics.drawable.GradientDrawable.OVAL
            setColor(c or 0xFF000000.toInt())
            setStroke(Ui.dpi(this@DocActivity, 2), Ui.ON)
        }
    }

    /** 펜(또는 형광펜)의 색과 굵기를 그림으로 고르는 작은 창 */
    private fun pickPen(anchor: View) {
        val hl = pageView.tool == PageView.TOOL_HL
        val list = if (hl) hlColors else colors
        val cur = if (hl) pageView.hlColor else pageView.penColor
        val box = Ui.col(this)
        var pw: android.widget.PopupWindow? = null
        val row1 = Ui.row(this)
        for ((_, c) in list) row1.addView(Ui.swatch(this, c, c == cur) {
            if (hl) pageView.hlColor = c else pageView.penColor = c
            updateColorButton(); pw?.dismiss()
        })
        box.addView(row1)
        val row2 = Ui.row(this).apply { setPadding(0, Ui.dpi(context, 6), 0, 0) }
        val ws = if (hl) listOf(18f, 28f, 44f) else listOf(2f, 3f, 4.5f, 7f, 11f)
        val curW = if (hl) pageView.hlWidth else pageView.penWidth
        for (w in ws) row2.addView(Ui.widthDot(this, if (hl) w / 4f else w, cur or 0xFF000000.toInt(), w == curW) {
            if (hl) pageView.hlWidth = w else pageView.penWidth = w
            pw?.dismiss()
        })
        box.addView(row2)
        pw = Ui.popup(anchor, box)
    }

    /** 올가미로 고른 필기의 색 */
    private fun pickColorFor(anchor: View) {
        val row = Ui.row(this)
        var pw: android.widget.PopupWindow? = null
        for ((_, c) in colors + hlColors) row.addView(Ui.swatch(this, c, false) {
            pageView.recolorSelection(c); updateUndo(); pw?.dismiss()
        })
        pw = Ui.popup(anchor, android.widget.HorizontalScrollView(this).apply { addView(row) })
    }

    private fun undo() {
        if (pageView.tool == PageView.TOOL_SELECT) editor.undo() else pageView.undo()
        updateUndo()
    }

    private fun redo() {
        if (pageView.tool == PageView.TOOL_SELECT) editor.redo() else pageView.redo()
        updateUndo()
    }

    override fun onSelectTap(x: Float, y: Float) = editor.tap(x, y)
    override fun onSelectDrag(x0: Float, y0: Float, x1: Float, y1: Float, done: Boolean) = editor.drag(x0, y0, x1, y1)
    override fun onSelectMoved(dx: Float, dy: Float) = editor.moved(dx, dy)

    private fun saveTools() {
        getPreferences(MODE_PRIVATE).edit()
            .putInt("penColor", pageView.penColor).putFloat("penWidth", pageView.penWidth)
            .putInt("hlColor", pageView.hlColor).putFloat("hlWidth", pageView.hlWidth)
            .putBoolean("finger", pageView.fingerDraws).putInt("tool", pageView.tool).apply()
    }

    private fun restoreTools() {
        val pr = getPreferences(MODE_PRIVATE)
        pageView.penColor = pr.getInt("penColor", Color.BLACK)
        pageView.penWidth = pr.getFloat("penWidth", 3f)
        pageView.hlColor = pr.getInt("hlColor", 0xFFFFD400.toInt())
        pageView.hlWidth = pr.getFloat("hlWidth", 28f)
        pageView.fingerDraws = pr.getBoolean("finger", false)
        setTool(pr.getInt("tool", PageView.TOOL_PEN).let { if (it == PageView.TOOL_SELECT) PageView.TOOL_PEN else it })
    }

    override fun onInkChanged() {
        updateUndo()
        main.removeCallbacks(saveInk)
        main.postDelayed(saveInk, 600)
    }

    override fun onSelectionChanged(count: Int) {
        selBar.visibility = if (count > 0) View.VISIBLE else View.GONE
        selLabel.text = "${count}개 선택 — 끌어서 옮기기"
    }

    private val saveInk = Runnable { saveInkNow() }

    private fun saveInkNow() {
        main.removeCallbacks(saveInk)
        val p = doc.pages.firstOrNull { it.id == shownPage } ?: return
        if (!p.scannable) return
        val f = p.ink(doc)
        if (pageView.strokes.isEmpty() && !f.exists()) return
        try { Ink.save(f, pageView.strokes) } catch (e: Exception) { Ui.toast(this, "필기 저장 실패: $e") }
    }

    private fun updateUndo() {
        val sel = pageView.tool == PageView.TOOL_SELECT
        undoBtn.alpha = if (if (sel) editor.canUndo() else pageView.canUndo()) 1f else 0.35f
        redoBtn.alpha = if (if (sel) editor.canRedo() else pageView.canRedo()) 1f else 0.35f
    }

    // ───────────── 쪽 추가 ─────────────

    private fun addPagesMenu() {
        Ui.sheet(this, "쪽 추가", listOf(
            Triple(R.drawable.ic_photo_camera, "사진 찍기") { takePhoto() },
            Triple(R.drawable.ic_photo_library, "가져오기") { importPhotos() },
        ))
    }

    private fun takePhoto() {
        val f = File(File(cacheDir, "camera").apply { mkdirs() }, "shot_${System.currentTimeMillis()}.jpg")
        pendingPhoto = f
        getPreferences(MODE_PRIVATE).edit().putString("pendingPhoto", f.absolutePath).apply()
        val i = Intent(MediaStore.ACTION_IMAGE_CAPTURE)
            .putExtra(MediaStore.EXTRA_OUTPUT, Ui.uriFor(this, f))
            .addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
        try {
            startActivityForResult(i, REQ_CAMERA)
        } catch (e: Exception) {
            Ui.toast(this, "카메라 앱을 열 수 없습니다")
            dropIfEmpty()
        }
    }

    private fun importPhotos() {
        val i = Intent(Intent.ACTION_GET_CONTENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE)
            .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
        startActivityForResult(Intent.createChooser(i, "사진 고르기(여러 장 가능)"), REQ_IMPORT)
    }

    private fun addSample() {
        val f = File(cacheDir, "sample.jpg")
        assets.open("sample_photo.jpg").use { i -> f.outputStream().use { i.copyTo(it) } }
        addPhoto(f)
    }

    private fun addPhoto(f: File) {
        val p = Store.addPage(doc, f)
        Engine.enqueue(this, doc, p)
        refreshStrip()
        showPage(doc.pages.size - 1)
    }

    /** 쪽이 하나도 없는 새 묶음에서 취소하면 묶음을 지우고 나간다. */
    private fun dropIfEmpty() {
        if (doc.pages.isEmpty() && intent.getStringExtra(EXTRA_START) != null) {
            Store.delete(this, doc)
            finish()
        }
    }

    @Deprecated("framework API")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        when (requestCode) {
            REQ_CAMERA -> {
                val f = pendingPhoto
                pendingPhoto = null
                getPreferences(MODE_PRIVATE).edit().remove("pendingPhoto").apply()
                if (resultCode == RESULT_OK && f != null && f.exists() && f.length() > 0) {
                    addPhoto(f)
                    f.delete()
                    if (Settings.cameraLoop(this)) {
                        // 앞 장은 뒤에서 변환하고, 바로 다음 장을 찍는다(카메라에서 '뒤로'를 누르면 끝)
                        Ui.toast(this, "${doc.pages.size}쪽 넣음 · 변환은 뒤에서 · 다음 장을 찍거나 뒤로 가기로 끝내세요")
                        main.postDelayed({ if (!isFinishing) takePhoto() }, 350)
                    } else AlertDialog.Builder(this).setMessage("${doc.pages.size}쪽을 넣었습니다. 변환은 뒤에서 이어집니다.")
                        .setPositiveButton("다음 장 찍기") { _, _ -> takePhoto() }
                        .setNegativeButton("그만 찍기", null).show()
                } else dropIfEmpty()
            }
            REQ_IMPORT -> {
                if (resultCode != RESULT_OK || data == null) { dropIfEmpty(); return }
                val uris = ArrayList<Uri>()
                data.clipData?.let { c -> for (k in 0 until c.itemCount) uris.add(c.getItemAt(k).uri) }
                if (uris.isEmpty()) data.data?.let { uris.add(it) }
                for (u in uris) importUri(this, doc, u)
                refreshStrip()
                showPage(doc.pages.size - 1)
            }
        }
    }

    // ───────────── 그 밖의 메뉴 ─────────────

    private fun moreMenu() {
        val p = current()
        val items = mutableListOf<Triple<Int, String, () -> Unit>>()
        if (p != null) {
            items += Triple(R.drawable.ic_text_fields, "글 모아 보기") { editor.showAllText() }
            items += Triple(R.drawable.ic_spellcheck, "문맥 검사") { editor.showContext() }
            items += Triple(R.drawable.ic_refresh, "다시 변환") { reconvert(p) }
            items += Triple(R.drawable.ic_arrow_upward, "앞으로") { movePage(-1) }
            items += Triple(R.drawable.ic_arrow_downward, "뒤로") { movePage(1) }
            items += Triple(R.drawable.ic_ink_eraser, "필기 지우기") { clearInk() }
            items += Triple(R.drawable.ic_delete, "쪽 삭제") { deletePage(p) }
            items += Triple(R.drawable.ic_receipt_long, "변환 기록") { showLog() }
        }
        items += Triple(R.drawable.ic_touch_app, if (pageView.fingerDraws) "손가락 필기 ✓" else "손가락 필기") {
            pageView.fingerDraws = !pageView.fingerDraws
            Ui.toast(this, if (pageView.fingerDraws) "손가락으로도 필기합니다(이동은 두 손가락)" else "펜으로만 필기합니다")
        }
        items += Triple(R.drawable.ic_title, "제목 바꾸기") { rename() }
        items += Triple(R.drawable.ic_settings, "설정") { SettingsDialog.show(this) }
        Ui.sheet(this, "더 보기", items)
    }

    private fun reconvert(p: Page) {
        AlertDialog.Builder(this).setMessage("이 쪽을 다시 변환할까요? 필기는 그대로 둡니다.")
            .setPositiveButton("다시 변환") { _, _ ->
                saveInkNow()
                Engine.enqueue(this, doc, p)
                showPage(index)
                refreshStrip()
            }.setNegativeButton("취소", null).show()
    }

    private fun movePage(d: Int) {
        val j = index + d
        if (j !in doc.pages.indices) return
        saveInkNow()
        val p = doc.pages.removeAt(index)
        doc.pages.add(j, p)
        Store.save(doc)
        index = j
        refreshStrip()
        showPage(j)
    }

    private fun clearInk() {
        if (pageView.strokes.isEmpty()) return
        AlertDialog.Builder(this).setMessage("이 쪽의 필기를 모두 지울까요? (되돌리기로 살릴 수 있습니다)")
            .setPositiveButton("지우기") { _, _ ->
                pageView.replaceAll(emptyList())
                updateUndo()
            }.setNegativeButton("취소", null).show()
    }

    private fun deletePage(p: Page) {
        AlertDialog.Builder(this).setMessage("${index + 1}쪽을 지울까요? 필기도 함께 지워집니다.")
            .setPositiveButton("삭제") { _, _ ->
                shownPage = null
                Store.deletePage(doc, p)
                refreshStrip()
                showPage(index)
            }.setNegativeButton("취소", null).show()
    }

    private fun rename() {
        val e = EditText(this).apply { setText(doc.title); setSelection(text.length) }
        AlertDialog.Builder(this).setTitle("제목").setView(e)
            .setPositiveButton("확인") { _, _ ->
                doc.title = e.text.toString().trim().ifEmpty { doc.title }
                Store.save(doc)
                titleView.text = doc.title
            }.setNegativeButton("취소", null).show()
    }

    private fun showLog() {
        val p = current() ?: return
        val f = File(p.dir(doc), "log.txt")
        val txt = if (f.exists()) f.readText().take(20000) else p.message
        val tv = Ui.text(this, txt, 12f, Ui.ON).apply {
            setTextIsSelectable(true); setPadding(Ui.dpi(context, 16), Ui.dpi(context, 8), Ui.dpi(context, 16), 0)
        }
        AlertDialog.Builder(this).setTitle("변환 기록").setView(ScrollView(this).apply { addView(tv) })
            .setPositiveButton("닫기", null).show()
    }

    companion object {
        const val EXTRA_DOC = "doc"
        const val EXTRA_START = "start"
        const val START_CAMERA = "camera"
        const val START_IMPORT = "import"
        const val START_SAMPLE = "sample"
        const val DOCK_BOTTOM = 0
        const val DOCK_LEFT = 1
        const val DOCK_RIGHT = 2
        const val REQ_CAMERA = 1
        const val REQ_IMPORT = 2

        /** 다른 앱이 준 사진(content://)을 새 쪽으로 넣고 변환 대기열에 올린다. */
        fun importUri(ctx: Context, doc: Doc, u: Uri) {
            val tmp = File(File(ctx.cacheDir, "import").apply { mkdirs() }, "in_${System.currentTimeMillis()}.jpg")
            try {
                ctx.contentResolver.openInputStream(u)?.use { i -> tmp.outputStream().use { i.copyTo(it) } }
                if (tmp.length() > 0) {
                    val p = Store.addPage(doc, tmp)
                    Engine.enqueue(ctx, doc, p)
                }
            } catch (e: Exception) {
                Ui.toast(ctx, "사진을 읽지 못했습니다: $e")
            } finally {
                tmp.delete()
            }
        }

        fun displayName(ctx: Context, u: Uri): String? = try {
            ctx.contentResolver.query(u, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                if (c.moveToFirst()) c.getString(0) else null
            }
        } catch (e: Exception) {
            null
        }
    }
}
