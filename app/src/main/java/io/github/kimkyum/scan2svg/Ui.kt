package io.github.kimkyum.scan2svg

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.content.res.ColorStateList
import android.widget.Button
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.PopupWindow
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.core.content.FileProvider
import java.io.File

/** 화면을 코드로 짜기 위한 작은 도구들(색, 단추, 공유). */
object Ui {
    // 앱 아이콘(dev/make_icon.py)과 같은 색: 낮에는 아주 옅은 베이지 종이 + 검은 펜, 다크 모드에서는 아주 짙은 회색 + 베이지 펜.
    // 거의 한 가지 색. 테두리는 손으로 그은 듯한 펜 선(SketchBox). 화면을 만들기 전에 applyTheme(ctx)로 낮/밤을 고른다.
    @JvmField var BG = 0xFFF7F2E8.toInt()        // 바탕(아이콘 바탕과 같은 옅은 베이지)
    @JvmField var SURFACE = 0xFFF0E9DB.toInt()   // 윗줄·쪽 띠
    @JvmField var SURFACE2 = 0xFFE7DECB.toInt()  // 단추·칸
    @JvmField var ON = 0xFF1A1A1A.toInt()        // 글자·아이콘(펜 잉크)
    @JvmField var DIM = 0xFF6B6459.toInt()       // 흐린 글자
    @JvmField var ACCENT = 0xFF1A1A1A.toInt()    // 켜진 것: 잉크로 칠함
    @JvmField var ON_ACCENT = 0xFFF7F2E8.toInt() // 켜진 것 위의 글자
    @JvmField var DANGER = 0xFF9A2F24.toInt()
    @JvmField var LINE = 0xFF1A1A1A.toInt()      // 테두리 펜 선
    @JvmField var BRASS = 0xFF1A1A1A.toInt()     // 진행 막대(잉크색)
    @JvmField var DESK = 0xFFE4DBC8.toInt()      // 쪽(흰 종이) 둘레
    @JvmField var NIGHT = false

    fun isNight(ctx: Context) =
        (ctx.resources.configuration.uiMode and android.content.res.Configuration.UI_MODE_NIGHT_MASK) ==
            android.content.res.Configuration.UI_MODE_NIGHT_YES

    /** 낮/밤 색을 고른다(각 화면 onCreate 맨 앞에서). */
    fun applyTheme(ctx: Context) {
        NIGHT = isNight(ctx)
        if (NIGHT) {
            BG = 0xFF1C1C1C.toInt(); SURFACE = 0xFF232323.toInt(); SURFACE2 = 0xFF2C2C2C.toInt()
            ON = 0xFFE8DDC7.toInt(); DIM = 0xFF9E9584.toInt(); ACCENT = 0xFFE8DDC7.toInt(); ON_ACCENT = 0xFF1C1C1C.toInt()
            DANGER = 0xFFE09A8C.toInt(); LINE = 0xFFE8DDC7.toInt(); BRASS = 0xFFE8DDC7.toInt(); DESK = 0xFF141414.toInt()
        } else {
            BG = 0xFFF7F2E8.toInt(); SURFACE = 0xFFF0E9DB.toInt(); SURFACE2 = 0xFFE7DECB.toInt()
            ON = 0xFF1A1A1A.toInt(); DIM = 0xFF6B6459.toInt(); ACCENT = 0xFF1A1A1A.toInt(); ON_ACCENT = 0xFFF7F2E8.toInt()
            DANGER = 0xFF9A2F24.toInt(); LINE = 0xFF1A1A1A.toInt(); BRASS = 0xFF1A1A1A.toInt(); DESK = 0xFFE4DBC8.toInt()
        }
    }

    /**
     * 손으로 그은 펜 선 테두리(아이콘과 같은 느낌): 둥근 사각형을 따라가되 조금 흔들리고,
     * 한 모서리에서 선 끝이 살짝 삐져나간다. 모양은 크기로 정해지는 난수라 다시 그려도 그대로.
     */
    class SketchBox(private val fill: Int, private val radius: Float, private val stroke: Int, private val strokeW: Float) :
        android.graphics.drawable.Drawable() {
        private val fillPaint = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply { color = fill }
        private val pen = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply {
            color = stroke; style = android.graphics.Paint.Style.STROKE; strokeWidth = strokeW
            strokeCap = android.graphics.Paint.Cap.ROUND; strokeJoin = android.graphics.Paint.Join.ROUND
        }
        private var path = android.graphics.Path()
        private val rect = android.graphics.RectF()

        override fun onBoundsChange(b: android.graphics.Rect) {
            super.onBoundsChange(b)
            val inset = strokeW
            rect.set(b.left + inset, b.top + inset, b.right - inset, b.bottom - inset)
            val r = minOf(radius, rect.height() / 2, rect.width() / 2)
            val rnd = java.util.Random((b.width() * 31 + b.height()).toLong())
            // 둥근 사각형 둘레를 점으로 따라가며 아주 조금씩 흔든다
            val pts = ArrayList<FloatArray>()
            fun arc(cx: Float, cy: Float, a0: Double) {
                for (k in 0..6) {
                    val a = a0 + Math.PI / 2 * k / 6
                    pts.add(floatArrayOf(cx + (r * Math.cos(a)).toFloat(), cy + (r * Math.sin(a)).toFloat()))
                }
            }
            arc(rect.right - r, rect.top + r, -Math.PI / 2)
            arc(rect.right - r, rect.bottom - r, 0.0)
            arc(rect.left + r, rect.bottom - r, Math.PI / 2)
            arc(rect.left + r, rect.top + r, Math.PI)
            val p = android.graphics.Path()
            val amp = strokeW * 0.55f
            var first = true
            var sx = 0f; var sy = 0f
            for (q in pts) {
                val x = q[0] + (rnd.nextFloat() - 0.5f) * amp
                val y = q[1] + (rnd.nextFloat() - 0.5f) * amp
                if (first) { p.moveTo(x, y); sx = x; sy = y; first = false } else p.lineTo(x, y)
            }
            // 처음 자리를 조금 지나쳐서 끝낸다(펜을 휙 뗀 느낌)
            p.lineTo(sx + strokeW * 2.2f, sy + (rnd.nextFloat() - 0.5f) * amp)
            path = p
        }

        override fun draw(c: android.graphics.Canvas) {
            if (android.graphics.Color.alpha(fill) > 0) {
                val r = minOf(radius, rect.height() / 2, rect.width() / 2)
                c.drawRoundRect(rect, r, r, fillPaint)
            }
            if (strokeW > 0) c.drawPath(path, pen)
        }
        override fun setAlpha(alpha: Int) { fillPaint.alpha = alpha; pen.alpha = alpha }
        override fun setColorFilter(cf: android.graphics.ColorFilter?) { fillPaint.colorFilter = cf; pen.colorFilter = cf }
        @Deprecated("Deprecated in Java")
        override fun getOpacity() = android.graphics.PixelFormat.TRANSLUCENT
    }

    /** 제목에 쓰는 바탕체(명조) 느낌 글꼴 */
    val SERIF_BOLD: Typeface get() = Typeface.create(Typeface.SERIF, Typeface.BOLD)

    fun dp(ctx: Context, v: Float) = v * ctx.resources.displayMetrics.density
    fun dpi(ctx: Context, v: Int) = (v * ctx.resources.displayMetrics.density + 0.5f).toInt()

    /** 둥근 칸. 테두리가 있으면 손으로 그은 펜 선(SketchBox)으로. */
    fun round(color: Int, radius: Float, stroke: Int = 0, strokeW: Int = 0): android.graphics.drawable.Drawable =
        if (strokeW > 0) SketchBox(color, radius, stroke, strokeW * 1.35f)
        else GradientDrawable().apply { setColor(color); cornerRadius = radius }

    fun text(ctx: Context, s: String, size: Float = 15f, color: Int = ON, bold: Boolean = false) = TextView(ctx).apply {
        text = s; textSize = size; setTextColor(color)
        if (bold) typeface = Typeface.DEFAULT_BOLD
    }

    /** kind: 0 채움(강조), 1 옅은 채움, 2 테두리 */
    fun button(ctx: Context, label: String, kind: Int = 1, onClick: (View) -> Unit): Button = Button(ctx).apply {
        text = label
        isAllCaps = false
        textSize = 14f
        stateListAnimator = null
        minHeight = 0; minimumHeight = 0; minWidth = 0; minimumWidth = 0
        val r = dp(ctx, 22f)
        val (bg, fg) = when (kind) {
            0 -> ACCENT to ON_ACCENT
            1 -> SURFACE2 to ON
            else -> Color.TRANSPARENT to ACCENT
        }
        background = round(bg, r, if (kind == 0) ACCENT else LINE, dpi(ctx, 1))
        setTextColor(fg)
        val ph = dpi(ctx, 16); val pv = dpi(ctx, 9)
        setPadding(ph, pv, ph, pv)
        setOnClickListener(onClick)
    }

    /** 도구 단추(눌림 상태 표시) */
    fun toolButton(ctx: Context, label: String, onClick: (View) -> Unit): Button = button(ctx, label, 1, onClick).apply {
        val ph = dpi(ctx, 12); val pv = dpi(ctx, 7)
        setPadding(ph, pv, ph, pv)
        textSize = 14f
    }

    fun setActive(b: View, on: Boolean) {
        val ctx = b.context
        (b as? Button)?.let {
            it.background = round(if (on) ACCENT else SURFACE2, dp(ctx, 18f), if (on) ACCENT else LINE, dpi(ctx, 1))
            it.setTextColor(if (on) ON_ACCENT else ON)
        }
        (b as? ImageButton)?.let {
            it.background = round(if (on) ACCENT else Color.TRANSPARENT, dp(ctx, 12f))
            it.imageTintList = ColorStateList.valueOf(if (on) ON_ACCENT else ON)
        }
    }

    /** 아이콘 단추. 길게 누르면(또는 펜을 올리면) 이름이 뜬다. */
    fun icon(ctx: Context, res: Int, desc: String, size: Int = 44, onClick: (View) -> Unit): ImageButton = ImageButton(ctx).apply {
        setImageResource(res)
        imageTintList = ColorStateList.valueOf(ON)
        background = round(Color.TRANSPARENT, dp(ctx, 12f))
        scaleType = ImageView.ScaleType.CENTER
        contentDescription = desc
        if (android.os.Build.VERSION.SDK_INT >= 26) tooltipText = desc
        val p = dpi(ctx, 8)
        setPadding(p, p, p, p)
        layoutParams = LinearLayout.LayoutParams(dpi(ctx, size), dpi(ctx, size))
        setOnClickListener(onClick)
    }

    /** 아이콘 + 짧은 이름(내보내기 고르기 등에 쓰는 큰 칸). 켜고 끌 수 있다. */
    fun tile(ctx: Context, res: Int, label: String, on: Boolean = false, onClick: (View) -> Unit): LinearLayout = col(ctx).apply {
        gravity = Gravity.CENTER
        val p = dpi(ctx, 8)
        setPadding(p, p, p, p)
        addView(ImageView(ctx).apply {
            setImageResource(res)
            layoutParams = LinearLayout.LayoutParams(dpi(ctx, 28), dpi(ctx, 28))
        })
        addView(text(ctx, label, 12f).apply { gravity = Gravity.CENTER; setPadding(0, dpi(ctx, 4), 0, 0) })
        setOnClickListener(onClick)
        setTileOn(this, on)
    }

    fun setTileOn(t: LinearLayout, on: Boolean) {
        val ctx = t.context
        t.isSelected = on
        t.background = round(if (on) ACCENT else SURFACE2, dp(ctx, 14f), if (on) ACCENT else LINE, dpi(ctx, 1))
        (t.getChildAt(0) as? ImageView)?.imageTintList = ColorStateList.valueOf(if (on) ON_ACCENT else ON)
        (t.getChildAt(1) as? TextView)?.setTextColor(if (on) ON_ACCENT else ON)
    }

    /** 단추 아래에 작은 창(색 고르기·굵기 고르기 등)을 띄운다. */
    fun popup(anchor: View, content: View): PopupWindow {
        val ctx = anchor.context
        val box = LinearLayout(ctx).apply {
            background = round(BG, dp(ctx, 16f), LINE, dpi(ctx, 1))
            val p = dpi(ctx, 10)
            setPadding(p, p, p, p)
            addView(content)
        }
        return PopupWindow(box, ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, true).apply {
            elevation = dp(ctx, 8f)
            isOutsideTouchable = true
            showAsDropDown(anchor, 0, dpi(ctx, 4))
        }
    }

    /** 색 동그라미 */
    fun swatch(ctx: Context, color: Int, selected: Boolean, onClick: (View) -> Unit): View = View(ctx).apply {
        val d = GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(color)
            setStroke(dpi(ctx, if (selected) 3 else 1), if (selected) ACCENT else LINE)
        }
        background = d
        contentDescription = String.format("#%06X", color and 0xFFFFFF)
        layoutParams = LinearLayout.LayoutParams(dpi(ctx, 36), dpi(ctx, 36)).apply { setMargins(dpi(ctx, 4), dpi(ctx, 4), dpi(ctx, 4), dpi(ctx, 4)) }
        setOnClickListener(onClick)
    }

    /** 굵기 점(실제 굵기를 그림으로 보여 준다) */
    fun widthDot(ctx: Context, px: Float, color: Int, selected: Boolean, onClick: (View) -> Unit): View = LinearLayout(ctx).apply {
        gravity = Gravity.CENTER
        background = round(if (selected) ACCENT else Color.TRANSPARENT, dp(ctx, 12f))
        layoutParams = LinearLayout.LayoutParams(dpi(ctx, 44), dpi(ctx, 44)).apply { setMargins(dpi(ctx, 2), 0, dpi(ctx, 2), 0) }
        val d = (dp(ctx, 4f) + px * dp(ctx, 1.6f)).toInt().coerceAtMost(dpi(ctx, 34))
        addView(View(ctx).apply {
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(if (selected) ON_ACCENT else color) }
            layoutParams = LinearLayout.LayoutParams(d, d)
        })
        setOnClickListener(onClick)
    }

    /** 아이콘 칸들을 바둑판으로 늘어놓은 창(메뉴 대신) */
    fun sheet(a: Activity, title: String, entries: List<Triple<Int, String, () -> Unit>>) {
        val grid = android.widget.GridLayout(a).apply {
            // 좁은 화면(폴드 바깥 화면 등)에서 칸이 잘리지 않게: 들어가는 만큼만 한 줄에
            columnCount = ((a.resources.configuration.screenWidthDp - 72) / 88).coerceIn(2, 4)
            val p = dpi(a, 12)
            setPadding(p, dpi(a, 4), p, p)
        }
        var dlg: AlertDialog? = null
        for ((res, label, act) in entries) {
            val t = tile(a, res, label) { dlg?.dismiss(); act() }
            grid.addView(t, android.widget.GridLayout.LayoutParams().apply {
                width = dpi(a, 80); height = dpi(a, 80)
                setMargins(dpi(a, 4), dpi(a, 4), dpi(a, 4), dpi(a, 4))
            })
        }
        dlg = AlertDialog.Builder(a, R.style.Scanote_Dialog).setTitle(title)
            .setView(android.widget.ScrollView(a).apply { addView(grid) }).show()
    }

    /** 칩(작은 켜고 끄는 단추) */
    fun chip(ctx: Context, label: String, on: Boolean, onClick: (View) -> Unit): Button = button(ctx, label, 1, onClick).apply {
        val ph = dpi(ctx, 12); val pv = dpi(ctx, 6)
        setPadding(ph, pv, ph, pv)
        textSize = 13f
        setActive(this, on)
    }

    fun row(ctx: Context, gravity: Int = Gravity.CENTER_VERTICAL) = LinearLayout(ctx).apply {
        orientation = LinearLayout.HORIZONTAL; this.gravity = gravity
    }

    fun col(ctx: Context) = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }

    fun lp(w: Int = ViewGroup.LayoutParams.WRAP_CONTENT, h: Int = ViewGroup.LayoutParams.WRAP_CONTENT, weight: Float = 0f,
           margin: Int = 0) = LinearLayout.LayoutParams(w, h, weight).apply { setMargins(margin, margin, margin, margin) }

    fun toast(ctx: Context, s: String) = Toast.makeText(ctx, s, Toast.LENGTH_LONG).show()

    fun choose(ctx: Context, title: String, items: List<String>, pick: (Int) -> Unit) {
        AlertDialog.Builder(ctx).setTitle(title).setItems(items.toTypedArray()) { _, i -> pick(i) }.show()
    }

    fun uriFor(ctx: Context, f: File): Uri = FileProvider.getUriForFile(ctx, ctx.packageName + ".files", f)

    /** 다른 앱으로 보내기·열기 */
    fun share(a: Activity, f: File, mime: String) {
        val i = Intent(Intent.ACTION_SEND).setType(mime)
            .putExtra(Intent.EXTRA_STREAM, uriFor(a, f))
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        a.startActivity(Intent.createChooser(i, "보내기"))
    }

    fun open(a: Activity, f: File, mime: String) {
        val i = Intent(Intent.ACTION_VIEW).setDataAndType(uriFor(a, f), mime)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        try {
            a.startActivity(Intent.createChooser(i, "열 앱 고르기"))
        } catch (e: Exception) {
            toast(a, "열 수 있는 앱이 없습니다")
        }
    }

    /** 기기의 원하는 폴더에 저장(파일 앱 화면이 뜬다). 결과는 onActivityResult의 requestCode로 받는다. */
    fun createDocument(a: Activity, name: String, mime: String, requestCode: Int) {
        val i = Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(mime)
            .putExtra(Intent.EXTRA_TITLE, name)
        a.startActivityForResult(i, requestCode)
    }

    fun copyTo(a: Activity, src: File, uri: Uri) {
        try {
            a.contentResolver.openOutputStream(uri)?.use { o -> src.inputStream().use { it.copyTo(o) } }
            toast(a, "저장했습니다")
        } catch (e: Exception) {
            toast(a, "저장 실패: $e")
        }
    }
}
