package io.github.kimkyum.scan2svg

import android.content.Context
import org.json.JSONObject

/** 앱 설정(변환 방식). 파이썬 android_main._options가 읽는다. */
object Settings {
    private fun pr(ctx: Context) = ctx.getSharedPreferences("settings", Context.MODE_PRIVATE)

    /** 맞는 글꼴이 없을 때 기본 글꼴(고딕·명조·고정폭)로 글자를 만든다(끄면 원래 모양을 윤곽으로 남긴다) */
    fun fallbackFont(ctx: Context) = pr(ctx).getBoolean("fallback_font", true)
    fun setFallbackFont(ctx: Context, v: Boolean) = pr(ctx).edit().putBoolean("fallback_font", v).apply()

    /** 문맥 검사: 사전에 없는 낱말을 모양이 비슷한 아는 낱말로 고친다 */
    fun contextCheck(ctx: Context) = pr(ctx).getBoolean("context_check", true)
    fun setContextCheck(ctx: Context, v: Boolean) = pr(ctx).edit().putBoolean("context_check", v).apply()

    /** 사진을 찍은 뒤 바로 다음 장을 찍을 수 있게 카메라를 다시 연다 */
    fun cameraLoop(ctx: Context) = pr(ctx).getBoolean("camera_loop", true)
    fun setCameraLoop(ctx: Context, v: Boolean) = pr(ctx).edit().putBoolean("camera_loop", v).apply()

    /** 카메라: 종이가 가만히 잡히면 저절로 찍는다 */
    fun autoShoot(ctx: Context) = pr(ctx).getBoolean("auto_shoot", true)
    fun setAutoShoot(ctx: Context, v: Boolean) = pr(ctx).edit().putBoolean("auto_shoot", v).apply()

    /** 카메라: 소리 없이 찍기(영상에서 12장을 떼어 합침). 끄면 카메라의 사진 찍기(셔터 소리가 나지만 화질이 더 좋다) */
    fun silentShot(ctx: Context) = pr(ctx).getBoolean("silent_shot", true)
    fun setSilentShot(ctx: Context, v: Boolean) = pr(ctx).edit().putBoolean("silent_shot", v).apply()

    /** 저장 파일 이름의 앞부분(마지막에 쓴 것) */
    fun saveName(ctx: Context) = pr(ctx).getString("save_name", "") ?: ""
    fun setSaveName(ctx: Context, v: String) = pr(ctx).edit().putString("save_name", v).apply()

    fun saveKinds(ctx: Context): Set<String> = pr(ctx).getStringSet("save_kinds", setOf("rec_svg")) ?: setOf("rec_svg")
    fun setSaveKinds(ctx: Context, v: Set<String>) = pr(ctx).edit().putStringSet("save_kinds", v).apply()

    /** 종이를 A4 비율로 펴기: 잰 비율이 A4에 가까우면 A4(1:1.414)로 맞춘다. 끄면 언제나 잰 비율 그대로 */
    fun paperA4(ctx: Context) = pr(ctx).getBoolean("paper_a4", true)
    fun setPaperA4(ctx: Context, v: Boolean) = pr(ctx).edit().putBoolean("paper_a4", v).apply()

    fun options(ctx: Context): String = JSONObject()
        .put("fallback_font", fallbackFont(ctx))
        .put("context_check", contextCheck(ctx))
        .put("paper_a4", paperA4(ctx))
        .toString()
}
