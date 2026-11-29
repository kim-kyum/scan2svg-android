#!/bin/bash
# 기기 흉내: 앱에 들어가는 글꼴만으로(단순 조판, android_main.run_page 경로) 사진 한 장을 변환한다.
# 쓰는 법: bash dev/sim_device.sh 사진.jpg 출력폴더    (먼저 앱 글꼴을 만들어 둘 것: app/src/main/assets/fonts 또는 SIM_FONTS=폴더)
R=$(cd "$(dirname "$0")/.." && pwd)
SIM_FONTS=${SIM_FONTS:-$R/app/src/main/assets/fonts} python3 "$R/dev/tests/sim_android.py" "$1" "$2"
