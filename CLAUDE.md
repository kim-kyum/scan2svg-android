# scanote-android (Scanote) — 작업 안내 (Claude Code용)

> 저장소 이름은 2026-11-30에 `scan2svg-android` → `scanote-android`로 바뀜. 엔진 파일 이름(`scan2svg.py`)과 applicationId는 그대로.

찍은 문서 사진을 **편집 가능한 요소**로 다시 그리는 안드로이드 앱. 글자는 글꼴·크기·색이 붙은 진짜 글자, 수식은 LaTeX, 상자·선·원은 도형,
손그림은 베지어 곡선, 벡터로 못 바꾸는 사진만 이미지. 원리는 **render-and-compare**: OCR 글을 후보 글꼴로 그려 스캔 잉크와 겹쳐 보고(soft Dice),
잘 겹치지 않으면 바꾸지 않고 원래 모양(윤곽)으로 둔다. 사용자: 겸(한국어로 대화). 기기: 갤럭시 탭 S11 (SM-X730, Android 16).

## 구조

- `app/src/main/python/` — 변환 엔진(Chaquopy, Python 3.10). **여기가 원본**이다.
  - `scan2svg.py` 변환 전체: `prepare()`(용지 찾기·펴기·조명 보정) → `process()`(팔레트, 선 추출, 빈칸 손글씨 분리, 글자 줄 찾기, OCR,
    글꼴 대입 LineFit, 다시 읽기, 문맥 검사, 기본 글꼴 대체, 문서 틀 맞추기 `regularize_layout`, 도형·그림, SVG/미리보기)
  - `edit.py` 편집: `assign_ids`, `elements.json`(앱이 읽는 요소 목록: id·bbox·글자별 x범위 등), `apply_edits(page_dir, ops, faces)`
    (원본 `elements.pkl`에 작업 목록을 처음부터 다시 적용 → result.svg·page.pdf·elements.json 갱신). 범위 작업은 글자 줄을 `id:a` 조각으로 나눈다
  - `korean_lm.py` + `ko_lex.txt.gz` 문맥 검사용 한국어 사전(hunspell-dict-ko 품사 + FrequencyWords 빈도, `ko_lex_LICENSE.txt`)
  - `android_main.py` 앱 진입점: `run_page`(1단계 스캔을 먼저 내고 `bridge.scanReady` → 2단계 재구성), `apply_edits`, `font_families`,
    `export_pdf`, faulthandler로 멈춘 위치를 `cacheDir/scan2svg/py_fault.txt`에 남김
  - `svg2pdf.py`(PDF, 글꼴 넣은 진짜 글자), `math_ocr.py`(Pix2Text MFD/MFR ONNX, ziamath로 다시 그림)
- `app/src/main/java/io/github/kimkyum/scan2svg/` — 코틀린 UI
  - `LibraryActivity`(문서함), `DocActivity`(쪽 보기·도구 막대·쪽 띠 아래/왼쪽/오른쪽 붙이기·진행 알림), `PageView`(확대, 모드 VECTOR/SCAN/PHOTO,
    도구 PEN/HL/ERASER/LASSO/SELECT, S펜·손바닥 무시), `Ink`, `Editor`(고르기·고치기 → edits.json → apply_edits), `Saver`(문서/Scan2SVG에 저장),
    `Settings`/`SettingsDialog`, `Pipeline`(Python 다리 + `Engine` 변환 대기열·진행도·두 번 멈춘 쪽 재시도 막기), `App`/`CrashLog`(멈춤 기록), `Ort`, `Ocr`(ML Kit 한국어)
  - 아이콘: `res/drawable/ic_*.xml` = google/material-design-icons의 Material Symbols(outlined) 벡터. 옮길 때 `android:tint` 속성만 지운다
- `ci/` — 빌드 준비 스크립트: `pick_wheels.py`(Chaquopy 휠 버전 고르기 → gradle -P 인자), `fetch_fonts.sh` + `fonts.txt` + `make_static_fonts.py`
  (google/fonts·각 글꼴 GitHub·DejaVu zip에서 받아 KS 2350자로 줄이고 굵기별 고정 글꼴로 → `app/src/main/assets/fonts/`, 저장소에는 안 넣음),
  `app_models.sh`/`fetch_models.sh`(수식 모델 → `assets/models/`), `build_lexicon.py`
- `dev/` — 로컬 시험: `regress.sh`(합성 사진 2장, 정답 비교), `sim_device.sh`(앱 글꼴만·단순 조판으로 기기 흉내), `tests/`, `testdata/`
- `.github/workflows/` — `build.yml`(arm64 APK → Releases `build-N`, x86_64 에뮬레이터 계기 시험 `PipelineTest.kt` → `ci-test` 가지),
  `math.yml`. cancel-in-progress라 빌드 중 푸시하면 앞 빌드가 취소된다

## 빌드 (윈도우 PC)

준비: JDK 17, Android SDK(platform 34, build-tools), Git for Windows(Git Bash), **Python 3.10**(Chaquopy가 빌드 때 같은 버전을 찾는다: `py -3.10`),
Gradle 8.7(저장소에 gradlew 없음 — 설치하거나 `gradle wrapper --gradle-version 8.7`로 만들어 쓴다). `local.properties`에 `sdk.dir=...`.

```bash
# Git Bash, 저장소 맨 위에서
python ci/pick_wheels.py arm64_v8a,x86_64 > wheels.txt      # 예: -PpythonVersion=3.10 -PnumpyVersion=1.26.2 ...
bash ci/fetch_fonts.sh                                      # 글꼴(처음 한 번, 몇 분)
bash ci/app_models.sh                                       # 수식 모델(처음 한 번)
gradle assembleDebug -Pabis=arm64-v8a -PbuildNumber=<번호> $(cat wheels.txt)
# → app/build/outputs/apk/debug/app-debug.apk
```

- **서명**: `app/scan2svg-prototype.jks`(저장소에 있음)로 debug·release 모두 서명한다. 이 키를 바꾸면 기기의 기존 앱 위에 설치되지 않는다.
- **versionCode = buildNumber**. GitHub 빌드는 run 번호(지금 기기에는 0.1.14~0.1.18). 로컬 빌드는 항상 그보다 크게: 예 `-PbuildNumber=1000`부터 하나씩 올린다.
- 에뮬레이터용은 `-Pabis=x86_64`, 계기 시험은 `assembleDebugAndroidTest` 후 `adb shell am instrument`.
- **이 PC(2026-11-30 준비)**: 도구는 모두 `D:\AndroidBuild`(한글 없는 경로)에 있다. Git Bash에서 `source /d/AndroidBuild/env.sh` 하면
  JDK 17·Gradle 8.7·SDK·adb·Python 3.10(`python3` 포함)이 PATH에 잡힌다. Python 3.10은 py 런처에 등록되지 않았으므로
  gradle에 `-PbuildPython=$BUILD_PY`를 붙인다. 첫 빌드 약 13분.
- `python dev/check_apk.py <apk>` — .so가 16KB 페이지 기기에서 돌 수 있는지 점검(ELF 정렬, APK 안 위치, Chaquopy .imy 안까지)

## 기기에서 확인

- 태블릿: 개발자 옵션 → 무선 디버깅(또는 USB 디버깅). `adb pair`/`adb connect`.
- 설치: `adb install -r app-debug.apk` (실패하면 `INSTALL_FAILED_...` 원인이 나온다). **`adb uninstall` 금지** — 문서함·필기가 앱 안에 있어 지워진다.
  꼭 지워야 하면 먼저 백업: 앱이 debuggable이라 `adb exec-out run-as io.github.kimkyum.scan2svg tar cf - files > backup.tar`
- 로그: `adb logcat -s scan2svg:* AndroidRuntime:E DEBUG:* libc:*` (태그 `Pipeline.TAG`=scan2svg), 네이티브 멈춤은 `adb logcat -b crash`
- 쪽 결과 꺼내기: `adb exec-out run-as io.github.kimkyum.scan2svg tar cf - files/docs/<문서id>/<쪽id> > page.tar`
  (result.svg, result_report.json, elements.json, edits.json, result_scan.jpg, page.pdf, ink.json)

## 로컬 파이썬 시험

- `bash dev/regress.sh` — 기대(2026-11-29 기준): test_photo 18/18(normal·basic), test2_photo 17/18(normal)·16/18(basic). Tesseract(kor) + playwright chromium 필요
- `SIM_FONTS=app/src/main/assets/fonts python dev/tests/sim_android.py 사진.jpg 출력폴더` — 기기 흉내(단, OCR은 Tesseract라 기기의 ML Kit와 결과가 다르다)
- 고친 뒤에는 회귀 시험을 돌리고, 가능하면 기기에서 같은 사진으로 확인한다

## 지켜 온 것

- 커밋 메시지·주석·UI 문구는 한국어(쉬운 말). 사용자에게 보내는 설명도 한국어
- 잘 겹치지 않는 것은 억지로 바꾸지 않는다(원래 모양 유지) — 정확도보다 "틀린 글자로 바꿔 넣기"를 더 경계
- 글꼴·사전 등 넣는 자료는 라이선스 확인(OFL/Apache/UFL, 사전은 GPL·CC BY-SA) 후 라이선스 문서를 함께 넣는다
- 앱 데이터(문서함)를 잃게 하는 일은 사용자에게 먼저 묻는다

## 지금 상태 (2026-11-30)

- 최신 GitHub 빌드 build-18(0.1.18)이 **태블릿에 "앱이 설치되지 않음"으로 설치되지 않는다**. APK 자체는 멀쩡함(압축·서명·정렬·versionCode 확인).
  build-14는 설치됐었다. build-17부터 바뀐 것: 글꼴 대폭 추가(APK 168→184MB), `App`(PyApplication 상속) 매니페스트, WRITE_EXTERNAL_STORAGE(maxSdk 28)
- build-13/14에서 **앱을 열 때마다 네이티브 오류(SIGSEGV)로 멈추는 고리**가 있었다(끝나지 않은 쪽을 자동 재변환 → 다시 멈춤). 원인 위치 미확인.
  build-14부터 두 번 멈춘 쪽은 재시도하지 않고, build-17부터 멈춤 기록 창(파이썬 위치·단계·라이브러리 이름)이 뜬다
- 2026-11-30 점검: build-14·18 서명 키 같음, 매니페스트 차이는 권한 한 줄뿐 → APK 쪽 설치 거부 이유는 못 찾음(기기 오류 코드 필요).
  .so 101개 중 25개가 4KB 정렬(Chaquopy libcrypto/libssl/libsqlite3, onnxruntime JNI, numpy, cv2, freetype) →
  기기가 16KB 페이지면 SIGSEGV 후보. 로컬 빌드 1000(0.1.1000)은 개인 드라이브로 받아 설치·실행 잘 됨(튕김 재현 안 됨)
- 2026-11-30 0.1.1002(앱 이름 Scanote): 종이가 사진 밖으로 나간 사진은 글자·선 방향(소실점)으로 펴고, 남은 기울기·휨을 마저 편다.
  선 찾기를 진하기와 상관없이 하고 네 변이 만나면 상자(rect)로 합침(실제 시험지 도형 9→44개).
  한글 확인 글자 '힣' 때문에 2350자 글꼴 30여 종이 한글 줄에 안 쓰이던 문제 고침(한글 후보 11→73) + 마루 부리·나눔스퀘어 추가.
  **PC에 Tesseract가 없어 dev/regress.sh(글자 정확도)는 아직 못 돌림** — 글자 쪽은 기기 결과로 확인 필요
- 2026-11-30 0.1.1003: 줄 → 글상자 → 테두리 상자 묶음(`find_blocks`, elements.json의 `blocks`, 앱은 처음부터 글상자째 고름,
  `multi` 작업으로 묶음째 옮기기·키우기·글꼴·색·글 고치기·읽지 못한 줄을 글자로), 글상자 안 글꼴·크기·색 통일(`unify_blocks`),
  글자로 바꾼 줄이 덮지 못한 잉크(①② 등)는 지우지 않음, 내용으로 편 쪽은 종이 밖(책상) 잘라내기(`trim_to_paper`, 색이 다르거나 아주 어두운
  온 길이 경계만), 스테이플러 심·펀치 구멍 덮기(`cover_staples_holes`), 문서함 고르기(열기·PDF·합본·이름·삭제), 큰 진행판, 빈 노트 쪽(속지),
  PDF 불러오기(원본 PDF를 그대로 그림, `재구성하기`는 no_rectify), 부분 지우개·색·굵기 막대·필기 복사/붙여넣기, 스캔 전용 카메라(CameraX, `ScanCameraActivity`)
- 2026-11-30 0.1.1004~1006: 작은 글자 줄(26px 미만)은 OCR에 밝기 그림, 글자가 작게 찍힌 사진은 키워서 처리(`upscale_small_text`),
  스캔 카메라 무음 찍기(영상에서 5장 + 초점 맞춤, 엔진 `merge_burst`가 ECC로 맞춰 평균), 용지 찾기에 '종이다움'(밝고 무채색) 그림·가운데 덩어리·
  안쪽이 종이다운 비율 점수 추가(연한 색 책상 위 종이, 멀리서 찍은 종이 넓이 6%부터), 입체 펴기 `curl_flatten`(한 방향으로 휜 원통형 면:
  y = v + (v−cy)·h(x)를 여러 줄로 풀고 호의 길이로 편다, 줄이 0.7px·15% 넘게 곧아질 때만), 글꼴 대폭 추가
- 2026-11-30 0.1.1007: **3차원 입체 모델**(`page3d.py`, `rectify_3d`): 종이를 Z=g(X)(또는 g(Y)) 한 방향으로 휜 판으로 보고 카메라 자세·초점거리·
  g(4차 다항식)를 함께 맞춤(빛줄기-면 교점을 뉴턴법, 레벤버그-마쿼트+휴버, 근거 = 종이 네 변(계단 경계, 상자 선은 무시)·글자 줄·괘선).
  네 변이 출력의 네 변 → 종이 모서리에 맞게 자름. 휜 것(활꼴 0.4%↑)이나 네 변이 또렷할 때만 쓰고, 썼으면 `curl_flatten`은 건너뜀.
  시험: `dev_local\curl3d_test.py`(진짜 3차원으로 휜 종이를 핀홀 카메라로 그려 SIFT 특징점 어긋남 측정; 예전 8~17px → 약 3px).
  `find_page_quad` 점수 매기기를 배열로(같은 결과, 3~5배 빠름, `side`·`refine` 인자). 스캔 카메라: 빠른 찾기(종이다움+볼록 껍질+가장 넓은
  사각형, 매 장) + 정밀 찾기(엔진 `find_page_quad`를 480px 미리보기로, 파이썬 `android_main.find_quad_nv21`, 폰이 가만히 있을 때 보여 줌),
  무음 찍기 EXIF에 35mm 환산 초점거리. 노트·PDF로 시작한 문서 이름('노트 …', PDF는 파일 이름), 좁은 화면(폴드 바깥 화면) 윗줄 두 줄·진행판 띠 위로
- 2026-11-30 0.1.1008 (1007이 크게 망가진 것 고침): ① **종이 테두리가 바탕** — 네 변이 사진 안에 보이면 테두리로 편다. 글자 방향은
  테두리 **안쪽** 것만 보고 6도 넘게 어긋날 때만 버린다(예전엔 사진 전체 글자 방향과 견줘 옆 종이 때문에 맞게 찾은 종이를 버리고 책상째 폈다, diag5).
  ② 꼭짓점으로 펴는 비율을 카메라 모형으로(`true_aspect`, Zhang–He; 비스듬히 찍어도 A4가 A4). ③ 입체 모델 안전장치: 휜 정도 8%↑(근거 줄
  30개 미만이면 3%↑)·펴진 비율이 꼭짓점 비율과 7%↑ 다르면 버림(diag4가 23% 휜 것으로 늘어났다). ④ 펀치 구멍은 지름 2.2%↑·속이 꽉 찬 것만
  (동그라미 숫자 ②③을 지웠다). ⑤ 종이 찾기: 양쪽 밝기가 같은 직선(글자 줄)은 변 후보에서 빼고, 변 바로 바깥이 종이 같으면 감점(글자 줄을
  윗변으로 잡던 것). ⑥ **여러 장 합성**: 무음 찍기 12장을 손실 없는 NV21(`대표_bK.yuv` → 쪽 폴더 `burst_K.yuv`, 머리 16바이트)로 저장,
  엔진 `merge_burst`가 종이 둘레만 반 크기에서 맞춤(칸별 위상 상관 → 호모그래피 → 칸별 루카스-카나데 남은 이동 마당; OpenCV 위상 상관은
  반 픽셀 근처에서 크게 치우쳐 마지막 단계에 쓰지 않음) → 기준과 다를수록 작은 무게로 합침(고스트 막기) → `merged.jpg` 남기고 .yuv는 지움.
  PC에서 5장 약 9초(JPEG 읽기 포함), 종이 위 남은 어긋남 약 0.3px. 시험: `dev_local\prep_all.py`(diag1~5·testdata), `t_merge4.py`.
- 2026-11-30 0.1.1009 (사용자: "인식한 사각형대로 자르는 것은 꼭"): 스캔 카메라가 찍을 때 화면에 보인 사각형을 `대표_quad.txt`
  ("회전 x0 y0 … x3 y3", 센서 방향 0..1) → 쪽 폴더 `quad.txt`로 저장. 엔진(`QUAD_HINT`, `_quad_from_hint`)은 그 사각형을 바탕으로 자른다
  (엔진이 다시 찾은 것이 모서리 4% 안이면 그것, 아니면 변을 1.2% 안의 경계에 맞춤(2% 넘게 움직이면 안 믿음), 아니면 그대로). 합성 기준 장도 첫 장.
  카메라 사각형이 없을 때도 찾은 사각형이 사진 안에 있으면 글자 방향과 견주지 않고 무조건 그것으로 자른다(글자 방향 펴기는 사각형이 없거나 넘칠 때만).
- 2026-11-30 0.1.1010: 앱 아이콘을 "비스듬히 놓인 종이 + 그 위에서 쓰는 펜"으로(사용자 스케치). 적응형 아이콘(전경·배경색·단색 테마용)
  `drawable-anydpi-v26/ic_launcher.xml`, 옛 기기용 `drawable/ic_launcher.xml`. 전부 `dev/make_icon.py`가 만든다(손으로 고치지 말 것).
- 2026-11-30 0.1.1011 (사용자: "1960년대처럼 거의 흑백인 연한 베이지, 테두리, 고급 만년필, IT 상표 말고 고급스럽게, 화면도 로고 색에 맞게"):
  아이콘을 베이지·세피아·바랜 황동 + 모든 도형에 갈색 테두리, 만년필(펜촉 틈·숨구멍·황동 띠·클립), 손글씨 줄·접힌 귀퉁이·두 겹 원으로.
  화면은 어두운 보라 → 밝은 베이지(`Ui.kt` 색, `themes.xml`은 Light + 대화 상자 `Scanote.Dialog`). 단추·칸·팝업에 가는 갈색 테두리(`Ui.LINE`),
  문서함 제목은 바탕체(SERIF). 스캔 카메라는 어두운 채로 두되 막대·셔터·사각형 색을 갈색·상아·황금색으로. 색을 바꿀 땐 Ui.kt·themes.xml·make_icon.py를 같이.
- 2026-11-30 0.1.1012 (사용자: "너무 단순하고 AI가 만든 듯, 종이를 휘고 펜은 가늘게·더 눕혀"): 종이를 휜 면 F(s,t)로(가운데 들림, 오른쪽 아래
  귀퉁이가 말려 뒷면·빗금), 손글씨는 고리 있는 필기체 흉내, 펜은 반폭 2.45·기울기 (0.52,−1). 선 굵기 바깥/안/가는 선 3단계.
  전체는 지름 68 원 안에 자동으로 맞춘다. (사용자는 어려우면 Gemini로 그림을 받아도 되지만 벡터로 옮기는 건 직접 하라고 함)
- 2026-11-30 0.1.1013 (사용자: "흑백으로 딴 게 은근 느낌 있다, 펜은 훨씬 얇게, 종이는 그대로"): 기본 아이콘을 **흑백판**으로
  (흰 바탕 #FFFFFF, 선 #111111, 색판의 `mono` 도형만 — 종이는 테두리만, 펜은 꽉 찬 검정). 펜 반폭 1.3·테두리 0.45, 펜 둘레에
  흰 틈(`mono="halo"`, 흑백판에서만). 베이지 색판은 make_icon.py 안에 그대로 있고(미리보기 오른쪽), 앱 화면 색은 1011의 베이지 그대로.
- 2026-11-30 0.1.1014 (사용자: "마음에 든다, 종이 삐져나가는 것 해결"): 그림 전체를 감싸는 가장 작은 원을 반지름 28.5로(안전 영역 33보다
  넉넉히) 가운데에 맞춤(`R_FIT`). 선 굵기는 크기와 따로 1013과 같게.
- 2026-11-30 0.1.1015 (사용자: "끊기는 간격 줄이고, 클립과 겹치지 않게 종이 내리고, 샤프로(끝 뾰족), 뒤끝은 각지게, 네모 로고 기준 꽉 차게"):
  펜 → 샤프(심·슬리브·원뿔·홈 있는 손잡이·몸통·비스듬히 깎은 끝·노크 단추·클립). 흰 틈 1.5→0.75, 흑백판엔 부분 사이 가는 흰 줄.
  글줄을 위로(TIP_T 0.35) 올려 종이 윗변이 펜 끝에서 s≈21(손잡이 18과 클립 28 사이)에서 겹치게 — 스크립트가 이 값을 출력한다.
  맞춤은 둥근 사각형 기준(|x|^4+|y|^4 ≤ 32.5^4, `SQ_FIT`): 네모 아이콘에선 꽉 차고 동그라미 아이콘에선 모서리가 조금 잘린다.
- 2026-11-30 0.1.1016 (사용자: "샤프 안쪽 디테일 다시는 넣지 마, 심 가늘게, 검색해서 반영, 동그란 로고에서도 벗어나면 안 됨"):
  샤프를 **실루엣만**(안쪽 흰 줄·홈·광택 없음)으로, 실제 제도 샤프 비율(유니 552: 141mm·9mm, 4mm 슬리브)로 — 심 반폭 0.07,
  슬리브 0.19, 오목한 원뿔, 곧은 몸통, 조금 좁은 끝마개의 모서리만 비스듬히(각지게), 몸통에 붙은 클립.
  맞춤은 동그라미(반지름 33)와 둥근 사각형(32.5) 둘 다 만족하는 큰 쪽(`R_FIT`,`SQ_FIT`의 min).
  **아이콘 규칙: 샤프 안쪽에 무늬를 넣지 않는다.**
- 2026-11-30 0.1.1017 (사용자: "클립은 띄우되 앞뒤 굵기가 바뀌면 안 됨, 너무 부드러우니 아주 거친 스케치처럼"): 클립은 몸통에서 0.95 띄운
  가는 판(위끝만 몸통에 붙음), 끝마개도 몸통과 같은 굵기. 흑백판·단색판은 `sk_shapes`로 다시 그림: 선은 흔들리고 필압이 바뀌는
  채운 띠, 종이·귀퉁이는 모서리마다 끊어 삐져나가게 두세 번 긋기, 손글씨는 한 번, 샤프는 가장자리만 살짝 거칠게(안쪽은 그대로 검정).
- 2026-11-30 0.1.1018 (사용자: "두께가 일정하지 않은 흐릿한 펜으로 휙휙 그은 느낌, 두껍게 칠한 느낌 말고"): 흑백판을 **가는 펜 획**으로
  (`gesture`: 시작은 짧게 눌렀다가 끝을 길게 빼며 가늘어짐, 느린 흔들림, 모서리에서 삐져나감, 잉크 진하기 0.78 — 겹친 곳만 진함,
  두 번째 획은 더 가늘고 흐리게 일부만). 샤프도 칠하지 않고 **윤곽만**(속은 흰색으로 뒤의 글줄을 가림), 클립도 윤곽만.
- 2026-11-30 0.1.1019 (로고 확정 — 여러 번 미리보기로만 다듬은 뒤 한 번 빌드): 진한 펜(잉크 1.0, 덧긋기만 반투명), **로트링 600 느낌 샤프**
  (긴 곧은 원뿔·조금 가는 손잡이·납작한 끝+작은 노크·몸통에서 띄운 납작 클립, 부품 경계선 3개만 — 무늬·홈 없음),
  요소마다 획 성격(`STYLE`: 종이는 변마다 길게 세 번, 귀퉁이 두 번, 손글씨 한 번, 샤프 단정하게 두 번), 요소마다 따로 난수(한 곳 고쳐도 다른 곳 그대로).
  획은 채운 띠가 아니라 **둥근 끝·꺾임의 진짜 stroke**(띠가 접혀 생기던 흰 구멍 해결), 굵기는 거의 일정(±6%, 시작·끝만 살짝 가늘게).
  **로고만 고칠 때는 미리보기만 보내고 빌드·배포하지 말 것**(사용자 요청).
- 2026-12-01 0.1.1020 (사용자: "인식은 줄 단위인데 수정은 낱말 단위 → 워드처럼 문서 자체를 편집", "UI·카메라도 로고에 맞게", "로고 배경 아주 옅은 베이지, 다크 모드는 짙은 회색+베이지 그림"):
  - **문단 고치기(워드처럼)**: 엔진 `edit._paragraphs`가 글상자 줄을 문단으로 나눈다(내어쓰기/들여쓰기, 앞 줄 끝에 다음 줄 첫 낱말이 들어갈
    자리가 남으면 문단 끝, 빈 줄, 크기 차이, 글머리 `_BULLET`). elements.json에 `paras`(ids·text·x_first·x_rest·right·baseline·pitch·글꼴 경로).
    새 작업 `{"op":"para","ids":[…],"text":"…\n…"}` = 그 줄들을 지우고 같은 글꼴·크기·너비로 다시 줄바꿈(\n은 새 문단), 줄 수가 바뀌면
    같은 단(가로로 겹치는)의 아래 요소를 모두 밀고 당기며 글상자의 테두리 상자는 아래 변만 늘인다(`shift_below`). 새 줄 id는 `t5:p{n}.{k}`.
  - 앱: 고르기 도구에서 글자를 **두 번 톡**(PageView가 직접 잡음) 또는 '글 고치기' → 그 문단 자리에 같은 글꼴(글꼴 파일 직접)·크기·줄 간격·
    들여쓰기의 EditText가 열림(Editor.openParas, 확대·이동 따라감, 커서·여러 줄 고르기·엔터=새 문단). '완료'/쪽 넘김/화면 나감 = 저장, '취소'·되돌리기 = 버림.
    문단 정보가 없는 예전 쪽은 처음 열 때 한 번 다시 만든다(refreshThen). 시험: `dev_local\para_test.py`, `para_render.py`.
  - 색: `Ui.applyTheme`(낮: #F7F2E8 바탕·#1A1A1A 펜 / 밤: #1C1C1C·#E8DDC7), `values-night/themes.xml`, 테두리는 손으로 그은 펜 선 `Ui.SketchBox`.
    DocActivity는 다크 모드가 바뀌면 recreate(보던 쪽 유지). 아이콘 다크판은 `drawable-night`·`values-night/ic_launcher_colors.xml`.
    카메라는 늘 어둡게(짙은 회색+베이지 `CAM_INK`, 사각형은 찾는 중 흐린 베이지·멈추면 굵은 베이지).
- 2026-12-01 0.1.1021 (사용자: "글꼴 비교를 닮은 것끼리 트리로", "입체 판단에 글자·상자·선 방향", "문맥 검사로 로마자 헷갈림·띄어쓰기", "도형은 웬만하면 직사각형", "글자 크기 더 맞게"):
  - **글꼴 나무** `font_tree`/`tree_scan`: 글꼴마다 시험 글(한글/로마자)을 그린 지문으로 k-평균 나무(잎 8개 이하), 줄마다 위에서 대표만 그려 보며
    점수 높은 3갈래로 내려감. 후보 40개 이하이거나 나무 최고점이 0.4 미만이면 예전처럼 모두 견줌. 끄기: `SCAN2SVG_NO_TREE=1`.
    PC(diag2 영어 문제지): 글꼴 맞추기 129→88초, 견주기 12753→6946번, 평균 점수 0.700→0.705, 영어 줄에 Fira Sans 같은 로마자 글꼴이 잡힘.
  - **문맥 검사 둘째** `_latin_and_spacing_fix`: 로마자 낱말의 숫자·대소문자 헷갈림(`_latin_candidate`: 0→o, I→l, tO→to, vv→w, lt→It, 숫자 쪽 O→0),
    한글 띄어쓰기(사전이 모르는 4글자 이상 덩어리를 둘 다 아는 낱말로 나누기, 잘못 나뉜 두 덩어리 붙이기). 모두 같은 글꼴로 다시 그려 겹쳐 보고 받는다.
    영어 사전은 아직 없음(규칙 + 그림 대조만).
  - **크기**: regularize_layout이 크기만 바꾸던 것을 띄어쓰기 폭으로 줄 폭을 지키게(띄어쓰기 없는 줄은 2% 넘으면 안 바꿈), unify_blocks 크기 맞추기는 10%→5%·더 엄격하게.
  - **직사각형 우선** fit_primitive: 직사각형은 테두리 0.88·채움 0.94부터 받고(다른 도형 0.93·0.965), 비슷하면 직사각형, 변마다 굵기가 조금 달라도 상자로.
  - **입체(휜 종이)**: `_ink_segments(tracks=True)`가 글자 줄의 왼쪽 끝(4줄 이상)·오른쪽 끝(6줄 이상, 양쪽 정렬)을 세로 실마리(vtr)로도 낸다.
    지금까지 세로 실마리는 곧은 세로선뿐이었다. 모델은 여전히 쪽 전체 하나(곳마다의 기울기를 따로 재지는 않음).
- 2026-12-01 0.1.1022 (진단 diag6 영어 학습지·diag7 동아리 전단·diag8 캡처 — `D:\AndroidBuild\diag6~8`):
  - **종이가 사진을 채운 경우**(이미 잘라 낸 스캔·화면 캡처·흰 바탕): `_paper_fills_image`(네 변 띠 중 셋 이상이 종이색)이고 찾은 사각형이
    사진의 55% 미만이면 그건 종이 안의 상자·표 → 사진 전체를 쪽으로, 글자·선 방향으로 기울기만 편다. diag6·diag8이 잘못 잘리던 것 해결, 예전 사진들은 그대로.
  - **기본 글꼴 대체**에 고정폭(mono)도: 로마자·코드 줄은 고정폭 글꼴도 그려 보고, OCR이 넣은 엉뚱한 띄어쓰기(photo. j pg)를 뺀 글도 견준다(-o 같은 옵션은 그대로).
    diag7의 'python scan2svg.py photo.jpg …'가 DejaVu Sans Mono 글자로 바뀜.
  - **원**: 이심률이 낮은 타원(두 반지름 차 8% 안)은 원으로. **원 떼어 내기** `_circle_split`: 다른 도형으로 안 맞는 덩어리에서 허프 원을 찾아
    (둘레의 80% 이상에 잉크) 원 테두리를 따로 떼고 나머지(행성 고리 등)는 따로 맞추거나 경로로.
- 2026-12-01 0.1.1023 (사용자: "로고 실제로 보니 아쉽다 → 시안 여러 개, 펜을 키워 꽉 차게" → 시안 모음 2판에서 **13번** 고름):
  아이콘을 **로우폴리 3톤**으로 바꿈(스케치판은 git 기록에). 장면은 `dev/icon_scene.py`(3D 종이 삼각형 그물 + 로트링 600 비율 육각·팔각 샤프,
  70°로 내려다본 직교 투영, 왼쪽 위 빛, 화가 순서). `dev/make_icon.py`가 `COMPS["P"]`를 3톤(바탕/0.38/잉크)으로 벡터 XML에 옮김:
  같은 톤이 이어지는 면은 한 path(이음새 없게) + 같은 색 0.12 테두리, 샤프 그림자는 `<clip-path>`로 종이 위에만.
  시안 모음 다시 그리기: `python dev/icon_scene.py <폴더> [번호…]`(시안 번호는 STYLES 순서).
- 2026-12-01 0.1.1024 (진단 diag9 생물 모의고사, 사용자: "웬만한 종이는 A4 비율로, 아닐 때만 실제 비율", "저장 이름은 그 파일 이름", "PDF 말고는 설명", "UI도 폴리곤 느낌"):
  - **A4 맞추기** `snap_a4`(prepare 끝, 편 쪽만): 긴 변/짧은 변이 1.22~1.62면 A4(√2)로(짧은 변 유지, 긴 변 2400 넘으면 줄임), page_mm=(210,297).
    '사진 전체'(잘라 낸 스캔·캡처)는 1.33~1.50일 때만(16:10 화면 캡처는 그대로). 설정 "종이를 A4 비율로 펴기"(`paper_a4`, 기본 켬)로 끔.
    diag9 1.259→A4, diag8 캡처 1.328은 그대로, diag2~7은 이미 A4 근처라 거의 그대로.
  - **저장 이름** = 언제나 문서 이름(마지막에 쓴 이름 기억 `save_name`은 안 씀). 사진 불러오기로 만든 새 문서는 첫 사진 파일 이름이 문서 이름(PDF와 같게).
  - 저장 창에 종류별 설명(`Saver.DESC`, PDF 빼고), 고른 종류는 진하게.
  - **UI 로우폴리**: `Ui.PolyBox`(SketchBox 대신) — 모서리를 비스듬히 자른 칸 + 옅은 삼각형 면(위 삼각형 밝게·아래 어둡게) + 곧은 가는 테두리. 
    `Ui.round`가 모두 이것. 셔터는 팔각형. 글 고치기 칸은 면 없이(facets=false). 대화상자 창 자체의 둥근 모서리는 테마 기본 그대로.
    모양 확인용 `D:\AndroidBuild\dev_local\polybox_mock.py`(기기 없이 같은 계산으로 그림).
- 2026-12-01 0.1.1025 (사용자: "로고에서 종이 자체도 배경이랑 색이 대비되면 좋겠다" → 배합 시안 6개 중 **2번**):
  `dev/make_icon.py`가 아이콘 바탕색과 종이(톤 0) 색을 따로 정함(`SCHEMES`, 고른 것 `USE`). 낮: 바탕 #D9CCB0(진한 베이지) + 종이 #FBF8F2,
  다크: 바탕 #1C1C1C + 종이 #3B372F(짙은 회갈색) + 샤프 베이지. 배합 시안 다시 보기: `python dev/make_icon.py --sheet <png>`.
- 2026-12-01 0.1.1026 (진단 diag10 예시 전단·diag11 고급지구과학 — `D:\AndroidBuild\diag10~11`):
  - **글꼴 나무가 놓친 글꼴 줍기**: tree_scan 끝에 상위 3개와 지문이 가장 가까운 10개씩 더 견줌(beam 3→4). 'Science Club…'이 Raleway 0.889 → Poppins Medium 0.981.
  - **파일 이름 띄어쓰기**(`_fix_code_spacing`, 글꼴 맞추기 전): 'scan2svg .py'·'photo. jpg'·'photo.j pg' → 붙임(아는 확장자/점 뒤 1~4글자). 코드 줄 0.627 → 0.936.
    대체 글꼴 단계의 띄어쓰기 빼기도 3글자 조각·점으로 시작/끝나는 조각까지.
  - **도형**: 글자를 뺀 작은 구멍들은 메우고 맞춤, 아주 굵은 띠(두께 > 20u)는 선 후보에서 뺌, 둥근 네모 반지름은 몇 가지를 그려 보고 고름
    → 노란 '문의' 칸이 둥근 네모로. 반지름이 짧은 변의 1/4 넘는 '직사각형'은 덤·낮은 기준 없음 → 행성 반원 지붕이 둥근 네모로 삐져나가던 것 해결.
  - **원본 잘라 두기**(`CROP_ORIGINAL`, prepare): quad.txt가 있고 처음 변환이면 사각형 둘레(5% 여유)만 src.jpg로(전체는 src_full.jpg, 지우지 않음),
    merged.jpg도 같게, `crop.txt`("x0 y0 원래폭 원래높이 초점px")와 잘라 낸 그림 기준 quad.txt(회전 0)를 씀. 원근 계산(true_aspect, page3d.fit)은
    `PRINCIPAL`(원래 사진 가운데)·`FULL_MAX`로 → 다시 변환해도 결과 같음(diag11 두 번 돌려 차이 평균 2).
  - **카메라**: 자동 찍기 단추를 칠한 단추로(왼쪽 아래 "자동 찍기: 켬/끔"), 설정에 '카메라 자동 찍기'(`auto_shoot`)·'소리 없이 찍기'(`silent_shot`, 끄면
    ImageCapture 최고 화질 + quad.txt도 저장). 종이가 화면의 22% 미만이면 "더 가까이" 안내(diag11은 종이가 사진 폭의 30% — 글자 13px).
- 2026-12-01 0.1.1027 (사용자: "코딩 글꼴이랑 한국인이 많이 쓰는 글꼴 추가"): 글꼴 277 → 304개(+62MB, 모두 원본 그대로 `=`).
  나눔바른고딕(Light·Regular·Bold)·나눔바른펜(R·B)·나눔스퀘어 네오(aLt·dEb·eHv, 네이버 OFL), 페이퍼로지 3~9(PT&, OFL),
  D2Coding·Bold(네이버 OFL), Cascadia Code(Regular·Bold·Italic, OFL), Hack(MIT), JetBrains Mono Bold·Italic, Fira Mono(R·M·B).
  목록은 `ci/fonts_1027.txt`(→ `ci/fonts.txt` 끝에도), 라이선스는 `ci/licenses/`·assets LICENSES.txt에 덧붙임.
  받은 zip은 `D:\AndroidBuild\fontdl`(+ `fonts-src/` 캐시). 리디바탕·에스코어드림·지마켓 산스·KoPub·함초롬은 라이선스 미확인이라 뺌.
  `make_static_fonts.py`: zip 안 글꼴의 파일 이름을 zip 이름 없이.
- 2026-12-01 0.1.1028 (사용자: "고른 후보 글꼴도 추가", "소리 없이 찍기 화질 올려", "예시를 누르면 네가 쓰던 것 전부 한 번에"):
  - 글꼴 304 → 318개: Latin Modern(Roman·Sans·Mono, Math — GUST), Victor Mono, Comic Neue(`ci/fonts_1028.txt`).
    경기천년체(공식 내려받기 주소 못 찾음)·서울남산체/한강체(공공누리 4유형) 뺌.
  - **예시 = 시험 사진 모음**: `addSample`이 sample_photo.jpg + `assets/samples/*`(정렬)를 모두 쪽으로 넣고 변환을 줄 세움(제목 '예시 모음').
    assets/samples는 **git에 안 올림**(사용자 문서 사진: diag1~6·8·9·11 + dev/testdata/test2_photo) — `D:\AndroidBuild\dev_local\make_samples.py`로
    다시 만든다(긴 변 3000px, JPEG 90, 약 7MB). 이 폴더가 없으면 예시는 전단 한 장.
  - **소리 없이 찍기 화질**: 분석 영상에 Camera2Interop — EDGE_MODE_HIGH_QUALITY, NOISE_REDUCTION 가장 약하게(MINIMAL→FAST),
    AE 목표 fps를 30 이상 범위 중 하한이 가장 높은 것(짧은 노출 → 흔들림 흐림↓, 잡음은 12장 겹치기로). 기기에서 아직 확인 못 함.
  - 셔터 소리: 한국 기기에서 사진 찍기(ImageCapture)의 셔터 소리는 시스템이 강제 — 앱에서 줄일 수 없음.
- 2026-12-01 0.1.1029 (사용자: "직접 만든 가짜 사진만 많이 만들어도 충분", "SVG로 변환한 뒤 고치는 데 너무 오래 걸림"):
  - **예시 = 가짜 사진 24장**(사용자 문서 사진은 뺌): `dev/tests/make_samples.py [폴더] [장수]`가 앱 글꼴로 11가지 문서(시험지 2단·영어 지문·
    수학+그래프·코드·슬라이드·손글씨 노트·시간표·신문 3단·도형 모음·영수증·메모지)를 그리고 6가지 상황(책상·흰 바탕·휜 종이·흑백 복사
    기울어짐·멀리서·화면 캡처)으로 찍은 것처럼 만든다 → `assets/samples`(git에 안 올림, 약 15MB). 예시는 전단 + 24장 = 25쪽.
  - **고치기 빠르게**: 고칠 때마다 page.pdf를 새로 만들며 글꼴을 다시 읽고 subset하던 것이 대부분(PC 2.3초 중 2초). svg2pdf에
    `_FONT_INFO`(파일별 cmap·폭)·`_EMBED_CACHE`((글꼴, 쓰인 글자 모음)별 넣을 데이터, 64개) → 같은 쪽 두 번째부터 0.38초.
    android_main `_faces`도 폴더 목록이 그대로면 기억. 쪽을 열면 `warm_edit`(뒤에서 임시 PDF 한 번)로 첫 고치기도 빠르게.
- 2026-12-01 0.1.1030 (사용자: "로고 키워", "고치기가 실시간이면", "드래그는 따로 누르는 곳", "예시는 가짜 사진만·사진 아닌 것 빼고·책 두 쪽은 나눌지 물어", "다른 앱으로 가도 백그라운드"):
  - **아이콘 8% 키움**(`make_icon.py` `FIT`=1.08, 환경 변수 ICON_FIT로 시험): 샤프 양 끝이 동그라미 가면(반지름 36)에 거의 닿음.
    → 1031: 사용자 "동그라미로는 잘려도 되니까 15%" → FIT=1.15(네모 아이콘엔 다 들어가고 동그라미에선 샤프 끝이 조금 잘림).
  - **예시**: 슬라이드·화면 캡처·흑백 복사(사진이 아닌 것) 뺌, 펼친 책 두 쪽(`doc_book`, 가운데 그늘) 더함. 앞으로 시험도 이 가짜 사진으로(사용자 사진 말고).
  - **책 두 쪽**: `detect_spread`(가로 1.15~2.1, 가운데 40~60%에 글자 없는 틈 또는 접힌 곳 그늘, 양쪽에 글자) → stats.spread → Page.spread.
    쪽을 열면 한 번 "두 쪽으로 나눌까요?"(spreadAsked) → 스캔을 그 자리에서 잘라 두 쪽으로 넣고 다시 변환, 원래 쪽은 지움. 예시 25장 중 책 2장만 잡힘.
  - **백그라운드 변환**: `ConvertService`(포그라운드 서비스 dataSync + PARTIAL_WAKE_LOCK) — Engine 대기 줄이 생기면 켜고 비면 끔, 알림 "n쪽 남음".
    알림 허용은 문서함에서 한 번 묻는다(거절해도 서비스는 돈다). 뒤에 있을 때 새로 켜는 것은 안드로이드 12+에서 막혀 try로 넘김.
  - **끌어 옮기기**: 고른 것 왼쪽 위 손잡이(✥)를 눌러야만 끈다(고른 것 안을 눌러도 안 옮겨짐). 끄는 동안 그 자리 쪽 그림(base·tile 비트맵)을 잘라
    손가락을 따라 그리고 원래 자리는 종이색으로 — 놓은 뒤 엔진이 새 그림을 줄 때까지 유지(최대 8초).
  - **문단 고치기 미리 보기**: 치다가 0.7초 멈추면 edits+para 작업을 뒤에서 적용해 쪽을 다시 그림(되돌리기 목록엔 안 넣음, 취소면 원래대로).
    작업은 들어오는 즉시 edits·파일에 적고 Engine 일꾼(한 줄)이 차례로 적용, 화면은 가장 나중 작업이 끝날 때만 갱신(jobs·seq).
- **PC에서 글자까지 시험**: Tesseract 대신 Windows 내장 OCR(한국어)로 `D:\AndroidBuild\dev_local\run_winocr.py <사진> <출력>`(앱 글꼴만 씀).
  ML Kit와 결과가 달라 글자 정확도는 기기에서 확인해야 한다
- 실제 문제지 사진에서 인식이 아직 많이 부족하다(기울인 수식 글자 A·B가 섞인 줄, 연필 손글씨)
- 변환이 느려짐: 글꼴 후보 186개(한글 후보가 늘어 글꼴 맞추기는 더 느려질 수 있음), 에뮬레이터 한 쪽 약 90초

## 다음 할 일 (우선순위)

1. build-18 설치 실패 원인 찾기(`adb install`의 정확한 오류) → 고치기
2. 네이티브 멈춤 원인(`adb logcat -b crash`, py_fault.txt) → 고치기
3. 사용자의 실제 문서로 기기에서 인식 개선 반복(ML Kit 결과 기준)
4. 진짜 .docx 내보내기(문단·들여쓰기·표 — 사용자가 "워드 문서를 PDF로 바꾼 것 같은" 결과를 원함)
5. 휘거나 접힌 종이 펴기, 한 줄 안의 한글·로마자·수식 섞임, 속도(글꼴 후보 줄이기), 변환을 포그라운드 서비스로
