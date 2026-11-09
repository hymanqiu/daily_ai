# -*- coding: utf-8 -*-
"""B站竖屏（publish_bilibili_shorts.py）：北京时间定时点、前 N 件、复用 / 现出 NeuronX 竖屏、和横屏共用 AI 声明、
投一条记一条（重跑只补）、一条失败就停、连投之间停顿、没配 cookie 跳过、bili_shorts_ok。
全部离线：stream_gears 和出竖屏都是假的。"""

import os, sys, json, tempfile, datetime, io, contextlib
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_bilishorts_")
os.environ["DAILY_AI_DATA_DIR"] = TMP
for k in [k for k in os.environ if k.startswith("BILIBILI_") or k in ("TELEGRAM_BOT_TOKEN", "RESEND_API_KEY")]:
    del os.environ[k]
# 本机 cookie 文件（默认路径）不能让「没配 cookie → 跳过」失效：指到一个不存在的文件
os.environ["BILIBILI_COOKIE_FILE"] = os.path.join(TMP, "no_such_cookies.json")
GHO = os.path.join(TMP, "gh_output"); open(GHO, "w").close()
os.environ["GITHUB_OUTPUT"] = GHO
import publish_bilibili_shorts as S
import notify_author

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")
def gh_out():
    try: return open(GHO).read()
    finally: open(GHO, "w").close()
BJ = S.PB.BEIJING
def bj(ts): return datetime.datetime.fromtimestamp(ts, BJ).strftime("%m-%d %H:%M")

D = "2026-10-29"
SHOTS = os.path.join(TMP, "shots"); os.makedirs(os.path.join(SHOTS, "vertical"))
DIGEST = {"date": D, "headline": "h", "themes": [{"title": "t", "items": [
    {"url": f"https://e.com/{i}", "title": f"第{i}件事 OpenAI 发布", "summary": f"摘要{i}一。摘要{i}二。摘要{i}三。"} for i in (1, 2, 3)]}]}
json.dump(DIGEST, open(os.path.join(TMP, f"digest_{D}.json"), "w"), ensure_ascii=False)
SL = {"date": D, "headline": "h", "stories": [{"id": f"s{i}", "url": f"https://e.com/{i}", "title": t} for i, t in
                                          ((1, "第1件事 OpenAI 发布"), (2, "第2件事 Claude 发布"), (3, "第3件事"))],
      "shots": [], "video": {}}
VJ = os.path.join(TMP, f"video_{D}.json")
def reset(**video):
    json.dump(dict(SL, video=video), open(VJ, "w"), ensure_ascii=False)
def put_short(sid):
    open(S.short_path(SL, SHOTS, sid), "wb").write(b"v")
NOW = datetime.datetime(2026, 10, 29, 16, 30, tzinfo=datetime.timezone.utc).timestamp()   # 荷兰 17:30 = 北京 00:30
sent = []
notify_author.send = lambda subject, body, to=None, label="": sent.append((subject, body)) or "telegram"

class FakeSG:
    def __init__(self, login_err=None, fail_on=None):
        self.login_err, self.fail_on, self.calls = login_err, fail_on, []
    def login_by_cookies(self, f):
        if self.login_err: raise RuntimeError(self.login_err)
    def upload(self, paths, cookie, title, **kw):
        self.calls.append((paths, title, kw))
        if self.fail_on and self.fail_on in paths[0]: raise RuntimeError("code: 603 系统检测到异常行为")
        n = len(self.calls)
        os.write(1, f'"bvid": String("BV1SHORT000{n}")\n'.encode())
naps, built = [], []
def fake_build(sl, shots_dir, out_dir, stories=(), brand=""):
    built.append((list(stories), brand))
    for sid in stories: put_short(sid)
def go(**kw):
    naps.clear(); built.clear()
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        r = S.run(VJ, shots_dir=SHOTS, sg=kw.pop("sg", None) or FakeSG(), build=fake_build, now=NOW, sleep=naps.append,
                  log=lambda m: None, **kw)
    return r, buf.getvalue()

print("1. 定时点（北京时间）")
check("默认 08:00 / 12:30", S.shorts_settings({})["times"] == [(8, 0), (12, 30)])
check("荷兰 17:30 投 → 当天北京 08:00、12:30", [bj(t) for t in S.slot_times([(8, 0), (12, 30)], 2, NOW)] == ["10-30 08:00", "10-30 12:30"])
noon = datetime.datetime(2026, 10, 30, 3, 0, tzinfo=datetime.timezone.utc).timestamp()      # 北京 11:00 补跑
check("北京 11:00 补跑：12:30 不到 2 小时 15 分 → 顺延到第二天 08:00、12:30",
      [bj(t) for t in S.slot_times([(8, 0), (12, 30)], 2, noon)] == ["10-31 08:00", "10-31 12:30"])
check("件数比时间点多 → 接着排第二天", [bj(t) for t in S.slot_times([(8, 0)], 3, NOW)] == ["10-30 08:00", "10-31 08:00", "11-01 08:00"])
check("now → 立即公开（None）", S.shorts_settings({"BILIBILI_SHORTS_TIMES": "now"})["times"] is None
      and S.slot_times(None, 2, NOW) == [None, None])
check("时间点乱序 / 全角逗号 / 重复 → 排好序去重", S.parse_times("12:30，08:00,8:00") == [(8, 0), (12, 30)])
for raw in ("25:00", "8点", ","):
    try:
        S.parse_times(raw); check(f"{raw!r} → 报错", False)
    except ValueError as e:
        check(f"{raw!r} → 报错（人话）", "BILIBILI_SHORTS_TIMES" in str(e), str(e))
for env in ({"BILIBILI_SHORTS_MAX": "5"}, {"BILIBILI_SHORTS_PAUSE_SEC": "-1"}):
    try:
        S.shorts_settings(env); check(f"{env} → 报错", False)
    except ValueError:
        check(f"{env} → 报错", True)

print("2. 没配 cookie / MAX=0 → skipped")
reset(); gh_out()
check("没配 cookie → skipped、不出片", go()[0] == "skipped" and not built and "bili_shorts_ok=skipped" in gh_out())
os.environ["BILIBILI_COOKIES"] = '{"cookie_info": 1}'
os.environ["BILIBILI_SHORTS_MAX"] = "0"
check("MAX=0 → skipped", go()[0] == "skipped" and "bili_shorts_ok=skipped" in gh_out())
del os.environ["BILIBILI_SHORTS_MAX"]

print("3. 正常投：前 2 件、复用 Shorts 出过的、缺的现出、AI 声明、停顿、记录")
os.environ["BILIBILI_COPYRIGHT"], os.environ["BILIBILI_EXTRA_FIELDS"] = "3", '{"creation_statement": {"id": 1}}'
reset(); put_short("s1"); sent.clear()
sg = FakeSG(); r, _ = go(sg=sg)
check("投完 → 1", r == "1" and "bili_shorts_ok=1" in gh_out(), r)
check("只投前 2 件（s3 不投）", [os.path.basename(c[0][0]) for c in sg.calls] == [f"{D}_s1_shorts.mp4", f"{D}_s2_shorts.mp4"], sg.calls)
check("s1 复用 Shorts 出过的，只现出缺的 s2（NeuronX 品牌）", built == [(["s2"], "neuronx")], built)
kw1, kw2 = sg.calls[0][2], sg.calls[1][2]
check("定时：北京 08:00、12:30", [bj(kw1["dtime"]), bj(kw2["dtime"])] == ["10-30 08:00", "10-30 12:30"])
check("和横屏一样带 AI 声明（版权 3 + creation_statement）", kw1["copyright"] == 3 and "creation_statement" in kw1["extra_fields"])
check("竖屏封面交给 B站自动截帧；标签里有标题里的公司名", kw1["cover"] == "" and "OpenAI" in kw1["tag"] and " " not in kw1["tag"], kw1["tag"])
check("连投之间停 30 秒（只停一次）", naps == [30], naps)
rec = json.load(open(VJ))["video"]["bilibili_shorts"]
check("每件记下 bvid（从日志里认出来）", rec["s1"]["bvid"] == "BV1SHORT0001" and rec["s2"]["bvid"] == "BV1SHORT0002", rec)
check("每件记下（提交时间 / 公开时间 / 标题）", set(rec) == {"s1", "s2"} and rec["s1"]["publish_at"] and rec["s1"]["title"].startswith("第1件事"), rec)
check("带 AI 声明：投成功不单独提醒（每日汇总里有「B站竖屏」那一行）", not sent, sent[-1:])

print("3a. 缺的件有精修版（short_extra/ 的 NeuronX 版）→ 复制过来，不再从横屏切")
reset(); put_short("s1")
os.remove(S.short_path(SL, SHOTS, "s2")) if os.path.exists(S.short_path(SL, SHOTS, "s2")) else None
_ex = os.path.join(SHOTS, "short_extra"); os.makedirs(_ex, exist_ok=True)
open(os.path.join(_ex, "p_s2.mp4"), "wb").write(b"polished")
json.dump({"date": D, "story": "s2", "files": {"neuronx": {"video": "p_s2.mp4"}}}, open(os.path.join(_ex, "short.json"), "w"))
sg_p = FakeSG(); r, _ = go(sg=sg_p)
check("s2 用了精修版（没调出竖屏）、两条都投了", r == "1" and built == [] and len(sg_p.calls) == 2
      and open(S.short_path(SL, SHOTS, "s2"), "rb").read() == b"polished", (r, built, len(sg_p.calls)))
import shutil as _shx; _shx.rmtree(_ex)

print("3b. 2026-10-29 实跑踩到的两个坑")
# ① 工作流传的是相对路径 data/video_<日期>.json；投稿时 chdir 到临时目录，写回记录找不到文件 → 第一条投上就崩、第二条没投
reset(); put_short("s1"); put_short("s2")
_cwd = os.getcwd(); os.chdir(TMP)
try:
    sg_rel = FakeSG(); naps.clear(); built.clear()
    with contextlib.redirect_stderr(io.StringIO()):
        r_rel = S.run(os.path.basename(VJ), shots_dir=SHOTS, sg=sg_rel, build=fake_build, now=NOW, sleep=naps.append, log=lambda m: None)
finally:
    os.chdir(_cwd)
check("相对路径：两条都投上、记录都写回（不崩）", r_rel == "1" and len(sg_rel.calls) == 2
      and set(json.load(open(VJ))["video"]["bilibili_shorts"]) == {"s1", "s2"}, (r_rel, json.load(open(VJ))["video"].get("bilibili_shorts")))
# ② s1 已投、补投 s2：s2 拿第 2 个时间点（12:30），不和 s1 抢 08:00
reset(bilibili_shorts={"s1": {"submitted_at": "x", "bvid": "BV17SxF6FEKw"}}); gh_out()
sg_fill = FakeSG(); r, _ = go(sg=sg_fill)
check("补投 s2：只投 s2，定时是北京 12:30（按它在前 2 件里的位置）", r == "1" and len(sg_fill.calls) == 1
      and sg_fill.calls[0][0][0].endswith("_s2_shorts.mp4") and bj(sg_fill.calls[0][2]["dtime"]) == "10-30 12:30",
      [(c[0][0], bj(c[2]["dtime"])) for c in sg_fill.calls])

print("4. 重跑只补、REUPLOAD 重投")
sg2 = FakeSG()
check("都投过 → 1、不投", go(sg=sg2)[0] == "1" and not sg2.calls)
os.environ["BILIBILI_REUPLOAD"] = "1"
check("REUPLOAD=1 → 再投 2 条", go(sg=sg2)[0] == "1" and len(sg2.calls) == 2)
del os.environ["BILIBILI_REUPLOAD"]

print("5. 失败：一条失败就停、已投的记下；登录失效；设置不对")
reset(); put_short("s1"); put_short("s2"); gh_out()
sg3 = FakeSG(fail_on="_s1_")
r, err = go(sg=sg3); out = gh_out()
check("第一条 603 → 0、第二条不再投、给出换接口的提示", r == "0" and len(sg3.calls) == 1 and "BILIBILI_SUBMIT" in err, err)
check("结果写 bili_shorts_ok=0，不误写横屏的 bili_ok", "bili_shorts_ok=0" in out and "\nbili_ok=" not in "\n" + out, out)
check("失败的不记", not (json.load(open(VJ))["video"].get("bilibili_shorts")))
sg4 = FakeSG(fail_on="_s2_")
r, err = go(sg=sg4)
check("第二条失败：第一条已记下，重跑只补第二条", r == "0" and list(json.load(open(VJ))["video"]["bilibili_shorts"]) == ["s1"]
      and S.todo_stories(json.load(open(VJ)), 2) == ["s2"])
r, err = go(sg=FakeSG(login_err="账号未登录 -101"))
check("登录失效 → 0 + 重新扫码提示", r == "0" and "--login" in err, err)
os.environ["BILIBILI_COPYRIGHT"] = "3"; os.environ.pop("BILIBILI_EXTRA_FIELDS")
r, err = go()
check("AI 声明只设了一半 → 0、提示两个一起设", r == "0" and "两个一起设" in err, err)
os.environ["BILIBILI_EXTRA_FIELDS"] = '{"creation_statement": {"id": 1}}'

print("6. dry-run 不出片不投")
reset(); sg5 = FakeSG()
check("dry-run", go(sg=sg5, dry_run=True)[0] == "dry-run" and not sg5.calls and not built)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
