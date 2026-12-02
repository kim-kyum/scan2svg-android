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
    private var night = false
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
    private val toolButtons = LinkedHashMap<Int, View>()   // 넣은 순서 = 늘어놓는 순서
    private val main = Handler(Looper.getMainLooper())
    private val thumbPool = Executors.newSingleThreadExecutor()
    private var pendingPhoto: File? = null
    private var shownPage: String? = null
    private var shownStatus: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Ui.applyTheme(this)
        night = Ui.NIGHT
        window.statusBarColor = Ui.BG
        window.navigationBarColor = Ui.BG
        val id = intent.getStringExtra(EXTRA_DOC)
        val d = id?.let { Store.get(this, it) }
        if (d == null) { finish(); return }
        doc = d
        savedInstanceState?.getString("pendingPhoto")?.let { pendingPhoto = File(it) }
        getPreferences(MODE_PRIVATE).getString("pendingPhoto", null)?.let { if (pendingPhoto == null) pendingPhoto = File(it) }
        buildUi()
        restoreTools()
        showPage(savedInstanceState?.getInt("index", 0) ?: 0)
        if (savedInstanceState == null) when (intent.getStringExtra(EXTRA_START)) {
            START_CAMERA -> takePhoto()
            START_IMPORT -> importPhotos()
            START_SAMPLE -> addSample()
            START_PDF -> importPdf()
            START_NOTE -> { Store.addNotePage(doc, "lined"); refreshStrip(); showPage(0)
                Ui.toast(this, "줄 노트 쪽을 만들었습니다 — 쪽 추가에서 무지·모눈·점 쪽도 넣을 수 있어요") }
        }
    }

    override fun onSaveInstanceState(out: Bundle) {
        super.onSaveInstanceState(out)
        pendingPhoto?.let { out.putString("pendingPhoto", it.absolutePath) }
        out.putInt("index", index)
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
        if (::editor.isInitialized) editor.finishPara(true)   // 고치던 문단은 저장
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

        // 윗줄: 제목, 보기, 도구 — 단추는 한 번 만들고, 화면 너비에 따라 한 줄 또는 두 줄로 늘어놓는다(layoutTop)
        backBtn = Ui.icon(ctx, R.drawable.ic_arrow_back, "문서함으로") { finish() }
        titleView = Ui.text(ctx, doc.title, 17f, bold = true).apply {
            maxWidth = Ui.dpi(ctx, 200); isSingleLine = true
            ellipsize = android.text.TextUtils.TruncateAt.END
            setPadding(Ui.dpi(ctx, 6), 0, Ui.dpi(ctx, 10), 0)
            setOnClickListener { rename() }
        }
        for ((m, res, label) in MODES) {
            val b = Ui.icon(ctx, res, label) { setViewMode(m) }
            modeButtons[m] = b
        }
        // 좁은 화면: 보기 세 단추 대신 하나(누르면 고르기)
        modeMenuBtn = Ui.icon(ctx, R.drawable.ic_format_shapes, "보기 바꾸기") { pickMode(it) }
        for ((t, res, label) in listOf(Triple(PageView.TOOL_SELECT, R.drawable.ic_arrow_selector_tool, "고르기·고치기(글자·도형)"),
                Triple(PageView.TOOL_PEN, R.drawable.ic_stylus, "펜"), Triple(PageView.TOOL_HL, R.drawable.ic_ink_highlighter, "형광펜"),
                Triple(PageView.TOOL_ERASER, R.drawable.ic_ink_eraser, "지우개"), Triple(PageView.TOOL_LASSO, R.drawable.ic_lasso_select, "올가미(필기 고르기)"))) {
            val b = Ui.icon(ctx, res, label) { setTool(t) }
            toolButtons[t] = b
        }
        // 지금 펜 색·굵기를 보여 주는 동그라미 단추(누르면 색·굵기 고르기)
        colorBtn = LinearLayout(ctx).apply {
            gravity = Gravity.CENTER
            contentDescription = "펜 색·굵기"
            if (android.os.Build.VERSION.SDK_INT >= 26) tooltipText = "펜 색·굵기"
            setOnClickListener { pickPen(it) }
        }
        colorDot = View(ctx)
        colorBtn.addView(colorDot, LinearLayout.LayoutParams(Ui.dpi(ctx, 22), Ui.dpi(ctx, 22)))
        undoBtn = Ui.icon(ctx, R.drawable.ic_undo, "되돌리기") { undo() }
        redoBtn = Ui.icon(ctx, R.drawable.ic_redo, "다시 하기") { redo() }
        endBtns = listOf(Ui.icon(ctx, R.drawable.ic_add_photo_alternate, "쪽 추가") { addPagesMenu() },
            Ui.icon(ctx, R.drawable.ic_download, "저장하기(원본·스캔·재구성·PDF)") { Saver.dialog(this, doc, index) { saveInkNow() } },
            Ui.icon(ctx, R.drawable.ic_more_vert, "더 보기") { moreMenu() })
        topBox = Ui.col(ctx).apply { setBackgroundColor(Ui.SURFACE) }
        root.addView(topBox, Ui.lp(-1, -2))
        layoutTop()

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
            Triple(R.drawable.ic_share, "복사(다른 쪽에 붙이기)") { _ -> Ui.toast(this, "필기 ${pageView.copySelection()}획을 복사했습니다 — 다른 쪽에서 '더 보기 → 붙여넣기'") },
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
            background = Ui.round((Ui.SURFACE and 0x00FFFFFF) or 0xF2000000.toInt(), Ui.dp(ctx, 12f), Ui.LINE, Ui.dpi(ctx, 1))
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
        buildProgPanel()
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
        bottomWrap = null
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
            if (narrow()) {
                // 좁은 화면: 진행판을 띠 안에 끼우면 띠가 잘린다 → 띠 위에 한 줄로
                val col = Ui.col(ctx)
                bottomWrap = col
                col.addView(panel, LinearLayout.LayoutParams(-1, -2))
                bottomSlot.addView(col, FrameLayout.LayoutParams(-1, -2))
            } else bottomSlot.addView(panel, FrameLayout.LayoutParams(-1, -2))
        }
        panel.setOnTouchListener { _, e -> swipe.onTouchEvent(e); true }
        // 변환 진행판: 쪽 띠가 아래에 있으면 띠 왼쪽에, 옆에 있으면 맨 아래 줄에 크게
        (progPanel.parent as? ViewGroup)?.removeView(progPanel)
        val nar = narrow()
        // 좁으면 왼쪽(단계·막대)을 화면 너비만큼, 넓으면 220dp
        progLeft.layoutParams = if (nar) LinearLayout.LayoutParams(0, -2, 1f) else LinearLayout.LayoutParams(Ui.dpi(ctx, 220), -2)
        progRight.layoutParams = if (nar) LinearLayout.LayoutParams(0, -2, 1.2f).apply { marginStart = Ui.dpi(ctx, 10) }
            else LinearLayout.LayoutParams(-1, -2).apply { marginStart = Ui.dpi(ctx, 10) }
        if (!side && nar) {
            progPanel.orientation = LinearLayout.HORIZONTAL
            bottomWrap?.addView(progPanel, 0, LinearLayout.LayoutParams(-1, -2).apply {
                setMargins(Ui.dpi(ctx, 6), Ui.dpi(ctx, 4), Ui.dpi(ctx, 6), Ui.dpi(ctx, 2))
            })
        } else if (side) {
            progPanel.orientation = LinearLayout.HORIZONTAL
            bottomSlot.addView(progPanel, FrameLayout.LayoutParams(-1, -2))
        } else {
            progLeft.layoutParams = LinearLayout.LayoutParams(-1, -2)
            progRight.layoutParams = LinearLayout.LayoutParams(-1, -2)
            progPanel.orientation = LinearLayout.VERTICAL
            panel.addView(progPanel, 0, LinearLayout.LayoutParams(Ui.dpi(ctx, 250), -2).apply { marginEnd = Ui.dpi(ctx, 8) })
        }
        placeStatus()
    }

    // ───────────── 변환 진행판 ─────────────

    private lateinit var progPanel: LinearLayout
    private lateinit var progTitle: TextView
    private lateinit var progPct: TextView
    private lateinit var progBar: android.widget.ProgressBar
    private lateinit var progDetail: TextView
    private lateinit var progRaw: TextView
    private lateinit var progLeft: LinearLayout
    private lateinit var progRight: LinearLayout
    private var bottomWrap: LinearLayout? = null

    private fun buildProgPanel() {
        val ctx = this
        progPanel = LinearLayout(ctx).apply {
            background = Ui.round(Ui.SURFACE2, Ui.dp(ctx, 12f))
            setPadding(Ui.dpi(ctx, 12), Ui.dpi(ctx, 8), Ui.dpi(ctx, 12), Ui.dpi(ctx, 8))
            visibility = View.GONE
            setOnClickListener { showLog() }
        }
        val head = Ui.row(ctx)
        progTitle = Ui.text(ctx, "", 20f, bold = true)
        progPct = Ui.text(ctx, "", 20f, Ui.ACCENT, bold = true)
        head.addView(progTitle, Ui.lp(0, -2, 1f))
        head.addView(progPct)
        progBar = android.widget.ProgressBar(ctx, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 1000; progressTintList = android.content.res.ColorStateList.valueOf(Ui.ACCENT)
        }
        val left = Ui.col(ctx).apply {
            addView(head)
            addView(progBar, LinearLayout.LayoutParams(-1, Ui.dpi(ctx, 10)).apply { topMargin = Ui.dpi(ctx, 4); bottomMargin = Ui.dpi(ctx, 4) })
        }
        progDetail = Ui.text(ctx, "", 13f, Ui.ON)
        progRaw = Ui.text(ctx, "", 11f, Ui.DIM).apply { isSingleLine = true; ellipsize = android.text.TextUtils.TruncateAt.END }
        val right = Ui.col(ctx).apply { addView(progDetail); addView(progRaw) }
        progLeft = left; progRight = right
        progPanel.addView(left, LinearLayout.LayoutParams(Ui.dpi(ctx, 220), -2))
        progPanel.addView(right, LinearLayout.LayoutParams(-1, -2).apply { marginStart = Ui.dpi(ctx, 10) })
    }

    /** 변환 단계 이름(엔진이 주는 이름) → 짧은 이름과 쉬운 설명 */
    private fun stepInfo(label: String): Pair<String, String> = when {
        label.startsWith("준비") -> "준비" to "사진을 여는 중이에요"
        label.startsWith("용지") -> "종이 펴기" to "종이를 찾아 반듯하게 펴고 그늘을 지워요"
        label.startsWith("수식") -> "수식 찾기" to "수식이 있는 곳을 찾아 읽어요"
        label.startsWith("색") -> "색 나누기" to "글자·선·바탕 색을 나눠요"
        label.startsWith("글자 읽기") -> "글자 읽기" to "줄마다 글자를 읽어요"
        label.startsWith("글꼴") -> "글꼴 찾기" to "원본과 가장 닮은 글꼴을 골라요"
        label.startsWith("다시 읽기") -> "다시 읽기" to "헷갈리는 줄을 한 번 더 읽어요"
        label.startsWith("문맥") -> "낱말 확인" to "읽은 낱말이 말이 되는지 살펴요"
        label.startsWith("도형") -> "도형 그리기" to "상자·선·그림을 다시 그려요"
        else -> label.ifEmpty { "변환" } to "변환하고 있어요"
    }

    private fun updateProgPanel() {
        if (!::progPanel.isInitialized) return
        val cur = current()
        // 보고 있는 쪽이 변환 중이면 그 쪽, 아니면 이 묶음에서 변환 중인 다른 쪽
        val runP = cur?.takeIf { Engine.progress(doc.id, it.id) != null }
            ?: doc.pages.firstOrNull { Engine.progress(doc.id, it.id) != null }
        val waiting = doc.pages.count { it.status == Page.STATUS_QUEUED }
        if (runP == null) { progPanel.visibility = View.GONE; return }
        val (frac, label) = Engine.progress(doc.id, runP.id)!!
        val (name, explain) = stepInfo(label)
        val k = doc.pages.indexOf(runP) + 1
        progPanel.visibility = View.VISIBLE
        progTitle.text = name
        progPct.text = "${(frac * 100).toInt()}%"
        progBar.progress = (frac * 1000).toInt()
        progDetail.text = explain + "\n${k}쪽" + (if (runP !== cur) " (다른 쪽)" else "") + (if (waiting > 0) " · 기다리는 쪽 ${waiting}개" else "")
        progRaw.text = runP.message
    }

    private fun placeStatus() {
        val lp = statusBox.layoutParams as? FrameLayout.LayoutParams ?: return
        val h = when (statusSide) { -1 -> Gravity.START; 1 -> Gravity.END; else -> Gravity.CENTER_HORIZONTAL }
        lp.gravity = Gravity.BOTTOM or h
        lp.marginStart = Ui.dpi(this, 10); lp.marginEnd = Ui.dpi(this, 10)
        statusBox.layoutParams = lp
    }

    // ───────────── 윗줄 늘어놓기(넓은 화면 한 줄 / 좁은 화면 두 줄) ─────────────

    private lateinit var topBox: LinearLayout
    private lateinit var backBtn: View
    private lateinit var modeMenuBtn: android.widget.ImageButton
    private lateinit var colorBtn: LinearLayout
    private lateinit var endBtns: List<View>

    /** 폴드 바깥 화면·보통 폰처럼 좁은 화면(단추가 한 줄에 다 안 들어감) */
    private fun narrow() = resources.configuration.screenWidthDp < 600

    private fun layoutTop() {
        val ctx = this
        val nar = narrow()
        val sz = if (nar) 40 else 44
        val all = listOf(backBtn, titleView, modeMenuBtn, colorBtn, undoBtn, redoBtn) + modeButtons.values + toolButtons.values + endBtns
        for (v in all) (v.parent as? ViewGroup)?.removeView(v)
        topBox.removeAllViews()
        fun row() = Ui.row(ctx).apply { setPadding(Ui.dpi(ctx, 4), Ui.dpi(ctx, 4), Ui.dpi(ctx, 4), Ui.dpi(ctx, 4)) }
        fun put(r: LinearLayout, v: View, s: Int = sz) = r.addView(v, LinearLayout.LayoutParams(Ui.dpi(ctx, s), Ui.dpi(ctx, s)))
        val modes = MODES.map { modeButtons[it.first]!! }
        val tools = toolButtons.values.toList()
        if (nar) {
            // 1줄: ← 제목 [보기] [쪽 추가][저장][더 보기]   2줄: 도구 5개 · 펜 색 · 되돌리기/다시
            titleView.maxWidth = Int.MAX_VALUE
            val r1 = row()
            put(r1, backBtn)
            r1.addView(titleView, Ui.lp(0, -2, 1f))
            put(r1, modeMenuBtn)
            for (v in endBtns) put(r1, v)
            val r2 = row().apply { gravity = Gravity.CENTER }
            for (v in tools) put(r2, v)
            put(r2, colorBtn)
            put(r2, undoBtn); put(r2, redoBtn)
            topBox.addView(r1, Ui.lp(-1, -2))
            topBox.addView(HorizontalScrollView(ctx).apply { isHorizontalScrollBarEnabled = false; isFillViewport = true; addView(r2) }, Ui.lp(-1, -2))
        } else {
            titleView.maxWidth = Ui.dpi(ctx, 200)
            val r = row()
            put(r, backBtn)
            r.addView(titleView, Ui.lp())
            for (v in modes) put(r, v)
            r.addView(sep())
            for (v in tools) put(r, v)
            put(r, colorBtn)
            r.addView(sep())
            put(r, undoBtn); put(r, redoBtn)
            r.addView(sep())
            for (v in endBtns) put(r, v)
            topBox.addView(HorizontalScrollView(ctx).apply { isHorizontalScrollBarEnabled = false; addView(r) }, Ui.lp(-1, -2))
        }
        updateModeButtons()
    }

    /** 좁은 화면의 보기 단추: 재구성·스캔·원본 중 고르기 */
    private fun pickMode(anchor: View) {
        val row = Ui.row(this)
        var pw: android.widget.PopupWindow? = null
        for ((m, res, label) in MODES) row.addView(Ui.icon(this, res, label) { pw?.dismiss(); setViewMode(m) }.also {
            Ui.setActive(it, m == pageView.mode)
        })
        pw = Ui.popup(anchor, row)
    }

    override fun onConfigurationChanged(newConfig: android.content.res.Configuration) {
        super.onConfigurationChanged(newConfig)
        // 다크 모드를 켜고 끄면 색을 다시 골라 화면을 새로 만든다(보던 쪽은 onSaveInstanceState로 이어짐)
        if (Ui.isNight(this) != night) { recreate(); return }
        // 폴드를 접거나 펴면 화면 너비가 바뀐다: 윗줄과 쪽 띠를 다시 늘어놓는다
        if (::topBox.isInitialized) { layoutTop(); applyDock(); onSelectionChanged(selCount) }
    }

    private fun sep() = View(this).apply {
        setBackgroundColor(Ui.LINE)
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
        pageView.setPage(p.pdf(doc), p.scan(doc), p.src(doc), p.widthPx, p.heightPx, mode, Ink.load(p.ink(doc)),
            p.sourcePdf(doc), p.pdfIndex, if (p.kind == Page.KIND_NOTE) p.paper.ifEmpty { "plain" } else "")
        editor.setPage(doc, p)
        shownPage = p.id
        shownStatus = p.stage
        updateModeButtons(); updateCounter(); updateStatus(); updateUndo(); highlightStrip()
        // 고치기 준비: 이 쪽의 글꼴(쓰인 글자만 남긴 것)을 뒤에서 미리 만들어 기억해 둔다 → 첫 고치기부터 빠르게
        if (p.done && p.svg(doc).exists() && warmed.add(p.id)) {
            val dir = p.dir(doc)
            Engine.background({ Pipeline.warmEdit(this, dir) }) {}
        }
        if (p.done && p.spread > 0 && !p.spreadAsked) askSplit(p)
    }
    private val warmed = HashSet<String>()

    /** 펼친 책 두 쪽으로 보이는 쪽: 왼쪽·오른쪽으로 나눌지 한 번 묻는다 */
    private fun askSplit(p: Page) {
        p.spreadAsked = true
        Store.save(doc)
        AlertDialog.Builder(this).setTitle("두 쪽으로 나눌까요?")
            .setMessage("이 사진은 책처럼 두 쪽이 펼쳐진 것 같아요. 왼쪽과 오른쪽을 따로 쪽으로 나눠 다시 변환할까요?\n\n" +
                "나누면 이 쪽 대신 두 쪽이 들어갑니다(이 쪽에 한 필기·고친 내용은 옮겨지지 않아요).")
            .setPositiveButton("두 쪽으로 나누기") { _, _ -> splitPage(p) }
            .setNegativeButton("그대로 두기", null).show()
    }

    private fun splitPage(p: Page) {
        val scan = p.scan(doc)
        val frac = p.spread
        Engine.background({
            val bmp = android.graphics.BitmapFactory.decodeFile(scan.path) ?: return@background null
            val sx = (bmp.width * frac).toInt().coerceIn(1, bmp.width - 1)
            val parts = listOf(android.graphics.Bitmap.createBitmap(bmp, 0, 0, sx, bmp.height),
                android.graphics.Bitmap.createBitmap(bmp, sx, 0, bmp.width - sx, bmp.height))
            parts.mapIndexed { k, b ->
                File(cacheDir, "split_${System.currentTimeMillis()}_$k.jpg").also { f ->
                    f.outputStream().use { b.compress(android.graphics.Bitmap.CompressFormat.JPEG, 95, it) }
                    b.recycle()
                }
            }.also { bmp.recycle() }
        }) { got ->
            val files = got ?: run { Ui.toast(this, "스캔 그림을 읽지 못해 나누지 못했습니다"); return@background }
            val at = doc.pages.indexOf(p)
            if (at < 0) { files.forEach { it.delete() }; return@background }
            val a = Store.addPage(doc, files[0], at + 1)
            val b = Store.addPage(doc, files[1], at + 2)
            a.flat = true; b.flat = true   // 이미 편 스캔의 반쪽: 다시 종이를 찾지 않는다(안쪽 상자를 종이로 잘라 도형이 빠지던 것)
            files.forEach { it.delete() }
            Store.deletePage(doc, p)
            // 나눈 두 쪽을 한 묶음으로 대기 줄 맨 앞에(왼쪽 → 오른쪽 차례). 앞에 넣으므로 오른쪽을 먼저 넣는다
            Engine.enqueue(this, doc, b, front = true)
            Engine.enqueue(this, doc, a, front = true)
            refreshStrip()
            showPage(at)
            Ui.toast(this, "두 쪽으로 나눴습니다 — 변환은 뒤에서 이어집니다")
        }
    }

    private fun setViewMode(m: PageView.Mode) {
        val p = current() ?: return
        if (m == PageView.Mode.VECTOR && !p.done) {
            Ui.toast(this, if (p.isSheet) "이 쪽은 변환하지 않은 쪽입니다 — PDF 쪽은 '더 보기 → 재구성하기'로 변환할 수 있습니다"
                else "재구성은 아직 변환 중입니다 — 스캔 보기에서 먼저 필기할 수 있습니다"); return
        }
        if (m == PageView.Mode.PHOTO && p.kind == Page.KIND_NOTE) return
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
        if (!::pageView.isInitialized) return
        for ((m, b) in modeButtons) Ui.setActive(b, m == pageView.mode)
        if (::modeMenuBtn.isInitialized) MODES.firstOrNull { it.first == pageView.mode }?.let { modeMenuBtn.setImageResource(it.second) }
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
            prog != null && !p.scannable -> ""   // 진행은 아래 진행판에 크게 보인다
            prog != null -> "스캔 보기에서 먼저 필기할 수 있어요"
            p.status == Page.STATUS_DONE && pageView.tool == PageView.TOOL_SELECT ->
                "글자나 도형을 톡 눌러 고르세요 · 펜으로 끌면 여러 글자 · 고른 것을 끌어 옮기기"
            p.status == Page.STATUS_DONE && pageView.mode == PageView.Mode.PHOTO -> "찍은 사진 그대로 — 확대해서 흔들림·초점을 확인하세요"
            p.status == Page.STATUS_DONE && pageView.mode == PageView.Mode.SCAN -> "스캔 보기 — 이 쪽은 PDF에 사진으로 들어갑니다"
            p.status == Page.STATUS_DONE -> p.message
            else -> p.message.ifEmpty { "변환 대기 중" }
        }
        status.text = text
        statusBox.visibility = if (text.isEmpty()) View.GONE else View.VISIBLE
        progress.visibility = View.GONE
        updateProgPanel()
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
        Page.STATUS_DONE, Page.STATUS_SHEET -> ""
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
        "검정" to Color.BLACK, "남색" to 0xFF1B2A6B.toInt(), "파랑" to 0xFF1A4FD6.toInt(), "하늘" to 0xFF1C9CD8.toInt(),
        "빨강" to 0xFFD62828.toInt(), "분홍" to 0xFFE64980.toInt(), "주황" to 0xFFE8590C.toInt(), "갈색" to 0xFF8B5A2B.toInt(),
        "초록" to 0xFF2B8A3E.toInt(), "청록" to 0xFF0C8599.toInt(), "보라" to 0xFF7048E8.toInt(), "회색" to 0xFF868E96.toInt(),
    )
    private val hlColors = listOf(
        "노랑" to 0xFFFFD400.toInt(), "연두" to 0xFF8CE99A.toInt(), "하늘" to 0xFF74C0FC.toInt(), "분홍" to 0xFFFFA8D8.toInt(),
        "주황" to 0xFFFFC078.toInt(), "보라" to 0xFFD0BFFF.toInt(),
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
        if (pageView.tool == PageView.TOOL_ERASER) { pickEraser(anchor); return }
        val hl = pageView.tool == PageView.TOOL_HL
        val list = if (hl) hlColors else colors
        val cur = if (hl) pageView.hlColor else pageView.penColor
        val box = Ui.col(this).apply { setPadding(Ui.dpi(context, 6), Ui.dpi(context, 4), Ui.dpi(context, 6), Ui.dpi(context, 4)) }
        var pw: android.widget.PopupWindow? = null
        // 색: 여섯 개씩 두 줄
        for (chunk in list.chunked(6)) {
            val row = Ui.row(this)
            for ((_, c) in chunk) row.addView(Ui.swatch(this, c, c == cur) {
                if (hl) pageView.hlColor = c else pageView.penColor = c
                updateColorButton(); pw?.dismiss()
            })
            box.addView(row)
        }
        val row2 = Ui.row(this).apply { setPadding(0, Ui.dpi(context, 6), 0, 0) }
        val ws = if (hl) listOf(14f, 20f, 28f, 38f, 52f) else listOf(1.5f, 2.2f, 3f, 4.5f, 7f, 11f)
        val curW = if (hl) pageView.hlWidth else pageView.penWidth
        for (w in ws) row2.addView(Ui.widthDot(this, if (hl) w / 4f else w, cur or 0xFF000000.toInt(), w == curW) {
            if (hl) pageView.hlWidth = w else pageView.penWidth = w
            pw?.dismiss()
        })
        box.addView(row2)
        // 굵기를 마음대로: 끌어서 정한다
        val lab = Ui.text(this, "", 12f, Ui.DIM)
        val maxW = if (hl) 80f else 20f
        val minW = if (hl) 8f else 0.8f
        fun show(w: Float) { lab.text = "굵기 ${"%.1f".format(w)}" }
        show(curW)
        val bar = android.widget.SeekBar(this).apply {
            max = 100
            progress = (((curW - minW) / (maxW - minW)) * 100).toInt().coerceIn(0, 100)
            setOnSeekBarChangeListener(object : android.widget.SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(s: android.widget.SeekBar?, v: Int, fromUser: Boolean) {
                    if (!fromUser) return
                    val w = minW + (maxW - minW) * v / 100f
                    if (hl) pageView.hlWidth = w else pageView.penWidth = w
                    show(w)
                }
                override fun onStartTrackingTouch(s: android.widget.SeekBar?) {}
                override fun onStopTrackingTouch(s: android.widget.SeekBar?) {}
            })
        }
        box.addView(lab)
        box.addView(bar, LinearLayout.LayoutParams(Ui.dpi(this, 260), -2))
        pw = Ui.popup(anchor, box)
    }

    /** 지우개: 닿은 획 통째로 / 닿은 부분만 */
    private fun pickEraser(anchor: View) {
        val row = Ui.row(this).apply { setPadding(Ui.dpi(context, 8), Ui.dpi(context, 6), Ui.dpi(context, 8), Ui.dpi(context, 6)) }
        var pw: android.widget.PopupWindow? = null
        row.addView(Ui.chip(this, "획 통째로", !pageView.partialErase) { pageView.partialErase = false; pw?.dismiss() },
            Ui.lp().apply { marginEnd = Ui.dpi(this@DocActivity, 6) })
        row.addView(Ui.chip(this, "닿은 부분만", pageView.partialErase) { pageView.partialErase = true; pw?.dismiss() })
        pw = Ui.popup(anchor, row)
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
    override fun onSelectDoubleTap(x: Float, y: Float) = editor.editAt(x, y)

    private fun saveTools() {
        getPreferences(MODE_PRIVATE).edit()
            .putInt("penColor", pageView.penColor).putFloat("penWidth", pageView.penWidth)
            .putInt("hlColor", pageView.hlColor).putFloat("hlWidth", pageView.hlWidth)
            .putBoolean("finger", pageView.fingerDraws).putInt("tool", pageView.tool)
            .putBoolean("partialErase", pageView.partialErase).apply()
    }

    private fun restoreTools() {
        val pr = getPreferences(MODE_PRIVATE)
        pageView.penColor = pr.getInt("penColor", Color.BLACK)
        pageView.penWidth = pr.getFloat("penWidth", 3f)
        pageView.hlColor = pr.getInt("hlColor", 0xFFFFD400.toInt())
        pageView.hlWidth = pr.getFloat("hlWidth", 28f)
        pageView.fingerDraws = pr.getBoolean("finger", false)
        pageView.partialErase = pr.getBoolean("partialErase", false)
        setTool(pr.getInt("tool", PageView.TOOL_PEN).let { if (it == PageView.TOOL_SELECT) PageView.TOOL_PEN else it })
    }

    override fun onInkChanged() {
        updateUndo()
        main.removeCallbacks(saveInk)
        main.postDelayed(saveInk, 600)
    }

    private var selCount = 0

    override fun onSelectionChanged(count: Int) {
        selCount = count
        selBar.visibility = if (count > 0) View.VISIBLE else View.GONE
        selLabel.text = if (narrow()) "${count}개" else "${count}개 선택 — 끌어서 옮기기"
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
            Triple(R.drawable.ic_photo_camera, "스캔하기(카메라)") { takePhoto() },
            Triple(R.drawable.ic_photo_library, "사진 가져오기") { importPhotos() },
            Triple(R.drawable.ic_picture_as_pdf, "PDF 불러오기") { importPdf() },
            Triple(R.drawable.ic_add, "빈 노트 쪽") { addNote() },
        ))
    }

    /** 빈 노트 쪽: 속지를 고르면 지금 쪽 뒤에 넣는다 */
    private fun addNote() {
        val kinds = listOf("plain" to "무지", "lined" to "줄 노트", "grid" to "모눈", "dot" to "점")
        Ui.choose(this, "속지", kinds.map { it.second }) { k ->
            saveInkNow()
            val at = if (doc.pages.isEmpty()) 0 else index + 1
            Store.addNotePage(doc, kinds[k].first, at)
            refreshStrip()
            showPage(at)
        }
    }

    private fun importPdf() {
        val i = Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("application/pdf")
        try { startActivityForResult(i, REQ_PDF) } catch (e: Exception) { Ui.toast(this, "파일을 고를 수 없습니다") }
    }

    /** PDF의 모든 쪽을 '변환하지 않은 쪽'으로 넣는다. 화면에는 원본 PDF를 그대로 그리고, 필기할 수 있다. */
    private fun loadPdf(u: Uri) {
        val name = "pdf_${Store.newId()}.pdf"
        val dst = File(doc.dir, name)
        val dlg = AlertDialog.Builder(this).setMessage("PDF 불러오는 중…").setCancelable(false).show()
        val firstNew = doc.pages.size
        Engine.background({
            try {
                contentResolver.openInputStream(u)?.use { i -> dst.outputStream().use { i.copyTo(it) } }
                var n = 0
                android.os.ParcelFileDescriptor.open(dst, android.os.ParcelFileDescriptor.MODE_READ_ONLY).use { fd ->
                    android.graphics.pdf.PdfRenderer(fd).use { r ->
                        for (k in 0 until r.pageCount) {
                            r.openPage(k).use { pg ->
                                // 긴 변 2400px(재구성할 때 쓰는 크기와 같게: 필기 좌표가 어긋나지 않게)
                                val s = 2400f / maxOf(pg.width, pg.height)
                                val bmp = Bitmap.createBitmap((pg.width * s).toInt(), (pg.height * s).toInt(), Bitmap.Config.ARGB_8888)
                                bmp.eraseColor(Color.WHITE)
                                pg.render(bmp, null, null, android.graphics.pdf.PdfRenderer.Page.RENDER_MODE_FOR_PRINT)
                                Store.addPdfPage(doc, name, k, bmp, pg.width, pg.height)
                                bmp.recycle()
                                n++
                                runOnUiThread { dlg.setMessage("PDF 불러오는 중… ${k + 1} / ${r.pageCount}쪽") }
                            }
                        }
                    }
                }
                "ok:$n"
            } catch (e: Throwable) {
                "err:${e.message ?: e}"
            }
        }) { r ->
            dlg.dismiss()
            if (r.startsWith("err:")) { Ui.toast(this, "PDF를 읽지 못했습니다: " + r.removePrefix("err:")); dropIfEmpty(); return@background }
            // 새 문서이고 이름을 아직 안 바꿨으면 PDF 파일 이름을 문서 이름으로
            if (firstNew == 0 && Store.isAutoTitle(doc.title)) {
                displayName(this, u)?.substringBeforeLast('.')?.trim()?.takeIf { it.isNotEmpty() }?.let {
                    doc.title = it; Store.save(doc); titleView.text = it
                }
            }
            refreshStrip()
            showPage(firstNew)
            Ui.toast(this, "PDF ${r.removePrefix("ok:")}쪽을 넣었습니다 — 바로 필기할 수 있어요")
        }
    }

    /** 스캔 전용 카메라(실시간 종이 찾기·자동 찍기·여러 장). 쓸 수 없으면 기기의 카메라 앱으로. */
    private fun takePhoto() {
        try {
            startActivityForResult(Intent(this, ScanCameraActivity::class.java), REQ_SCAN)
        } catch (e: Exception) {
            takeSystemPhoto()
        }
    }

    private fun takeSystemPhoto() {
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

    /** 예시: 시험용 가짜 사진을 모두 한 번에 쪽으로 넣는다(동아리 전단 + assets/samples — dev/tests/make_samples.py가 만든 것).
     *  시험지·영어·수학·코드·슬라이드·손글씨·시간표·신문·도형·영수증·메모지를 책상·흰 바탕·휜 종이·복사본·멀리서·화면 캡처로. */
    private fun addSample() {
        val names = listOf("sample_photo.jpg") + (assets.list("samples")?.sorted()?.map { "samples/$it" } ?: emptyList())
        if (doc.pages.isEmpty() && Store.isAutoTitle(doc.title) && names.size > 1) {
            doc.title = "예시 모음"; Store.save(doc); titleView.text = doc.title
        }
        val first = doc.pages.size
        for ((k, n) in names.withIndex()) {
            val f = File(cacheDir, "sample_$k.jpg")
            try {
                assets.open(n).use { i -> f.outputStream().use { i.copyTo(it) } }
                val p = Store.addPage(doc, f)
                Engine.enqueue(this, doc, p)
            } catch (e: Exception) {
                Ui.toast(this, "예시 $n 을 넣지 못했습니다: ${e.message}")
            } finally { f.delete() }
        }
        refreshStrip()
        showPage(first)
        Ui.toast(this, "예시 ${names.size}쪽을 넣었습니다 — 변환은 뒤에서 차례로 이어집니다")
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
            REQ_SCAN -> {
                if (resultCode == RESULT_FIRST_USER) { takeSystemPhoto(); return }   // 카메라 권한이 없거나 열 수 없음
                val files = data?.getStringArrayListExtra(ScanCameraActivity.EXTRA_FILES)
                if (resultCode != RESULT_OK || files.isNullOrEmpty()) { dropIfEmpty(); return }
                for (path in files) {
                    val f = File(path)
                    if (f.exists() && f.length() > 0) {
                        val p = Store.addPage(doc, f)
                        // 무음 찍기의 이어 찍은 장들(대표_b1.jpg …) → 쪽 폴더의 burst_1.jpg …(엔진이 겹쳐 잡음을 줄인다)
                        // (손실 없는 원본 대표_bK.yuv → burst_K.yuv. 엔진이 합친 뒤 merged.jpg 하나만 남기고 지운다)
                        for (k in 0..31) for (ext in arrayOf("yuv", "jpg")) {
                            val b = File(f.parentFile, f.nameWithoutExtension + "_b$k.$ext")
                            if (!b.exists()) continue
                            val dst = File(p.dir(doc), "burst_$k.$ext")
                            if (!b.renameTo(dst)) { b.copyTo(dst, overwrite = true); b.delete() }
                        }
                        // 카메라 화면에 보였던 종이 사각형 → quad.txt(엔진이 이 사각형대로 자르는 것을 바탕으로 삼는다)
                        File(f.parentFile, f.nameWithoutExtension + "_quad.txt").let { qf ->
                            if (qf.exists()) { qf.copyTo(File(p.dir(doc), "quad.txt"), overwrite = true); qf.delete() }
                        }
                        Engine.enqueue(this, doc, p)
                        f.delete()
                    }
                }
                refreshStrip()
                showPage(doc.pages.size - 1)
                Ui.toast(this, "${files.size}쪽을 넣었습니다 — 변환은 뒤에서 이어집니다")
            }
            REQ_PDF -> {
                val u = data?.data
                if (resultCode != RESULT_OK || u == null) { dropIfEmpty(); return }
                loadPdf(u)
            }
            REQ_IMPORT -> {
                if (resultCode != RESULT_OK || data == null) { dropIfEmpty(); return }
                val uris = ArrayList<Uri>()
                data.clipData?.let { c -> for (k in 0 until c.itemCount) uris.add(c.getItemAt(k).uri) }
                if (uris.isEmpty()) data.data?.let { uris.add(it) }
                // 새 문서이고 이름을 아직 안 바꿨으면 (첫) 사진 파일 이름을 문서 이름으로(저장할 때 이 이름을 쓴다)
                if (doc.pages.isEmpty() && Store.isAutoTitle(doc.title)) {
                    uris.firstOrNull()?.let { displayName(this, it) }?.substringBeforeLast('.')?.trim()
                        ?.takeIf { it.isNotEmpty() }?.let { doc.title = it; Store.save(doc); titleView.text = it }
                }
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
            if (pageView.canPaste() && p.scannable) items += Triple(R.drawable.ic_content_copy, "필기 붙여넣기") {
                if (pageView.tool != PageView.TOOL_LASSO) setTool(PageView.TOOL_LASSO)
                pageView.paste(); updateUndo()
            }
            if (p.done) {
                items += Triple(R.drawable.ic_text_fields, "글 모아 보기") { editor.showAllText() }
                items += Triple(R.drawable.ic_spellcheck, "문맥 검사") { editor.showContext() }
            }
            if (p.kind != Page.KIND_NOTE) items += Triple(R.drawable.ic_refresh, if (p.isSheet && !p.done) "재구성하기(편집 가능하게)" else "다시 변환") { reconvert(p) }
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
        const val REQ_PDF = 3
        const val REQ_SCAN = 4
        val MODES = listOf(Triple(PageView.Mode.VECTOR, R.drawable.ic_format_shapes, "재구성 보기"),
            Triple(PageView.Mode.SCAN, R.drawable.ic_document_scanner, "스캔 보기(보정한 사진)"),
            Triple(PageView.Mode.PHOTO, R.drawable.ic_image, "원본 사진 보기"))
        const val START_PDF = "pdf"
        const val START_NOTE = "note"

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
