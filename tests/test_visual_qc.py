# -*- coding: utf-8 -*-
"""成片画面质检（scripts/visual_qc.py）以及它接进日报两条线的地方：check_video.py（横屏）、build_short.py（竖屏）。

用 ffmpeg 现做一条「故意做坏」的片子：正常画面 → 0.6 秒黑屏 → 正常 → 一帧全白 → 正常 → 4 秒完全不动。
没有 ffmpeg 就只跑纯逻辑的部分。
"""
import os, sys, io, json, shutil, tempfile, subprocess

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = tempfile.mkdtemp(prefix="visual_qc_test_")
os.environ["DAILY_AI_USAGE"] = "0"

import visual_qc as Q, check_video as C, build_short as S

ok = fail = 0
def check(n, c, e=""):
    global ok, fail
    if c: ok += 1; print(f"  ✓ {n}")
    else: fail += 1; print(f"  ✗ {n}  {e}")

print("纯逻辑 · 结论怎么拼")
an = {"info": {"fps": 30.0, "duration": 10.0}, "black": [(2.0, 2.6)], "freeze": [(6.0, None)],
      "luma": [40.0] * 100 + [230.0] + [40.0] * 199, "content": [0.05] * 60 + [0.0] * 3 + [0.04] * 237}
hard, soft = Q.findings(an)
check("黑屏、闪帧是硬问题", any("黑屏 2.00–2.60" in x for x in hard) and any("闪帧 @ 3.33" in x for x in hard), hard)
check("画面静止是提醒；片尾没有结束点时用片长补", soft == ["画面静止 6.00–10.00 秒"], soft)
check("不传硬切点就不查切镜空帧", not any("切镜空帧" in x for x in hard))
hard2, _ = Q.findings(an, cuts=[2.0], empty_cuts=[2.0])
check("传了硬切点才查：第 60 帧切进空画面", any("切镜空帧 @ 2.00" in x for x in hard2), hard2)
check("同类问题太多时只列前几条", C._clip_items([str(i) for i in range(9)]) == ["0", "1", "2", "3", "4", "5", "……同类还有 3 处"])

class Boom:
    @staticmethod
    def analyze(*a, **k): raise RuntimeError("decoder exploded")
    @staticmethod
    def findings(*a, **k): return [], []
HAVE = bool(shutil.which("ffmpeg"))
if HAVE:
    r = C.visual_checks({"shots": []}, "/nonexistent.mp4", qc=Boom)
    check("画面质检自己出错：记一句说明，不抛", r["hard"] == [] and "没跑完" in r["notes"][0] and "decoder exploded" in r["notes"][0], r)
    r = S.visual_qc_short(os.path.join(_TMP, "x.mp4"), log=lambda *a: None, qc=Boom)
    check("竖屏同理", r["hard"] == [] and "没跑完" in r["notes"][0], r)

if HAVE:
    print("\n真片子 · 故意做坏的 16:9 成片")
    bad = os.path.join(_TMP, "out", "2026-01-01.mp4")
    os.makedirs(os.path.dirname(bad))
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=30:d=0.6",
                    "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=1", "-f", "lavfi", "-i", "color=c=white:s=640x360:r=30:d=0.034",
                    "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=1", "-f", "lavfi", "-i", "color=c=0x202020:s=640x360:r=30:d=4",
                    "-filter_complex", "[0][1][2][3][4][5]concat=n=6:v=1:a=0", "-pix_fmt", "yuv420p", bad], check=True)
    one = Q.analyze(bad, freeze_sec=3.0)
    check("一遍解码的结果和各单项一致：黑屏", one["black"] == Q.black_segments(bad) and len(one["black"]) == 1, one["black"])
    check("……静止", one["freeze"] == Q.freeze_segments(bad, 3.0) and len(one["freeze"]) == 1, one["freeze"])
    sep = Q.content_series(bad)        # 分两路滤镜时缩放后的取整有万分之一级别的出入，按容差比
    check("……每帧亮度 / 内容像素", one["luma"] == Q.luma_series(bad) and len(one["luma"]) > 200 and len(sep) == len(one["content"])
          and max(abs(x - y) for x, y in zip(one["content"], sep)) < 1e-3)
    no_c = Q.analyze(bad, freeze_sec=3.0, with_content=False)
    check("不要内容像素时少走一路滤镜，其余不变", no_c["content"] == [] and no_c["black"] == one["black"] and no_c["luma"] == one["luma"])

    lum = [40.0] * 30 + [240.0] * 2 + [40.0] * 30 + [240.0] * 90 + [40.0] * 30      # 两帧闪白 + 3 秒白底网页
    fl = Q.find_flashes(lum, [], 30)
    check("白底画面连着白几秒不算闪帧，一闪而过的才算", [i for i, _ in fl] == [30, 31], fl)

    audio = os.path.join(_TMP, "out", "narration.mp3")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=8.6", audio], check=True)
    sl = {"date": "2026-01-01", "narration_chars": 40, "shots": [{"id": 1, "kind": "hook", "start": 0.0, "dur": 8.6, "narration": "测" * 40}],
          "audio": {"file": audio, "duration_sec": 8.6, "provider": C.EXPECTED_PROVIDER},
          "video": {"file": bad, "duration_sec": 8.67, "intro_sec": 0, "subtitles_burned": True}}
    r = C.visual_checks(sl, bad)
    check("check_video：黑屏和闪白进提醒", any("黑屏" in x for x in r["hard"]) and any("全白" in x for x in r["hard"]), r["hard"])
    check("check_video：连续 3 秒不动只记录", any("画面静止" in x for x in r["notes"]) and not any("静止" in x for x in r["hard"]), r)
    sheets = sorted(os.listdir(r["dir"]))
    check("check_video：检查表落在成片旁边的 qc/", r["sheets"] == 1 and sheets == ["sheet_01.jpg"] and r["dir"] == os.path.join(os.path.dirname(bad), "qc"), sheets)

    path = os.path.join(_TMP, "video_2026-01-01.json")
    json.dump(sl, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    argv, out = sys.argv, io.StringIO()
    sys.argv, sys.stdout = ["check_video.py", path, "--no-llm", "--no-email"], out
    try:
        C.main()
    finally:
        sys.argv, sys.stdout = argv, sys.__stdout__
    done = json.load(open(path, encoding="utf-8"))["qc"]
    check("主流程：画面的硬问题写进 warnings（带「画面：」前缀），不算 error（不拦上传）",
          any(w.startswith("画面：黑屏") for w in done["warnings"]) and not any("黑屏" in e for e in done["errors"]), done)
    check("主流程：只记录的那些在 qc.visual.notes，不在 warnings", any("静止" in x for x in done["visual"]["notes"])
          and not any("静止" in w for w in done["warnings"]) and done["visual"]["sheets"] == 1, done.get("visual"))
    check("主流程：日志里有检查表和只记录的提示", "逐秒截图检查表 1 张" in out.getvalue() and "只记录，不进提醒" in out.getvalue())

    sys.argv, sys.stdout = ["check_video.py", path, "--no-llm", "--no-email", "--no-visual"], io.StringIO()
    try:
        C.main()
    finally:
        sys.argv, sys.stdout = argv, sys.__stdout__
    done = json.load(open(path, encoding="utf-8"))["qc"]
    check("--no-visual：不看画面", "visual" not in done and not any("画面：" in w for w in done["warnings"]), done)

    print("\n真片子 · 竖屏")
    vert = os.path.join(_TMP, "short", "s.mp4")
    os.makedirs(os.path.dirname(vert))
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=270x480:r=30:d=3",
                    "-pix_fmt", "yuv420p", vert], check=True)
    logs = []
    r = S.visual_qc_short(vert, log=logs.append)
    check("正常的竖屏片子：没有问题、出了检查表", r["hard"] == [] and r["notes"] == [] and r["sheets"] == 1 and r["video"] == "s.mp4", r)
    check("检查表在 short/qc/ 里", os.path.exists(os.path.join(os.path.dirname(vert), "qc", "sheet_01.jpg")))
    check("日志提到检查表", any("检查表 1 张" in x for x in logs), logs)
else:
    print("  - 没有 ffmpeg，跳过真片子")

print("\n哨兵")
src = io.open("scripts/visual_qc.py", encoding="utf-8").read()
import re
doc = src.split('"""')[1]
flags = set(re.findall(r'add_argument\("(--[a-z-]+)"', src))
check("visual_qc.py 的参数都写在用法里", all(f in doc for f in flags), [f for f in flags if f not in doc])
cv = io.open("scripts/check_video.py", encoding="utf-8").read()
check("check_video.py 的文档写了画面质检和开关", "--no-visual" in cv.split('"""')[1] and "VIDEO_VISUAL_QC" in cv.split('"""')[1])
bs = io.open("scripts/build_short.py", encoding="utf-8").read()
check("build_short.py 的文档写了开关", "SHORT_VISUAL_QC" in bs.split('"""')[1])
check("竖屏的画面结果不进 RECORD_KEYS（不写回分镜表、重渲不带旧结果）", "visual_qc" not in S.RECORD_KEYS)
wf = io.open(".github/workflows/news-video.yml", encoding="utf-8").read()
check("工作流把两份检查表留成产物", "news-qc-${{" in wf and "news-qc-short-${{" in wf)

shutil.rmtree(_TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
