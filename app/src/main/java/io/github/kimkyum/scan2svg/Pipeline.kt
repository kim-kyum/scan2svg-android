package io.github.kimkyum.scan2svg

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors

/** 사진 → SVG·PDF 변환. 실제 일은 앱에 들어 있는 파이썬(scan2svg.py, svg2pdf.py)이 한다. */
object Pipeline {
    const val TAG = "scan2svg"

    /** 파이썬이 부르는 쪽: 진행 메시지 전달과 OCR. */
    class Bridge(private val ctx: Context, private val onLog: (String) -> Unit,
                 private val onProgress: (Float, String) -> Unit = { _, _ -> },
                 private val onScan: (Int, Int) -> Unit = { _, _ -> }) {
        /** 1단계(펴기·보정)가 끝나 result_scan.jpg가 생겼다 */
        fun scanReady(w: Int, h: Int) = onScan(w, h)

        fun log(s: String) {
            Log.i(TAG, s)
            onLog(s)
        }

        /** 진행도(0~1)와 지금 하는 단계 이름 */
        fun progress(frac: Double, label: String) = onProgress(frac.toFloat(), label)

        fun ocr(path: String): String = Ocr.recognize(path)

        /** 수식 모델 실행(math_ocr.DeviceRunner가 부른다) */
        fun ort(request: String): String = Ort.run(ctx, request)
    }

    fun python(ctx: Context): Python {
        if (!Python.isStarted()) Python.start(AndroidPlatform(ctx.applicationContext))
        return Python.getInstance()
    }

    /** 사용자가 앱에 추가한 글꼴 */
    fun userFontDir(ctx: Context): File = File(ctx.filesDir, "fonts").apply { mkdirs() }

    /** 앱에 함께 넣은 글꼴(assets/fonts)을 파일로 풀어 둔 폴더. 파이썬은 파일 경로로만 글꼴을 읽을 수 있다. */
    fun bundledFontDir(ctx: Context): File {
        val dir = File(ctx.filesDir, "bundled_fonts").apply { mkdirs() }
        val stamp = File(dir, ".stamp")
        val version = try {
            ctx.packageManager.getPackageInfo(ctx.packageName, 0).lastUpdateTime.toString()
        } catch (e: Exception) {
            "0"
        }
        synchronized(this) {
            if (!stamp.exists() || stamp.readText() != version) {
                dir.listFiles()?.forEach { it.delete() }
                for (name in ctx.assets.list("fonts") ?: emptyArray()) {
                    ctx.assets.open("fonts/$name").use { i -> File(dir, name).outputStream().use { i.copyTo(it) } }
                }
                stamp.writeText(version)
            }
        }
        return dir
    }

    fun fontDirs(ctx: Context): Array<String> =
        arrayOf(userFontDir(ctx).absolutePath, bundledFontDir(ctx).absolutePath)

    fun cacheDir(ctx: Context) = File(ctx.cacheDir, "scan2svg").apply { mkdirs() }

    /** 검사·내보내기용 폴더(앱 외부 저장공간, 앱을 지우면 같이 지워진다) */
    fun outDir(ctx: Context): File = File(ctx.getExternalFilesDir(null) ?: ctx.filesDir, "out").apply { mkdirs() }

    fun versions(ctx: Context): String =
        python(ctx).getModule("android_main").callAttr("versions").toString()

    /** 검사용: 글꼴 표본 그림을 out 폴더에 만들고 글꼴별 메모를 돌려준다. */
    fun fontProbe(ctx: Context, extraDirs: List<File>): String =
        python(ctx).getModule("android_main").callAttr(
            "font_probe",
            outDir(ctx).absolutePath,
            (listOf(bundledFontDir(ctx)) + extraDirs).map { it.absolutePath }.toTypedArray(),
        ).toString()

    /** 사진 한 장을 변환해 page_dir에 결과를 남긴다. 오래 걸린다(수십 초): 백그라운드 스레드에서만 부른다. */
    fun runPage(ctx: Context, input: File, pageDir: File, onLog: (String) -> Unit,
                onProgress: (Float, String) -> Unit = { _, _ -> }, onScan: (Int, Int) -> Unit = { _, _ -> },
                noRectify: Boolean = false): JSONObject = try {
        pageDir.mkdirs()
        // 불러온 PDF 쪽은 이미 반듯한 종이 → 용지 찾기·펴기를 건너뛴다
        val opts = JSONObject(Settings.options(ctx)).apply { if (noRectify) put("no_rectify", true) }.toString()
        JSONObject(
            python(ctx).getModule("android_main").callAttr(
                "run_page", input.absolutePath, pageDir.absolutePath, fontDirs(ctx), cacheDir(ctx).absolutePath,
                Bridge(ctx, onLog, onProgress, onScan),
                if (Ort.available(ctx)) Ort.modelDir(ctx).absolutePath else "",
                opts,
            ).toString()
        )
    } catch (e: Throwable) {
        Log.e(TAG, "pipeline failed", e)
        JSONObject().put("ok", false).put("error", e.toString())
    }

    /** 편집 작업 목록을 쪽에 처음부터 다시 적용한다(result.svg·page.pdf·elements.json 갱신). 백그라운드 스레드에서만. */
    fun applyEdits(ctx: Context, pageDir: File, edits: JSONArray): JSONObject = try {
        JSONObject(
            python(ctx).getModule("android_main").callAttr(
                "apply_edits", pageDir.absolutePath, edits.toString(), fontDirs(ctx), cacheDir(ctx).absolutePath,
            ).toString()
        )
    } catch (e: Throwable) {
        Log.e(TAG, "edit failed", e)
        JSONObject().put("ok", false).put("error", e.toString())
    }

    /** 고치기 준비(뒤에서): 쪽 PDF를 한 번 임시로 만들어 글꼴 자료를 파이썬에 기억시킨다. 실패해도 그만. */
    fun warmEdit(ctx: Context, pageDir: File) {
        try {
            python(ctx).getModule("android_main").callAttr("warm_edit", pageDir.absolutePath, fontDirs(ctx), cacheDir(ctx).absolutePath)
        } catch (_: Throwable) {}
    }

    /** 앱이 가진 글꼴 모음 이름들 [[이름, [굵기…]], …] */
    fun fontFamilies(ctx: Context): JSONArray = try {
        JSONArray(python(ctx).getModule("android_main").callAttr("font_families", fontDirs(ctx), cacheDir(ctx).absolutePath).toString())
    } catch (e: Throwable) {
        JSONArray()
    }

    /** 여러 쪽(필기 포함)을 PDF 하나로. 백그라운드 스레드에서만 부른다. */
    fun exportPdf(ctx: Context, doc: Doc, pages: List<Page>, out: File, forceVector: Boolean = false): JSONObject =
        exportPdfMulti(ctx, pages.map { doc to it }, out, doc.title, forceVector)

    /** 여러 묶음의 쪽들을 PDF 하나로(문서함에서 여러 개를 골라 합쳐 내보낼 때) */
    fun exportPdfMulti(ctx: Context, pages: List<Pair<Doc, Page>>, out: File, title: String, forceVector: Boolean = false): JSONObject = try {
        val arr = JSONArray()
        for ((doc, p) in pages) {
            if (!p.svg(doc).exists()) continue
            val o = JSONObject().put("svg", p.svg(doc).absolutePath)
            if (p.ink(doc).exists()) o.put("ink", p.ink(doc).absolutePath)
            if (!forceVector && p.bg == Page.BG_SCAN && p.scan(doc).exists()) o.put("scan", p.scan(doc).absolutePath)
            arr.put(o)
        }
        if (arr.length() == 0) throw RuntimeException("내보낼 쪽이 없습니다(변환이 끝난 쪽만 PDF로 만들 수 있습니다)")
        out.parentFile?.mkdirs()
        val spec = JSONObject().put("title", title).put("pages", arr)
        JSONObject(
            python(ctx).getModule("android_main").callAttr(
                "export_pdf", spec.toString(), out.absolutePath, fontDirs(ctx), cacheDir(ctx).absolutePath,
            ).toString()
        )
    } catch (e: Throwable) {
        Log.e(TAG, "export failed", e)
        JSONObject().put("ok", false).put("error", e.toString())
    }
}

/**
 * 변환 대기열. 쪽을 하나씩 차례로 변환하고, 바뀔 때마다 화면에 알린다(메인 스레드).
 * 앱을 다시 열면 끝나지 않은 쪽을 이어서 변환한다.
 */
object Engine {
    private const val TAG = Pipeline.TAG
    interface Listener {
        fun onPageChanged(docId: String, pageId: String)
    }

    private val worker = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private val listeners = mutableSetOf<Listener>()
    private val queued = mutableSetOf<String>()
    private val progressMap = HashMap<String, Pair<Float, String>>()

    /** 변환 중인 쪽의 진행도(0~1)와 단계 이름. 변환 중이 아니면 null. */
    fun progress(docId: String, pageId: String): Pair<Float, String>? = synchronized(progressMap) { progressMap["$docId/$pageId"] }

    /** 대기 중인 쪽 수(문서 전체) */
    fun pending(): Int = synchronized(queued) { queued.size }
    private var resumed = false

    fun addListener(l: Listener) = synchronized(listeners) { listeners.add(l) }
    fun removeListener(l: Listener) = synchronized(listeners) { listeners.remove(l) }

    private fun notify(doc: Doc, page: Page) {
        val ls = synchronized(listeners) { listeners.toList() }
        main.post { ls.forEach { it.onPageChanged(doc.id, page.id) } }
    }

    /** 앱을 열 때 한 번: 지난번에 끝나지 않은 쪽을 다시 대기열에 넣는다. */
    fun resume(ctx: Context) {
        if (resumed) return
        resumed = true
        for (d in Store.all(ctx)) for (p in d.pages) {
            if (p.status != Page.STATUS_QUEUED && p.status != Page.STATUS_RUNNING) continue
            // 변환하다 앱이 두 번 멈춘 쪽은 다시 돌리지 않는다(열 때마다 다시 멈추는 일을 막는다)
            if (p.tries >= 2) {
                p.status = Page.STATUS_FAILED
                p.message = "변환 중 앱이 멈춰 중단했습니다 — 쪽 메뉴의 '다시 변환'으로 다시 시도할 수 있습니다"
                p.tries = 0
                Store.save(d)
                continue
            }
            enqueue(ctx, d, p, manual = false)
        }
    }

    // 기다리는 변환 일. 일꾼은 차례가 올 때 이 줄의 맨 앞 것을 꺼내 한다 → front로 넣은 쪽이 다음 차례가 된다
    private val order = java.util.ArrayDeque<() -> Unit>()

    /** front: 대기 줄 맨 앞에(지금 변환 중인 쪽 바로 다음). 두 쪽 나누기로 생긴 쪽 등 사용자가 지금 보는 쪽 */
    fun enqueue(ctx: Context, doc: Doc, page: Page, manual: Boolean = true, front: Boolean = false) {
        val key = doc.id + "/" + page.id
        synchronized(queued) { if (!queued.add(key)) return }
        page.status = Page.STATUS_QUEUED
        page.message = "변환 대기 중"
        if (manual) page.tries = 0
        Store.save(doc)
        notify(doc, page)
        val app = ctx.applicationContext
        ConvertService.sync(app)   // 다른 앱으로 가도 변환이 이어지게(알림의 '변환 중')
        val job: () -> Unit = job@{
            try {
                if (Store.get(app, doc.id)?.page(page.id) == null) return@job  // 그 사이 지워짐
                page.status = Page.STATUS_RUNNING
                page.message = "변환 시작"
                page.tries += 1
                Store.save(doc)
                CrashLog.context = "변환: ${doc.title} / 쪽 ${doc.pages.indexOf(page) + 1}"
                CrashLog.mark(app, CrashLog.context + " (사진 ${page.src(doc).length() / 1024}KB)")
                notify(doc, page)
                var last = 0L
                synchronized(progressMap) { progressMap[key] = 0.02f to "준비" }
                val r = Pipeline.runPage(app, page.src(doc), page.dir(doc), { msg ->
                    page.message = msg.trim().lines().firstOrNull() ?: ""
                    val now = System.currentTimeMillis()
                    if (now - last > 300) {
                        last = now
                        notify(doc, page)
                    }
                }, { frac, label ->
                    synchronized(progressMap) { progressMap[key] = frac.coerceIn(0f, 1f) to label }
                    CrashLog.mark(app, CrashLog.context + " · 단계: $label")
                    last = System.currentTimeMillis()
                    notify(doc, page)
                }, { w, h ->
                    page.widthPx = w; page.heightPx = h; page.scanReady = true
                    page.message = "스캔 준비됨 — 재구성 중(그동안 스캔 보기에서 필기할 수 있습니다)"
                    Store.save(doc)
                    notify(doc, page)
                }, noRectify = page.kind == Page.KIND_PDF || page.flat)
                File(page.dir(doc), "log.txt").writeText(r.toString(1))
                if (r.optBoolean("ok") && page.svg(doc).exists()) {
                    val st = r.optJSONObject("stats") ?: JSONObject()
                    val px = st.optJSONArray("page_px")
                    page.widthPx = px?.optInt(0) ?: 0
                    page.heightPx = px?.optInt(1) ?: 0
                    page.seconds = st.optDouble("total_sec", 0.0)
                    page.textLines = st.optJSONObject("counts")?.optInt("text_lines") ?: 0
                    page.spread = st.optDouble("spread", 0.0).takeIf { !it.isNaN() } ?: 0.0
                    page.status = Page.STATUS_DONE
                    if (page.kind == Page.KIND_PDF) page.bg = Page.BG_VECTOR   // 재구성한 PDF 쪽은 재구성 보기로
                    page.message = "완료 — 글자 ${page.textLines}줄 (${"%.0f".format(page.seconds)}초)"
                    val linePx = st.optInt("median_text_px", 0)
                    if (st.optBoolean("low_resolution") && linePx > 0)
                        page.message += " · 글자가 작게 찍혀(줄 높이 ${linePx}px) 잘 못 읽었어요. 원본 화질 사진을 쓰거나 더 가까이서 찍어 주세요(메신저로 받은 사진은 줄어 있어요)"
                } else {
                    page.status = Page.STATUS_FAILED
                    page.message = "변환 실패: " + r.optString("error")
                }
            } catch (e: Throwable) {
                page.status = Page.STATUS_FAILED
                page.message = "변환 실패: $e"
            } finally {
                synchronized(progressMap) { progressMap.remove(key) }
                page.tries = 0
                CrashLog.context = ""
                CrashLog.mark(app, null)
                synchronized(queued) { queued.remove(key) }
                if (Store.get(app, doc.id)?.page(page.id) != null) Store.save(doc)
                notify(doc, page)
                main.post { ConvertService.sync(app) }
            }
        }
        synchronized(order) { if (front) order.addFirst(job) else order.addLast(job) }
        worker.execute { synchronized(order) { order.pollFirst() }?.invoke() }
    }

    /** 백그라운드에서 일을 하고 결과를 메인 스레드로 돌려준다(내보내기 등). 변환과 같은 줄에 서지 않도록 따로 돈다. */
    private val side = Executors.newSingleThreadExecutor()
    fun <T> background(work: () -> T, done: (T) -> Unit) {
        side.execute {
            val r = try {
                work()
            } catch (e: Throwable) {  // 일하다 난 예외로 앱 전체가 멈추지 않게
                Log.e(TAG, "background failed", e)
                null
            }
            @Suppress("UNCHECKED_CAST")
            if (r != null) main.post { try { done(r as T) } catch (e: Throwable) { Log.e(TAG, "background done failed", e) } }
        }
    }
}
