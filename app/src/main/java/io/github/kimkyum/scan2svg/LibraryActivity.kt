package io.github.kimkyum.scan2svg

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.BaseAdapter
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.TextView
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors

/** 첫 화면: 문서함. 새로 찍기·가져오기, 묶음 목록. */
class LibraryActivity : Activity(), Engine.Listener {
    private lateinit var list: ListView
    private lateinit var empty: TextView
    private lateinit var fontInfo: TextView
    private val adapter = DocAdapter()
    private val thumbs = HashMap<String, Bitmap?>()
    private val thumbPool = Executors.newSingleThreadExecutor()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = Ui.BG
        val root = Ui.col(this).apply {
            setBackgroundColor(Ui.BG)
            val p = Ui.dpi(this@LibraryActivity, 16)
            setPadding(p, p, p, 0)
        }
        val head = Ui.row(this)
        head.addView(Ui.text(this, "문서함", 26f, bold = true), Ui.lp(0, -2, 1f))
        head.addView(Ui.icon(this, R.drawable.ic_font_download, "글꼴 추가(.ttf .otf)") { pickFonts() })
        head.addView(Ui.icon(this, R.drawable.ic_settings, "설정") { SettingsDialog.show(this) })
        root.addView(head)

        // 큰 아이콘 단추: 찍기 · 가져오기 · 예시
        val actions = Ui.row(this).apply { setPadding(0, Ui.dpi(context, 10), 0, Ui.dpi(context, 6)) }
        for ((res, label, start) in listOf(Triple(R.drawable.ic_photo_camera, "찍기", DocActivity.START_CAMERA),
                Triple(R.drawable.ic_photo_library, "가져오기", DocActivity.START_IMPORT),
                Triple(R.drawable.ic_science, "예시", DocActivity.START_SAMPLE))) {
            val t = Ui.tile(this, res, label, start == DocActivity.START_CAMERA) { newDoc(start) }
            actions.addView(t, LinearLayout.LayoutParams(0, Ui.dpi(this, 84), 1f).apply { setMargins(Ui.dpi(this@LibraryActivity, 4), 0, Ui.dpi(this@LibraryActivity, 4), 0) })
        }
        root.addView(actions)
        fontInfo = Ui.text(this, "", 12f, Ui.DIM).apply { setPadding(Ui.dpi(context, 4), 0, 0, Ui.dpi(context, 8)) }
        root.addView(fontInfo)

        list = ListView(this).apply {
            divider = null
            dividerHeight = Ui.dpi(context, 8)
            adapter = this@LibraryActivity.adapter
            setOnItemClickListener { _, _, pos, _ -> openDoc(this@LibraryActivity.adapter.getItem(pos).id) }
            setOnItemLongClickListener { _, _, pos, _ -> docMenu(this@LibraryActivity.adapter.getItem(pos)); true }
        }
        empty = Ui.text(this, "아직 문서가 없습니다. 위에서 사진을 찍거나 가져와 보세요.", 15f, Ui.DIM).apply {
            gravity = Gravity.CENTER; setPadding(0, Ui.dpi(context, 40), 0, 0)
        }
        root.addView(empty)
        root.addView(list, Ui.lp(-1, 0, 1f))
        setContentView(root)

        CrashLog.showIfAny(this)
        Engine.resume(this)
        handleShare(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleShare(intent)
    }

    override fun onResume() {
        super.onResume()
        Engine.addListener(this)
        refresh()
    }

    override fun onPause() {
        super.onPause()
        Engine.removeListener(this)
    }

    override fun onPageChanged(docId: String, pageId: String) {
        val d = Store.get(this, docId)
        if (d != null && d.pages.firstOrNull()?.id == pageId) thumbs.remove(docId)
        adapter.notifyDataSetChanged()
    }

    private fun refresh() {
        adapter.docs = Store.all(this)
        adapter.notifyDataSetChanged()
        empty.visibility = if (adapter.docs.isEmpty()) View.VISIBLE else View.GONE
        val n = Pipeline.userFontDir(this).listFiles()?.count { it.isFile } ?: 0
        fontInfo.text = if (n > 0) "추가한 글꼴 ${n}개" else ""
        fontInfo.visibility = if (n > 0) View.VISIBLE else View.GONE
    }

    private fun newDoc(start: String) {
        val d = Store.create(this)
        startActivity(Intent(this, DocActivity::class.java).putExtra(DocActivity.EXTRA_DOC, d.id).putExtra(DocActivity.EXTRA_START, start))
    }

    private fun openDoc(id: String) {
        startActivity(Intent(this, DocActivity::class.java).putExtra(DocActivity.EXTRA_DOC, id))
    }

    /** 다른 앱(갤러리 등)의 '공유'로 받은 사진 → 새 묶음 */
    private fun handleShare(i: Intent?) {
        if (i == null) return
        val uris = ArrayList<Uri>()
        when (i.action) {
            Intent.ACTION_SEND -> (i.getParcelableExtra<Uri>(Intent.EXTRA_STREAM))?.let { uris.add(it) }
            Intent.ACTION_SEND_MULTIPLE -> i.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)?.let { uris.addAll(it) }
            else -> return
        }
        i.action = null
        if (uris.isEmpty()) return
        val d = Store.create(this)
        for (u in uris) DocActivity.importUri(this, d, u)
        openDoc(d.id)
    }

    private fun docMenu(d: Doc) {
        Ui.sheet(this, d.title, listOf(
            Triple(R.drawable.ic_open_in_new, "열기") { openDoc(d.id) },
            Triple(R.drawable.ic_title, "제목 바꾸기") { rename(d) },
            Triple(R.drawable.ic_delete, "삭제") {
                AlertDialog.Builder(this).setTitle("'${d.title}'을 지울까요?")
                    .setMessage("쪽 ${d.pages.size}개와 필기가 모두 지워집니다.")
                    .setPositiveButton("삭제") { _, _ -> Store.delete(this, d); refresh() }
                    .setNegativeButton("취소", null).show()
            },
        ))
    }

    private fun rename(d: Doc) {
        val e = EditText(this).apply { setText(d.title); setSelection(text.length) }
        AlertDialog.Builder(this).setTitle("제목").setView(e)
            .setPositiveButton("확인") { _, _ ->
                d.title = e.text.toString().trim().ifEmpty { d.title }; Store.save(d); refresh()
            }.setNegativeButton("취소", null).show()
    }

    // ───────────── 글꼴 추가 ─────────────
    private fun pickFonts() {
        // 무엇을 넣으면 좋은지 먼저 알려 준다(한컴 문서의 본문 글꼴은 무료로 앱에 넣을 수 없어서, 사용자가 가진 글꼴을 넣는 게 가장 정확하다)
        AlertDialog.Builder(this).setTitle("글꼴 추가")
            .setMessage(
                "원본 문서에 쓰인 글꼴 파일(.ttf .otf .ttc)을 넣으면 재구성이 더 똑같아져요.\n\n" +
                "• 한컴(한글) 문서: PC의 C:\\Windows\\Fonts(또는 한컴 오피스 글꼴 폴더)에서 " +
                "'함초롬바탕', '함초롬돋움', 'HY신명조', 'HY견고딕' 같은 글꼴 파일을 폰으로 옮겨 여기서 고르세요.\n" +
                "• 워드 문서: '맑은 고딕', '바탕' 등.\n" +
                "• 넣은 글꼴은 이 기기 안에서만 쓰고 다른 곳으로 보내지 않아요.\n\n" +
                "글꼴이 없을 때 대신 쓰는 닮은 무료 글꼴\n" +
                "  함초롬바탕·HY신명조·휴먼명조 → Noto Serif KR, 마루 부리, 나눔명조\n" +
                "  함초롬돋움·맑은 고딕 → Noto Sans KR, 나눔고딕\n" +
                "  HY견고딕·HY헤드라인 → 나눔스퀘어 ExtraBold, Gothic A1 Black"
            )
            .setPositiveButton("파일 고르기") { _, _ ->
                val i = Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                    .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                startActivityForResult(i, REQ_FONTS)
            }
            .setNegativeButton("닫기", null).show()
    }

    @Deprecated("framework API")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ_FONTS || resultCode != RESULT_OK || data == null) return
        val uris = ArrayList<Uri>()
        data.clipData?.let { c -> for (k in 0 until c.itemCount) uris.add(c.getItemAt(k).uri) }
        data.data?.let { if (uris.isEmpty()) uris.add(it) }
        var ok = 0
        for (u in uris) {
            val name = DocActivity.displayName(this, u) ?: "font_${System.currentTimeMillis()}.ttf"
            if (!name.lowercase().matches(Regex(".*\\.(ttf|otf|ttc|otc)$"))) continue
            contentResolver.openInputStream(u)?.use { i ->
                File(Pipeline.userFontDir(this), name).outputStream().use { i.copyTo(it) }
            }
            ok++
        }
        // 글꼴 목록 캐시를 지워 다음 변환 때 새로 읽게 한다
        Pipeline.cacheDir(this).listFiles()?.filter { it.name.startsWith("fonts_index") }?.forEach { it.delete() }
        Ui.toast(this, if (ok > 0) "글꼴 ${ok}개를 추가했습니다" else "글꼴 파일(.ttf .otf .ttc)이 아닙니다")
        refresh()
    }

    // ───────────── 목록 ─────────────
    inner class DocAdapter : BaseAdapter() {
        var docs: List<Doc> = emptyList()
        override fun getCount() = docs.size
        override fun getItem(p: Int) = docs[p]
        override fun getItemId(p: Int) = p.toLong()

        override fun getView(p: Int, convert: View?, parent: ViewGroup): View {
            val ctx = this@LibraryActivity
            val row = (convert as? LinearLayout) ?: Ui.row(ctx).apply {
                background = Ui.round(Ui.SURFACE, Ui.dp(ctx, 14f))
                val pd = Ui.dpi(ctx, 10)
                setPadding(pd, pd, pd, pd)
                addView(ImageView(ctx).apply {
                    scaleType = ImageView.ScaleType.CENTER_CROP
                    background = Ui.round(0xFFFFFFFF.toInt(), Ui.dp(ctx, 6f))
                    clipToOutline = true
                }, LinearLayout.LayoutParams(Ui.dpi(ctx, 64), Ui.dpi(ctx, 88)))
                addView(Ui.col(ctx).apply {
                    setPadding(Ui.dpi(ctx, 14), 0, 0, 0)
                    addView(Ui.text(ctx, "", 17f, bold = true))
                    addView(Ui.text(ctx, "", 13f, Ui.DIM))
                    addView(android.widget.ProgressBar(ctx, null, android.R.attr.progressBarStyleHorizontal).apply {
                        max = 1000
                        progressTintList = android.content.res.ColorStateList.valueOf(Ui.ACCENT)
                    }, LinearLayout.LayoutParams(-1, Ui.dpi(ctx, 6)).apply { topMargin = Ui.dpi(ctx, 6) })
                }, Ui.lp(0, -2, 1f))
            }
            val d = docs[p]
            val img = row.getChildAt(0) as ImageView
            val texts = row.getChildAt(1) as LinearLayout
            (texts.getChildAt(0) as TextView).text = d.title
            val busy = d.pages.count { it.status == Page.STATUS_QUEUED || it.status == Page.STATUS_RUNNING }
            // 문서 전체 진행도: 끝난 쪽 + 변환 중인 쪽의 진행도
            val bar = texts.getChildAt(2) as android.widget.ProgressBar
            if (busy > 0 && d.pages.isNotEmpty()) {
                val doneN = d.pages.count { it.status == Page.STATUS_DONE || it.status == Page.STATUS_FAILED }
                val run = d.pages.sumOf { (Engine.progress(d.id, it.id)?.first ?: 0f).toDouble() }
                bar.visibility = View.VISIBLE
                bar.progress = ((doneN + run) / d.pages.size * 1000).toInt()
            } else bar.visibility = View.GONE
            val failed = d.pages.count { it.status == Page.STATUS_FAILED }
            val date = SimpleDateFormat("yyyy.M.d HH:mm", Locale.KOREA).format(Date(d.created))
            (texts.getChildAt(1) as TextView).text = buildString {
                append("${d.pages.size}쪽 · $date")
                if (busy > 0) append(" · 변환 중 ${busy}쪽")
                if (failed > 0) append(" · 실패 ${failed}쪽")
            }
            img.tag = d.id
            if (thumbs.containsKey(d.id)) img.setImageBitmap(thumbs[d.id]) else {
                img.setImageBitmap(null)
                val first = d.pages.firstOrNull()
                if (first != null) {
                    thumbs[d.id] = null
                    thumbPool.execute {
                        val f = listOf(first.preview(d), first.src(d)).firstOrNull { it.exists() }
                        val b = f?.let { decodeSmall(it, 200) }
                        runOnUiThread {
                            thumbs[d.id] = b
                            if (img.tag == d.id) img.setImageBitmap(b)
                        }
                    }
                }
            }
            return row
        }
    }

    private fun decodeSmall(f: File, target: Int): Bitmap? {
        val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(f.absolutePath, o)
        var s = 1
        while (maxOf(o.outWidth, o.outHeight) / s > target * 2) s *= 2
        return BitmapFactory.decodeFile(f.absolutePath, BitmapFactory.Options().apply { inSampleSize = s })
    }

    companion object {
        const val REQ_FONTS = 6
    }
}
