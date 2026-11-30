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
    // 앱 아이콘(dev/make_icon.py)과 같은 색: 연한 베이지 종이 + 진한 세피아 잉크 + 바랜 황동. 거의 한 가지 색으로.
    const val BG = 0xFFEDE5D3.toInt()        // 바탕(종이색 베이지)
    const val SURFACE = 0xFFE4D9C3.toInt()   // 윗줄·쪽 띠
    const val SURFACE2 = 0xFFD9CCB1.toInt()  // 단추·칸
    const val ON = 0xFF3B3024.toInt()        // 글자·아이콘(세피아 잉크)
    const val DIM = 0xFF7A6A55.toInt()       // 흐린 글자
    const val ACCENT = 0xFF3A2F27.toInt()    // 켜진 것(만년필 몸통의 진한 갈색)
    const val ON_ACCENT = 0xFFF7F1E3.toInt() // 켜진 것 위의 글자(상아색)
    const val DANGER = 0xFF8E3B2E.toInt()
    const val LINE = 0xFFB4A283.toInt()      // 테두리(가는 갈색 선)
    const val BRASS = 0xFFB89E6A.toInt()     // 진행 막대 등 금속 빛

    /** 제목에 쓰는 바탕체(명조) 느낌 글꼴 */
    val SERIF_BOLD: Typeface get() = Typeface.create(Typeface.SERIF, Typeface.BOLD)

    fun dp(ctx: Context, v: Float) = v * ctx.resources.displayMetrics.density
    fun dpi(ctx: Context, v: Int) = (v * ctx.resources.displayMetrics.density + 0.5f).toInt()

    fun round(color: Int, radius: Float, stroke: Int = 0, strokeW: Int = 0) = GradientDrawable().apply {
        setColor(color); cornerRadius = radius
        if (strokeW > 0) setStroke(strokeW, stroke)
    }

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
