"""APK 점검: 네이티브 라이브러리(.so)가 16KB 페이지 기기에서 돌 수 있는지 본다.

안드로이드 15부터 16KB 메모리 페이지를 쓰는 기기가 있다. 이런 기기에서는
  - .so 안의 LOAD 구간 정렬(p_align)이 16KB(0x4000) 이상이어야 하고,
  - 압축하지 않고 넣은 .so는 APK 안에서 16KB 경계에 놓여야 한다.
안 맞으면 설치가 안 되거나(앱이 설치되지 않음) 열 때 SIGSEGV로 멈출 수 있다.

사용: python dev/check_apk.py app-debug.apk
"""
import io
import struct
import sys
import zipfile

PAGE = 0x4000


def elf_min_align(data):
    if data[:4] != b"\x7fELF":
        return None
    is64 = data[4] == 2
    end = "<" if data[5] == 1 else ">"
    if is64:
        phoff, = struct.unpack_from(end + "Q", data, 0x20)
        phentsize, phnum = struct.unpack_from(end + "HH", data, 0x36)
    else:
        phoff, = struct.unpack_from(end + "I", data, 0x1C)
        phentsize, phnum = struct.unpack_from(end + "HH", data, 0x2A)
    aligns = []
    for i in range(phnum):
        off = phoff + i * phentsize
        p_type, = struct.unpack_from(end + "I", data, off)
        if p_type != 1:  # PT_LOAD
            continue
        if is64:
            p_align, = struct.unpack_from(end + "Q", data, off + 48)
        else:
            p_align, = struct.unpack_from(end + "I", data, off + 28)
        aligns.append(p_align)
    return min(aligns) if aligns else None


def main(apk):
    bad = []
    n = 0
    with zipfile.ZipFile(apk) as z, open(apk, "rb") as raw:
        for info in z.infolist():
            if not info.filename.endswith(".so"):
                continue
            n += 1
            data = z.read(info)
            align = elf_min_align(data)
            stored = info.compress_type == zipfile.ZIP_STORED
            # 실제 데이터 위치 = 로컬 헤더 위치 + 30 + 이름 길이 + extra 길이
            raw.seek(info.header_offset)
            hdr = raw.read(30)
            name_len, extra_len = struct.unpack_from("<HH", hdr, 26)
            data_off = info.header_offset + 30 + name_len + extra_len
            msgs = []
            if align is not None and align < PAGE:
                msgs.append("ELF 정렬 0x%x (<16KB)" % align)
            if stored and data_off % PAGE:
                msgs.append("APK 안 위치가 16KB 경계 아님(%d)" % data_off)
            if msgs:
                bad.append((info.filename, msgs))
        names = z.namelist()
        # Chaquopy 파이썬 패키지(.imy 묶음) 안의 .so: 앱이 풀어서 쓰므로 ELF 정렬만 본다
        for info in z.infolist():
            if not info.filename.endswith((".imy", ".zip")):
                continue
            try:
                inner = zipfile.ZipFile(io.BytesIO(z.read(info)))
            except zipfile.BadZipFile:
                continue
            for ii in inner.infolist():
                if ".so" not in ii.filename.rsplit("/", 1)[-1]:
                    continue
                n += 1
                align = elf_min_align(inner.read(ii))
                if align is not None and align < PAGE:
                    bad.append((info.filename + "!" + ii.filename, ["ELF 정렬 0x%x (<16KB)" % align]))
    print("so 파일 %d개, 문제 %d개" % (n, len(bad)))
    for name, msgs in bad:
        print("  %s: %s" % (name, "; ".join(msgs)))
    abis = sorted({p.split("/")[1] for p in names if p.startswith("lib/")})
    print("ABI:", ", ".join(abis))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
