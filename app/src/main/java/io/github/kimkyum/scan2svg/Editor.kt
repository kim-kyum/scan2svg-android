package io.github.kimkyum.scan2svg

import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.graphics.Color
import android.graphics.RectF
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * 재구성 결과 고치기: 글자는 한 글자·낱말·줄 단위로, 도형·그림은 하나씩(또는 묶음째) 골라
 * 글 고치기·지우기·색·글꼴·크기·옮기기를 한다.
 *
 * 고친 내용은 쪽 폴더의 edits.json에 작업 목록으로 쌓이고, 파이썬(edit.apply_edits)이 원본 요소에 처음부터 다시 적용해
 * result.svg·page.pdf·elements.json을 새로 만든다(되돌리기 = 목록에서 마지막 작업 빼기).
 */
class Editor(private val a: Activity, private val pageView: PageView, private val bar: LinearLayout,
             private val onBusy: (String?) -> Unit) {
    enum class Unit_ { CHAR, WORD, LINE }

    private var doc: Doc? = null
    private var page: Page? = null
    private var items: List<JSONObject> = emptyList()
    private val edits = mutableListOf<JSONObject>()
    private val redo = mutableListOf<JSONObject>()
    private var busy = false

    // 고른 것
    private var sel: JSONObject? = null
    private var ra = 0
    private var rb = 0
    var unit = Unit_.WORD
    var groupMode = false

    private fun editsFile() = page?.let { p -> doc?.let { File(p.dir(it), "edits.json") } }
    private fun indexFile() = page?.let { p -> doc?.let { File(p.dir(it), "elements.json") } }

    val active get() = page != null && items.isNotEmpty()

    /** 보이는 쪽이 바뀔 때 */
    fun setPage(d: Doc, p: Page?) {
        doc = d
        page = if (p != null && p.done) p else null
        edits.clear(); redo.clear()
        editsFile()?.takeIf { it.exists() }?.let { f ->
            try {
                val arr = JSONArray(f.readText())
                for (i in 0 until arr.length()) edits.add(arr.getJSONObject(i))
            } catch (_: Exception) {
            }
        }
        loadIndex()
        clear()
    }

    private fun loadIndex() {
        items = try {
            val o = JSONObject(indexFile()!!.readText())
            val arr = o.getJSONArray("items")
            List(arr.length()) { arr.getJSONObject(it) }
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun canUndo() = edits.isNotEmpty() && !busy
    fun canRedo() = redo.isNotEmpty() && !busy

    fun undo() {
        if (!canUndo()) return
        redo.add(edits.removeAt(edits.size - 1))
        commit(null)
    }

    fun redo() {
        if (!canRedo()) return
        edits.add(redo.removeAt(redo.size - 1))
        commit(null)
    }

    // ───────────── 고르기 ─────────────

    fun clear() {
        sel = null
        pageView.marks = emptyList()
        pageView.marksMovable = false
        buildBar()
    }

    private fun arr4(o: JSONObject, k: String): FloatArray? = o.optJSONArray(k)?.let { b ->
        FloatArray(b.length()) { b.optDouble(it).toFloat() }
    }

    private fun charAt(it: JSONObject, x: Float): Int {
        val ch = it.optJSONArray("chars") ?: return 0
        for (k in 0 until ch.length()) if (x < ch.getJSONArray(k).optDouble(1)) return k
        return (ch.length() - 1).coerceAtLeast(0)
    }

    private fun textAt(x: Float, y: Float): JSONObject? {
        val pad = 4f
        return items.filter { it.optString("kind") == "text" }.firstOrNull {
            val b = arr4(it, "bbox") ?: return@firstOrNull false
            x >= b[0] - pad && x <= b[2] + pad && y >= it.optDouble("top").toFloat() - pad && y <= it.optDouble("bottom").toFloat() + pad
        }
    }

    private fun shapeAt(x: Float, y: Float): JSONObject? {
        val pad = 6f
        val hits = items.filter {
            val k = it.optString("kind")
            if (k == "text") return@filter false
            val b = arr4(it, "bbox") ?: return@filter false
            x >= b[0] - pad && x <= b[2] + pad && y >= b[1] - pad && y <= b[3] + pad
        }
        val pool = if (groupMode) hits.filter { it.optString("kind") != "part" }
        else hits.filter { it.optString("kind") == "part" }.ifEmpty { hits }
        return pool.minByOrNull { o -> arr4(o, "bbox")!!.let { (it[2] - it[0]) * (it[3] - it[1]) } }
    }

    fun tap(x: Float, y: Float) {
        if (!active) return
        val t = textAt(x, y)
        if (t != null) {
            val n = t.optString("text").length
            val k = charAt(t, x)
            when (unit) {
                Unit_.CHAR -> { ra = k; rb = k + 1 }
                Unit_.LINE -> { ra = 0; rb = n }
                Unit_.WORD -> {
                    val s = t.optString("text")
                    var i = k; var j = k + 1
                    if (s.getOrNull(k) == ' ') { ra = k; rb = k + 1 } else {
                        while (i > 0 && s[i - 1] != ' ') i--
                        while (j < n && s[j] != ' ') j++
                        ra = i; rb = j
                    }
                }
            }
            select(t)
            return
        }
        val s = shapeAt(x, y)
        if (s == null) clear() else { ra = 0; rb = 0; select(s) }
    }

    fun drag(x0: Float, y0: Float, x1: Float, y1: Float) {
        if (!active) return
        val t = textAt(x0, y0) ?: return
        val k0 = charAt(t, x0)
        val k1 = charAt(t, x1)
        ra = minOf(k0, k1); rb = maxOf(k0, k1) + 1
        select(t)
    }

    private fun select(it: JSONObject) {
        sel = it
        val rects = mutableListOf<RectF>()
        if (it.optString("kind") == "text") {
            val ch = it.getJSONArray("chars")
            val n = ch.length()
            if (n == 0) return
            ra = ra.coerceIn(0, n - 1); rb = rb.coerceIn(ra + 1, n)
            rects += RectF(ch.getJSONArray(ra).optDouble(0).toFloat(), it.optDouble("top").toFloat(),
                ch.getJSONArray(rb - 1).optDouble(1).toFloat(), it.optDouble("bottom").toFloat())
        } else {
            val b = arr4(it, "bbox")!!
            rects += RectF(b[0], b[1], b[2], b[3])
        }
        pageView.marks = rects
        pageView.marksMovable = true
        buildBar()
    }

    private fun isText() = sel?.optString("kind") == "text"
    private fun wholeLine() = isText() && ra == 0 && rb == sel!!.optString("text").length

    /** 고른 것을 가리키는 작업 머리 {"id", "range"?} */
    private fun target(op: String): JSONObject {
        val o = JSONObject().put("op", op).put("id", sel!!.getString("id"))
        if (isText() && !wholeLine()) o.put("range", JSONArray().put(ra).put(rb))
        return o
    }

    // ───────────── 작업 ─────────────

    fun moved(dx: Float, dy: Float) {
        if (sel == null) return
        commit(target("move").put("dx", dx.toDouble()).put("dy", dy.toDouble()))
    }

    private fun commit(op: JSONObject?) {
        val d = doc ?: return
        val p = page ?: return
        if (busy) return
        if (op != null) { edits.add(op); redo.clear() }
        val keepId = when {
            op == null -> null
            op.optString("op") == "delete" || op.optString("op") == "totext" -> null
            op.optString("op") == "text" -> op.optString("id")
            op.has("range") -> op.getString("id") + ":" + op.getJSONArray("range").getInt(0)
            else -> op.optString("id")
        }
        val list = JSONArray().apply { edits.forEach { put(it) } }
        try { editsFile()!!.writeText(list.toString(1)) } catch (_: Exception) {}
        busy = true
        onBusy("고치는 중…")
        Engine.background({ Pipeline.applyEdits(a, p.dir(d), list) }) { r ->
            busy = false
            onBusy(null)
            if (page !== p) return@background
            if (!r.optBoolean("ok")) {
                Ui.toast(a, "고치지 못했습니다: " + r.optString("error"))
            } else if ((r.optJSONArray("failed")?.length() ?: 0) > 0 && op != null) {
                Ui.toast(a, "이 작업은 적용되지 않았습니다")
            }
            loadIndex()
            pageView.reload()
            val again = keepId?.let { id -> items.firstOrNull { it.optString("id") == id } }
            if (again != null) {
                if (again.optString("kind") == "text") { ra = 0; rb = again.optString("text").length }
                select(again)
            } else clear()
        }
    }

    // ───────────── 막대 ─────────────

    private fun buildBar() {
        bar.removeAllViews()
        val s = sel
        if (s == null) {
            bar.visibility = View.GONE
            return
        }
        bar.visibility = View.VISIBLE
        val kind = s.optString("kind")
        val label = when (kind) {
            "text" -> "“" + s.optString("text").substring(ra, rb).take(24) + "”"
            "math" -> "수식"
            "unread" -> "읽지 못한 글자"
            "hand" -> "빈칸 손글씨"
            "image" -> "사진"
            "part" -> "조각"
            else -> if (s.optBoolean("group")) "그림 묶음" else "도형"
        }
        bar.addView(Ui.text(a, label, 14f, Ui.ON).apply {
            maxWidth = Ui.dpi(a, 200); isSingleLine = true
            setPadding(Ui.dpi(a, 6), 0, Ui.dpi(a, 8), 0)
        })
        fun chip(t: String, on: Boolean, f: () -> Unit) =
            bar.addView(Ui.chip(a, t, on) { f() }, Ui.lp().apply { marginEnd = Ui.dpi(a, 4) })
        fun icon(res: Int, d: String, f: (View) -> Unit) = bar.addView(Ui.icon(a, res, d, 40, f))
        if (kind == "text") {
            chip("글자", unit == Unit_.CHAR) { unit = Unit_.CHAR; reselect() }
            chip("낱말", unit == Unit_.WORD) { unit = Unit_.WORD; reselect() }
            chip("줄", unit == Unit_.LINE) { unit = Unit_.LINE; reselect() }
            icon(R.drawable.ic_edit, "글 고치기") { editText() }
            icon(R.drawable.ic_font_download, "글꼴") { pickFont() }
            icon(R.drawable.ic_palette, "색") { pickColor(it) }
            icon(R.drawable.ic_text_increase, "크게") { commit(target("scale").put("factor", 1.1)) }
            icon(R.drawable.ic_text_decrease, "작게") { commit(target("scale").put("factor", 1 / 1.1)) }
            if (s.optJSONArray("context")?.length() ?: 0 > 0) icon(R.drawable.ic_spellcheck, "문맥 검사") { contextFor(s) }
        } else {
            chip("조각", !groupMode) { groupMode = false; Ui.toast(a, "다시 눌러 조각을 고르세요") }
            chip("묶음", groupMode) { groupMode = true; parentOf(s)?.let { ra = 0; rb = 0; select(it) } ?: buildBar() }
            if (kind == "math") icon(R.drawable.ic_function, "수식 고치기") { editLatex() }
            if (kind == "unread" || kind == "hand") icon(R.drawable.ic_text_fields, "글자로 바꾸기") { toText() }
            icon(R.drawable.ic_palette, "색") { pickColor(it) }
            icon(R.drawable.ic_text_increase, "크게") { commit(target("scale").put("factor", 1.1)) }
            icon(R.drawable.ic_text_decrease, "작게") { commit(target("scale").put("factor", 1 / 1.1)) }
        }
        icon(R.drawable.ic_delete, "지우기") { commit(target("delete")) }
        icon(R.drawable.ic_close, "고르기 해제") { clear() }
    }

    private fun parentOf(s: JSONObject): JSONObject? {
        val pid = s.optString("parent", "")
        return if (pid.isEmpty()) null else items.firstOrNull { it.optString("id") == pid }
    }

    private fun reselect() {
        val s = sel ?: return
        val mid = (ra + rb - 1) / 2
        val ch = s.getJSONArray("chars")
        val x = ((ch.getJSONArray(mid).optDouble(0) + ch.getJSONArray(mid).optDouble(1)) / 2).toFloat()
        tap(x, ((s.optDouble("top") + s.optDouble("bottom")) / 2).toFloat())
    }

    private fun editText() {
        val s = sel ?: return
        val old = s.optString("text").substring(ra, rb)
        val e = EditText(a).apply {
            setText(old); setSelection(0, old.length)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        }
        AlertDialog.Builder(a).setTitle("글 고치기").setView(pad(e))
            .setPositiveButton("확인") { _, _ ->
                val t = e.text.toString()
                if (t != old) commit(JSONObject().put("op", "text").put("id", s.getString("id"))
                    .put("range", JSONArray().put(ra).put(rb)).put("text", t))
            }.setNegativeButton("취소", null).show()
    }

    private fun editLatex() {
        val s = sel ?: return
        val e = EditText(a).apply { setText(s.optString("latex")); typeface = android.graphics.Typeface.MONOSPACE }
        AlertDialog.Builder(a).setTitle("수식 (LaTeX)").setView(pad(e))
            .setPositiveButton("확인") { _, _ -> commit(target("latex").put("latex", e.text.toString())) }
            .setNegativeButton("취소", null).show()
    }

    private fun toText() {
        val s = sel ?: return
        val e = EditText(a).apply { setText(s.optString("ocr")); hint = "이 자리에 넣을 글" }
        val kinds = listOf("sans" to "고딕", "serif" to "명조", "mono" to "고정폭")
        var kind = "sans"
        val row = Ui.row(a)
        val chips = kinds.map { (k, t) -> Ui.chip(a, t, k == kind) { } }
        chips.forEachIndexed { i, c ->
            c.setOnClickListener { kind = kinds[i].first; chips.forEachIndexed { j, cc -> Ui.setActive(cc, j == i) } }
            row.addView(c, Ui.lp().apply { marginEnd = Ui.dpi(a, 6) })
        }
        val box = Ui.col(a).apply { addView(e); addView(row) }
        AlertDialog.Builder(a).setTitle("기본 글꼴의 글자로 바꾸기").setView(pad(box))
            .setPositiveButton("바꾸기") { _, _ ->
                val t = e.text.toString().trim()
                if (t.isNotEmpty()) commit(target("totext").put("text", t).put("kind", kind))
            }.setNegativeButton("취소", null).show()
    }

    private val colors = listOf(Color.BLACK, 0xFF495057.toInt(), 0xFF868E96.toInt(), 0xFF1A4FD6.toInt(), 0xFFD62828.toInt(),
        0xFF2B8A3E.toInt(), 0xFF7048E8.toInt(), 0xFFE8590C.toInt(), Color.WHITE)

    private fun pickColor(anchor: View) {
        val s = sel ?: return
        val cur = try { Color.parseColor(s.optString("color", "#000000")) } catch (_: Exception) { Color.BLACK }
        val row = Ui.row(a)
        var pw: android.widget.PopupWindow? = null
        for (c in (listOf(cur) + colors).distinct()) row.addView(Ui.swatch(a, c, c == cur) {
            pw?.dismiss()
            commit(target("color").put("color", String.format("#%06X", c and 0xFFFFFF)))
        })
        pw = Ui.popup(anchor, row)
    }

    private var families: JSONArray? = null

    private fun pickFont() {
        val s = sel ?: return
        val opts = mutableListOf<Pair<String, JSONObject>>()
        opts += "기본 고딕" to JSONObject().put("default", "sans")
        opts += "기본 명조" to JSONObject().put("default", "serif")
        opts += "기본 고정폭" to JSONObject().put("default", "mono")
        val alts = s.optJSONArray("alts")
        Engine.background({ families ?: Pipeline.fontFamilies(a).also { families = it } }) { fam ->
            val names = (0 until fam.length()).map { fam.getJSONArray(it) }
            if (alts != null) for (i in 0 until alts.length()) {
                val lab = alts.optString(i)
                val f = names.filter { lab.startsWith(it.getString(0)) }.maxByOrNull { it.getString(0).length } ?: continue
                val w = Regex("(Thin|ExtraLight|Light|Regular|Medium|SemiBold|Bold|ExtraBold|Black|Book|DemiLight|Heavy)").find(lab.removePrefix(f.getString(0)))?.value
                val weight = mapOf("Thin" to 100, "ExtraLight" to 200, "Light" to 300, "DemiLight" to 350, "Regular" to 400, "Book" to 400,
                    "Medium" to 500, "SemiBold" to 600, "Bold" to 700, "ExtraBold" to 800, "Black" to 900, "Heavy" to 900)[w] ?: 400
                opts += "비슷한 글꼴: $lab" to JSONObject().put("family", f.getString(0)).put("weight", weight)
            }
            opts += "모든 글꼴에서 고르기…" to JSONObject().put("all", true)
            Ui.choose(a, "글꼴 (지금: ${s.optString("font")})", opts.map { it.first }) { k ->
                val o = opts[k].second
                if (o.optBoolean("all")) pickFamily(names) else commit(mergeInto(target("font"), o))
            }
        }
    }

    private fun pickFamily(names: List<JSONArray>) {
        if (names.isEmpty()) { Ui.toast(a, "글꼴 목록을 읽지 못했습니다"); return }
        Ui.choose(a, "글꼴 모음", names.map { it.getString(0) }) { k ->
            val f = names[k]
            val ws = f.getJSONArray(1)
            if (ws.length() <= 1) commit(target("font").put("family", f.getString(0)).put("weight", ws.optInt(0, 400)))
            else Ui.choose(a, f.getString(0) + " 굵기", (0 until ws.length()).map { "${ws.getInt(it)}" }) { j ->
                commit(target("font").put("family", f.getString(0)).put("weight", ws.getInt(j)))
            }
        }
    }

    private fun mergeInto(o: JSONObject, extra: JSONObject): JSONObject {
        for (k in extra.keys()) o.put(k, extra.get(k))
        return o
    }

    private fun pad(v: View) = LinearLayout(a).apply {
        val p = Ui.dpi(a, 20)
        setPadding(p, Ui.dpi(a, 8), p, 0)
        addView(v, LinearLayout.LayoutParams(-1, -2))
    }

    // ───────────── 문맥 검사 ─────────────

    private fun contextFor(s: JSONObject) = showContext(listOf(s))

    /** 문맥 검사로 고친 낱말·확인이 필요한 낱말을 보여 주고, 눌러서 바꾸게 한다. */
    fun showContext(only: List<JSONObject>? = null) {
        if (!active) { Ui.toast(a, "변환이 끝난 쪽에서 쓸 수 있습니다"); return }
        val list = (only ?: items.filter { it.optString("kind") == "text" }).flatMap { t ->
            val c = t.optJSONArray("context") ?: JSONArray()
            (0 until c.length()).map { t to c.getJSONObject(it) }
        }
        if (list.isEmpty()) { Ui.toast(a, "문맥 검사에서 걸린 낱말이 없습니다"); return }
        val col = Ui.col(a).apply { setPadding(Ui.dpi(a, 16), Ui.dpi(a, 8), Ui.dpi(a, 16), Ui.dpi(a, 8)) }
        var dlg: AlertDialog? = null
        for ((t, c) in list) {
            val was = c.optString("was"); val now = if (c.isNull("now")) null else c.optString("now")
            val st = c.optInt("start"); val en = c.optInt("end")
            val line = t.optString("text")
            col.addView(Ui.text(a, if (now != null) "고침: $was → $now" else "확인 필요: $was", 15f, Ui.ON, bold = true)
                .apply { setPadding(0, Ui.dpi(a, 10), 0, 0) })
            col.addView(Ui.text(a, line.take(60), 12f, Ui.DIM))
            val row = Ui.row(a)
            val choices = (listOfNotNull(if (now != null) was else null) + (0 until (c.optJSONArray("options")?.length() ?: 0))
                .map { c.getJSONArray("options").getString(it) }).distinct().filter { it != line.substring(st, minOf(en, line.length)) }
            for (w in choices.take(5)) row.addView(Ui.chip(a, w, false) {
                dlg?.dismiss()
                commit(JSONObject().put("op", "text").put("id", t.getString("id"))
                    .put("range", JSONArray().put(st).put(minOf(en, line.length))).put("text", w))
            }, Ui.lp().apply { marginEnd = Ui.dpi(a, 6) })
            row.addView(Ui.chip(a, "직접…", false) {
                dlg?.dismiss()
                sel = t; ra = st; rb = minOf(en, line.length).coerceAtLeast(st + 1); select(t); editText()
            })
            col.addView(android.widget.HorizontalScrollView(a).apply { addView(row) })
        }
        dlg = AlertDialog.Builder(a).setTitle("문맥 검사 (${list.size})").setView(ScrollView(a).apply { addView(col) })
            .setPositiveButton("닫기", null).show()
    }

    /** 쪽의 글을 위에서 아래로 모아 보여 주고 복사하게 한다. */
    fun showAllText() {
        if (!active) { Ui.toast(a, "변환이 끝난 쪽에서 쓸 수 있습니다"); return }
        val lines = items.filter { it.optString("kind") == "text" }
            .sortedWith(compareBy({ Math.round(it.optDouble("baseline") / maxOf(8.0, it.optDouble("size") * 0.6)) }, { arr4(it, "bbox")!![0] }))
        val sb = StringBuilder()
        var lastY = Double.NaN
        for (t in lines) {
            val y = t.optDouble("baseline")
            if (!lastY.isNaN()) sb.append(if (Math.abs(y - lastY) < t.optDouble("size") * 0.5) "  " else "\n")
            sb.append(t.optString("text"))
            lastY = y
        }
        val txt = sb.toString()
        val tv = TextView(a).apply {
            text = txt; textSize = 14f; setTextColor(Ui.ON); setTextIsSelectable(true)
            setPadding(Ui.dpi(a, 16), Ui.dpi(a, 8), Ui.dpi(a, 16), 0); gravity = Gravity.START
        }
        AlertDialog.Builder(a).setTitle("이 쪽의 글 (${lines.size}줄)").setView(ScrollView(a).apply { addView(tv) })
            .setPositiveButton("복사") { _, _ ->
                a.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("scan2svg", txt))
                Ui.toast(a, "복사했습니다")
            }.setNegativeButton("닫기", null).show()
    }
}
