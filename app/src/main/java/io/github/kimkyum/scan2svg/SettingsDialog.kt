package io.github.kimkyum.scan2svg

import android.app.Activity
import android.app.AlertDialog
import android.view.Gravity
import android.widget.LinearLayout
import android.widget.Switch

/** 설정 창: 켜고 끄는 것들을 한눈에 */
object SettingsDialog {
    fun show(a: Activity) {
        val box = Ui.col(a).apply { setPadding(Ui.dpi(a, 20), Ui.dpi(a, 8), Ui.dpi(a, 20), 0) }
        fun row(title: String, desc: String, on: Boolean, set: (Boolean) -> Unit) {
            val r = Ui.row(a).apply { setPadding(0, Ui.dpi(a, 10), 0, Ui.dpi(a, 10)); gravity = Gravity.CENTER_VERTICAL }
            val t = Ui.col(a)
            t.addView(Ui.text(a, title, 16f, Ui.ON, bold = true))
            t.addView(Ui.text(a, desc, 13f, Ui.DIM))
            r.addView(t, LinearLayout.LayoutParams(0, -2, 1f))
            r.addView(Switch(a).apply { isChecked = on; setOnCheckedChangeListener { _, v -> set(v) } })
            box.addView(r)
        }
        row("맞는 글꼴이 없으면 기본 글꼴로", "끄면 그런 줄은 원래 모양 그대로 윤곽(곡선)으로 남깁니다. 다음 변환부터 적용",
            Settings.fallbackFont(a)) { Settings.setFallbackFont(a, it) }
        row("문맥 검사", "사전에 없는 낱말을 모양이 비슷한 아는 낱말로 고칩니다(목묘일 → 목요일). 다음 변환부터 적용",
            Settings.contextCheck(a)) { Settings.setContextCheck(a, it) }
        row("종이를 A4 비율로 펴기", "비율이 A4에 가까운 종이(대부분의 시험지·학습지)는 A4 비율(1:1.414)로 맞춰 폅니다. " +
            "영수증·카드·정사각 메모지처럼 A4와 먼 종이는 저절로 실제 비율로 폅니다. 끄면 언제나 실제 비율로. 다음 변환부터 적용",
            Settings.paperA4(a)) { Settings.setPaperA4(a, it) }
        row("이어 찍기", "사진을 찍으면 앞 장은 뒤에서 변환하고 바로 다음 장을 찍습니다",
            Settings.cameraLoop(a)) { Settings.setCameraLoop(a, it) }
        box.addView(Ui.text(a, "저장 위치: ${Saver.WHERE}", 12f, Ui.DIM).apply { setPadding(0, Ui.dpi(a, 8), 0, Ui.dpi(a, 8)) })
        AlertDialog.Builder(a).setTitle("설정").setView(android.widget.ScrollView(a).apply { addView(box) })
            .setPositiveButton("닫기", null).show()
    }
}
