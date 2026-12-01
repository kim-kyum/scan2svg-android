package io.github.kimkyum.scan2svg

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.pdf.PdfRenderer
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.ParcelFileDescriptor
import android.provider.MediaStore
import android.text.Editable
import android.text.TextWatcher
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import java.io.File

/**
 * 저장: 기기의 '문서/Scanote' 폴더(내 파일 → 내장 저장공간 → Documents → Scanote)에 정해진 이름으로 넣는다.
 * (앱 이름을 바꾸기 전 0.1.1001까지는 'Documents/Scan2SVG'에 저장했다. 그 파일은 그대로 남는다)
 *   이름_3쪽_원본.jpg · 이름_3쪽_스캔.jpg · 이름_3쪽_재구성.svg · 이름_3쪽_재구성.png · 이름_3쪽.pdf · (모든 쪽) 이름.pdf
 * 같은 이름이 이미 있으면 한 번 묻는다(덮어쓰기 / 둘 다 두기 / 취소).
 */
object Saver {
    const val FOLDER = "Scanote"
    const val WHERE = "내 파일 › Documents › Scanote"

    class Item(val src: File, val name: String, val mime: String)

    val KINDS = listOf(
        Triple("ori", R.drawable.ic_photo_camera, "원본"),
        Triple("scn", R.drawable.ic_document_scanner, "스캔"),
        Triple("rec_svg", R.drawable.ic_format_shapes, "재구성 SVG"),
        Triple("rec_png", R.drawable.ic_image, "재구성 PNG"),
        Triple("pdf", R.drawable.ic_picture_as_pdf, "PDF"),
        // 인식 고치기용: 쪽 폴더의 결과 파일(보고서·요소 목록·스캔 등)을 zip 하나로. adb 없이 드라이브로 보내려고
        Triple("diag", R.drawable.ic_science, "진단 묶음"),
    )

    /** 종류마다 한두 줄 설명(PDF는 누구나 알아서 뺀다). 저장 창에서 고른 것은 진하게 보인다. */
    val DESC = mapOf(
        "ori" to "찍은 사진 그대로(JPG). 종이 밖 책상까지 다 나오고, 펴거나 고치지 않은 원래 사진입니다.",
        "scn" to "종이만 잘라 반듯하게 펴고 그늘·얼룩을 고른 사진(JPG). 스캐너로 긁은 것처럼 보이지만 글자는 그림이라 고칠 수 없습니다.",
        "rec_svg" to "글자는 글꼴 글자로, 선·도형은 도형으로 다시 그린 벡터 그림(SVG). 아무리 키워도 깨지지 않고, " +
            "잉크스케이프·일러스트레이터·피그마에서 열어 글자와 도형을 하나씩 고칠 수 있습니다. 웹 브라우저로도 열립니다.",
        "rec_png" to "다시 그린 결과를 그림 한 장으로(PNG). 어느 앱에서나 열리고 깔끔하지만, 크게 키우면 흐려지고 고칠 수는 없습니다.",
        "diag" to "인식이 이상할 때 고치는 데 쓰는 파일 묶음(ZIP: 사진·중간 결과·기록). 드라이브 등으로 보내 주면 원인을 찾을 수 있습니다.",
    )

    /** 저장 창: 이름·종류·범위를 고르고 저장하거나 공유한다. */
    fun dialog(a: Activity, doc: Doc, current: Int, beforeWork: () -> Unit = {}) {
        val ctx: Context = a
        val box = Ui.col(ctx).apply { setPadding(Ui.dpi(ctx, 20), Ui.dpi(ctx, 8), Ui.dpi(ctx, 20), 0) }
        val name = EditText(ctx).apply {
            setText(Store.fileName(doc.title).replace(" ", "_"))   // 언제나 이 문서의 이름(사진·PDF를 불러왔으면 그 파일 이름)
            hint = "파일 이름"
            isSingleLine = true
        }
        box.addView(Ui.text(ctx, "이름", 13f, Ui.DIM))
        box.addView(name)
        val kinds = Settings.saveKinds(ctx).toMutableSet()
        val tiles = Ui.row(ctx)
        val preview = Ui.text(ctx, "", 12f, Ui.DIM).apply { setPadding(0, Ui.dpi(ctx, 6), 0, 0) }
        var all = false
        val descBox = Ui.col(ctx).apply { setPadding(0, Ui.dpi(ctx, 6), 0, 0) }
        val descViews = KINDS.filter { it.first in DESC }.associate { (k, _, label) ->
            k to Ui.text(ctx, "$label — ${DESC[k]}", 12f, Ui.DIM).apply { setPadding(0, Ui.dpi(ctx, 3), 0, Ui.dpi(ctx, 3)) }
        }
        descViews.values.forEach { descBox.addView(it) }
        fun names(): List<String> {
            val base = clean(name.text.toString())
            val pages = if (all) doc.pages.indices.toList() else listOf(current)
            return plan(doc, pages, kinds, base).map { it.second }
        }
        fun refresh() {
            for ((k, v) in descViews) {   // 고른 종류의 설명은 진하게
                v.setTextColor(if (k in kinds) Ui.ON else Ui.DIM)
                v.alpha = if (k in kinds) 1f else 0.75f
            }
            val n = names()
            preview.text = if (n.isEmpty()) "저장할 것을 골라 주세요" else
                n.take(4).joinToString("\n") + if (n.size > 4) "\n… 모두 ${n.size}개" else ""
        }
        for ((k, res, label) in KINDS) {
            val t = Ui.tile(ctx, res, label, k in kinds) {}
            t.setOnClickListener {
                if (k in kinds) kinds.remove(k) else kinds.add(k)
                Ui.setTileOn(t, k in kinds); refresh()
            }
            tiles.addView(t, LinearLayout.LayoutParams(Ui.dpi(ctx, 78), Ui.dpi(ctx, 74)).apply { marginEnd = Ui.dpi(ctx, 6) })
        }
        box.addView(Ui.text(ctx, "무엇을", 13f, Ui.DIM).apply { setPadding(0, Ui.dpi(ctx, 10), 0, Ui.dpi(ctx, 4)) })
        box.addView(HorizontalScrollView(ctx).apply { addView(tiles); isHorizontalScrollBarEnabled = false })
        box.addView(descBox)
        val scope = Ui.row(ctx).apply { setPadding(0, Ui.dpi(ctx, 10), 0, 0) }
        lateinit var c1: android.widget.Button
        lateinit var c2: android.widget.Button
        c1 = Ui.chip(ctx, "이 쪽(${current + 1}쪽)", true) { all = false; Ui.setActive(c1, true); Ui.setActive(c2, false); refresh() }
        c2 = Ui.chip(ctx, "모든 쪽(${doc.pages.size})", false) { all = true; Ui.setActive(c1, false); Ui.setActive(c2, true); refresh() }
        scope.addView(c1, Ui.lp().apply { marginEnd = Ui.dpi(ctx, 6) }); scope.addView(c2)
        box.addView(scope)
        box.addView(preview)
        box.addView(Ui.text(ctx, "저장 위치: $WHERE", 12f, Ui.DIM).apply { setPadding(0, Ui.dpi(ctx, 8), 0, 0) })
        name.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, a1: Int, b: Int, c: Int) {}
            override fun onTextChanged(s: CharSequence?, a1: Int, b: Int, c: Int) {}
            override fun afterTextChanged(s: Editable?) = refresh()
        })
        refresh()
        AlertDialog.Builder(ctx).setTitle("저장하기").setView(android.widget.ScrollView(ctx).apply { addView(box) })
            .setPositiveButton("저장") { _, _ -> go(a, doc, current, all, kinds, clean(name.text.toString()), share = false, beforeWork) }
            .setNeutralButton("공유") { _, _ -> go(a, doc, current, all, kinds, clean(name.text.toString()), share = true, beforeWork) }
            .setNegativeButton("취소", null).show()
    }

    private fun clean(s: String) = Store.fileName(s.trim()).replace(" ", "_").ifEmpty { "scan" }

    /** 문서함에서 고른 묶음들을 PDF로: 각각 하나씩(merged=false) 또는 고른 순서대로 합쳐 하나로(merged=true).
     *  만든 뒤 '저장(문서/Scan2SVG)'과 '보내기' 중 고르게 한다. */
    fun exportDocs(a: Activity, docs: List<Doc>, merged: Boolean) {
        if (docs.isEmpty()) return
        val dlg = AlertDialog.Builder(a).setMessage("PDF 만드는 중…").setCancelable(false).show()
        Engine.background({
            val dir = File(Pipeline.outDir(a), "export").apply { mkdirs(); listFiles()?.forEach { it.delete() } }
            val items = mutableListOf<Item>()
            val errs = mutableListOf<String>()
            val jobs = if (merged) listOf(docs) else docs.map { listOf(it) }
            for (group in jobs) {
                val name = if (group.size == 1) clean(group[0].title) + ".pdf" else clean(group[0].title) + "_외_${group.size - 1}개_합본.pdf"
                try {
                    val out = File(dir, name)
                    val r = Pipeline.exportPdfMulti(a, group.flatMap { d -> d.pages.map { d to it } }, out,
                        if (group.size == 1) group[0].title else group.joinToString(" + ") { it.title })
                    if (!r.optBoolean("ok")) throw RuntimeException(r.optString("error"))
                    items += Item(out, name, "application/pdf")
                } catch (e: Throwable) {
                    errs += "$name: ${e.message ?: e}"
                }
            }
            items to errs.joinToString("\n")
        }) { (items, err) ->
            dlg.dismiss()
            if (items.isEmpty()) {
                AlertDialog.Builder(a).setTitle("만들지 못했습니다").setMessage(err).setPositiveButton("닫기", null).show()
                return@background
            }
            AlertDialog.Builder(a).setTitle("PDF ${items.size}개를 만들었습니다")
                .setMessage(items.joinToString("\n") { it.name } + if (err.isNotEmpty()) "\n\n못 만든 것:\n$err" else "")
                .setPositiveButton("저장") { _, _ ->
                    if (Build.VERSION.SDK_INT < 29 &&
                        a.checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
                        a.requestPermissions(arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE), 77)
                        Ui.toast(a, "저장 권한을 허용한 뒤 다시 눌러 주세요")
                    } else saveAll(a, items)
                }
                .setNeutralButton("보내기") { _, _ -> shareAll(a, items) }
                .setNegativeButton("닫기", null).show()
        }
    }

    /** (종류, 파일 이름, 쪽 번호) 목록 */
    private fun plan(doc: Doc, pages: List<Int>, kinds: Set<String>, base: String): List<Triple<String, String, Int>> {
        val out = mutableListOf<Triple<String, String, Int>>()
        val w = if (doc.pages.size >= 10) 2 else 1
        fun num(i: Int) = (i + 1).toString().padStart(w, '0') + "쪽"
        for (i in pages) {
            val p = doc.pages.getOrNull(i) ?: continue
            if ("ori" in kinds) out += Triple("ori", "${base}_${num(i)}_원본.jpg", i)
            if ("scn" in kinds && p.scannable) out += Triple("scn", "${base}_${num(i)}_스캔.jpg", i)
            if ("diag" in kinds) out += Triple("diag", "${base}_${num(i)}_진단.zip", i)   // 실패한 쪽도 보낼 수 있게
            if (!p.done) continue
            if ("rec_svg" in kinds) out += Triple("rec_svg", "${base}_${num(i)}_재구성.svg", i)
            if ("rec_png" in kinds) out += Triple("rec_png", "${base}_${num(i)}_재구성.png", i)
        }
        if ("pdf" in kinds) {
            val done = pages.filter { doc.pages.getOrNull(it)?.let { p -> p.done || p.isSheet } == true }
            if (done.size == 1 && pages.size == 1) out += Triple("pdf", "${base}_${num(done[0])}.pdf", done[0])
            else if (done.isNotEmpty()) out += Triple("pdf", "$base.pdf", -1)
        }
        return out
    }

    private fun go(a: Activity, doc: Doc, current: Int, all: Boolean, kinds: Set<String>, base: String, share: Boolean,
                   beforeWork: () -> Unit) {
        Settings.setSaveKinds(a, kinds)
        val pages = if (all) doc.pages.indices.toList() else listOf(current)
        val plan = plan(doc, pages, kinds, base)
        if (plan.isEmpty()) { Ui.toast(a, "저장할 것이 없습니다(변환이 끝난 쪽만 재구성·스캔·PDF를 저장할 수 있습니다)"); return }
        if (Build.VERSION.SDK_INT < 29 && !share &&
            a.checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            a.requestPermissions(arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE), 77)
            Ui.toast(a, "저장 권한을 허용한 뒤 다시 눌러 주세요"); return
        }
        beforeWork()
        val dlg = AlertDialog.Builder(a).setMessage("파일 만드는 중…").setCancelable(false).show()
        Engine.background({ build(a, doc, plan) }) { r ->
            dlg.dismiss()
            val (items, err) = r
            if (items.isEmpty()) {
                AlertDialog.Builder(a).setTitle("만들지 못했습니다").setMessage(err).setPositiveButton("닫기", null).show()
                return@background
            }
            if (share) shareAll(a, items) else saveAll(a, items)
            if (err.isNotEmpty()) Ui.toast(a, err)
        }
    }

    /** 실제 파일들을 앱 폴더(out/export)에 만든다. 백그라운드에서. */
    private fun build(a: Activity, doc: Doc, plan: List<Triple<String, String, Int>>): Pair<List<Item>, String> {
        val dir = File(Pipeline.outDir(a), "export").apply { mkdirs(); listFiles()?.forEach { it.delete() } }
        val items = mutableListOf<Item>()
        val errs = mutableListOf<String>()
        for ((kind, name, i) in plan) {
            try {
                val out = File(dir, name)
                when (kind) {
                    "ori" -> { doc.pages[i].src(doc).copyTo(out, true); items += Item(out, name, "image/jpeg") }
                    "scn" -> { doc.pages[i].scan(doc).copyTo(out, true); items += Item(out, name, "image/jpeg") }
                    "rec_svg" -> { doc.pages[i].svg(doc).copyTo(out, true); items += Item(out, name, "image/svg+xml") }
                    "rec_png" -> {
                        val p = doc.pages[i]
                        val tmp = File(dir, ".png_$i.pdf")
                        val r = Pipeline.exportPdf(a, doc, listOf(p), tmp, forceVector = true)
                        if (!r.optBoolean("ok")) throw RuntimeException(r.optString("error"))
                        renderPng(tmp, out, if (p.widthPx > 0) p.widthPx.coerceIn(1200, 3000) else 2000)
                        tmp.delete()
                        items += Item(out, name, "image/png")
                    }
                    "diag" -> { zipDiag(a, doc.pages[i].dir(doc), out); items += Item(out, name, "application/zip") }
                    "pdf" -> {
                        val ps = if (i >= 0) listOf(doc.pages[i]) else doc.pages.filter { it.done || it.isSheet }
                        val r = Pipeline.exportPdf(a, doc, ps, out)
                        if (!r.optBoolean("ok")) throw RuntimeException(r.optString("error"))
                        items += Item(out, name, "application/pdf")
                    }
                }
            } catch (e: Throwable) {
                errs += "$name: ${e.message ?: e}"
            }
        }
        return items to errs.joinToString("\n")
    }

    /** 쪽 폴더의 파일을 zip으로(편집 원본 .pkl은 크고 기기 밖에선 안 써서 뺀다) + 마지막 파이썬 멈춤 기록 */
    private fun zipDiag(ctx: Context, pageDir: File, out: File) {
        java.util.zip.ZipOutputStream(out.outputStream().buffered()).use { z ->
            fun add(f: File, entry: String) {
                z.putNextEntry(java.util.zip.ZipEntry(entry))
                f.inputStream().use { it.copyTo(z) }
                z.closeEntry()
            }
            pageDir.walkTopDown().filter { it.isFile && !it.name.endsWith(".pkl") }.forEach {
                add(it, it.relativeTo(pageDir).invariantSeparatorsPath)
            }
            val fault = File(File(ctx.cacheDir, "scan2svg"), "py_fault.txt")
            if (fault.isFile && fault.length() > 0) add(fault, "py_fault.txt")
            z.putNextEntry(java.util.zip.ZipEntry("app_info.txt"))
            val pi = ctx.packageManager.getPackageInfo(ctx.packageName, 0)
            z.write(("앱 ${pi.versionName}\n" +
                "기기 ${Build.MANUFACTURER} ${Build.MODEL}, Android ${Build.VERSION.RELEASE} (SDK ${Build.VERSION.SDK_INT})\n" +
                "메모리 페이지 ${android.system.Os.sysconf(android.system.OsConstants._SC_PAGESIZE)} B\n").toByteArray())
            z.closeEntry()
        }
    }

    private fun renderPng(pdf: File, out: File, width: Int) {
        ParcelFileDescriptor.open(pdf, ParcelFileDescriptor.MODE_READ_ONLY).use { fd ->
            PdfRenderer(fd).use { r ->
                r.openPage(0).use { pg ->
                    val h = (width.toFloat() * pg.height / pg.width).toInt()
                    val b = Bitmap.createBitmap(width, h, Bitmap.Config.ARGB_8888)
                    b.eraseColor(Color.WHITE)
                    pg.render(b, null, null, PdfRenderer.Page.RENDER_MODE_FOR_PRINT)
                    out.outputStream().use { b.compress(Bitmap.CompressFormat.PNG, 100, it) }
                    b.recycle()
                }
            }
        }
    }

    private fun shareAll(a: Activity, items: List<Item>) {
        val uris = ArrayList(items.map { Ui.uriFor(a, it.src) })
        val mime = items.map { it.mime }.distinct().singleOrNull() ?: "*/*"
        val i = if (uris.size == 1) Intent(Intent.ACTION_SEND).setType(mime).putExtra(Intent.EXTRA_STREAM, uris[0])
        else Intent(Intent.ACTION_SEND_MULTIPLE).setType(mime).putParcelableArrayListExtra(Intent.EXTRA_STREAM, uris)
        a.startActivity(Intent.createChooser(i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), "보내기"))
    }

    // ───────────── 앱 폴더에 쓰기 ─────────────

    private fun saveAll(a: Activity, items: List<Item>) {
        val dup = items.filter { exists(a, it.name) }
        if (dup.isEmpty()) { write(a, items, overwrite = false); return }
        AlertDialog.Builder(a).setTitle("같은 이름의 파일이 있습니다")
            .setMessage(dup.take(5).joinToString("\n") { it.name } + (if (dup.size > 5) "\n… 모두 ${dup.size}개" else "") +
                "\n\n덮어쓸까요, 아니면 새 이름(… (2))으로 둘 다 둘까요?")
            .setPositiveButton("덮어쓰기") { _, _ -> write(a, items, overwrite = true) }
            .setNeutralButton("둘 다 두기") { _, _ -> write(a, items, overwrite = false) }
            .setNegativeButton("취소", null).show()
    }

    private fun write(a: Activity, items: List<Item>, overwrite: Boolean) {
        var ok = 0
        val errs = mutableListOf<String>()
        for (it in items) {
            try {
                val name = if (overwrite || !exists(a, it.name)) it.name else freeName(a, it.name)
                if (Build.VERSION.SDK_INT >= 29) writeQ(a, it, name, overwrite) else writeLegacy(it, name)
                ok++
            } catch (e: Exception) {
                errs += "${it.name}: ${e.message}"
            }
        }
        val msg = "${ok}개를 저장했습니다 — $WHERE" + if (errs.isNotEmpty()) "\n실패: " + errs.joinToString("; ") else ""
        Ui.toast(a, msg)
    }

    private fun legacyDir() = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOCUMENTS), FOLDER)

    private fun findQ(ctx: Context, name: String): Uri? {
        if (Build.VERSION.SDK_INT < 29) return null
        val col = MediaStore.Files.getContentUri("external")
        ctx.contentResolver.query(col, arrayOf(MediaStore.MediaColumns._ID),
            "${MediaStore.MediaColumns.RELATIVE_PATH}=? AND ${MediaStore.MediaColumns.DISPLAY_NAME}=?",
            arrayOf("${Environment.DIRECTORY_DOCUMENTS}/$FOLDER/", name), null)?.use { c ->
            if (c.moveToFirst()) return android.content.ContentUris.withAppendedId(col, c.getLong(0))
        }
        return null
    }

    private fun exists(ctx: Context, name: String): Boolean =
        if (Build.VERSION.SDK_INT >= 29) findQ(ctx, name) != null else File(legacyDir(), name).exists()

    private fun freeName(ctx: Context, name: String): String {
        val dot = name.lastIndexOf('.')
        val stem = if (dot > 0) name.substring(0, dot) else name
        val ext = if (dot > 0) name.substring(dot) else ""
        for (k in 2..999) {
            val n = "$stem ($k)$ext"
            if (!exists(ctx, n)) return n
        }
        return "${stem}_${System.currentTimeMillis()}$ext"
    }

    private fun writeQ(ctx: Context, it: Item, name: String, overwrite: Boolean) {
        val cr = ctx.contentResolver
        val old = if (overwrite) findQ(ctx, name) else null
        val uri = old ?: cr.insert(MediaStore.Files.getContentUri("external"), ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, it.mime)
            put(MediaStore.MediaColumns.RELATIVE_PATH, "${Environment.DIRECTORY_DOCUMENTS}/$FOLDER/")
        }) ?: throw RuntimeException("저장 자리를 만들지 못함")
        cr.openOutputStream(uri, "wt")!!.use { o -> it.src.inputStream().use { i -> i.copyTo(o) } }
    }

    private fun writeLegacy(it: Item, name: String) {
        val d = legacyDir().apply { mkdirs() }
        it.src.copyTo(File(d, name), overwrite = true)
    }
}
