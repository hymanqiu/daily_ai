# -*- coding: utf-8 -*-
"""B站投稿（publish_bilibili.py）：没配 cookie 跳过、定时发布时间、参数原样交给 stream_gears.upload、
记录写回分镜表、投过不重投、登录失效 / 风控给人话、cookie 临时文件 0600 且用完删掉、GITHUB_OUTPUT。
全部离线：stream_gears 用假的，不联网、不需要 B站账号。"""

import os, sys, json, stat, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_bili_")
os.environ["DAILY_AI_DATA_DIR"] = TMP
for k in [k for k in os.environ if k.startswith("BILIBILI_") or k in ("TELEGRAM_BOT_TOKEN", "RESEND_API_KEY")]:
    del os.environ[k]
# 本机默认 cookie 文件不能影响「没配 cookie → 跳过」：先指到一个不存在的文件（用到 cookie 的用例自己设 BILIBILI_COOKIES，优先级更高）
os.environ["BILIBILI_COOKIE_FILE"] = os.path.join(TMP, "no_such_cookies.json")
import publish_bilibili as PB
import notify_author

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

D = "2026-10-29"
VDIR = os.path.join(TMP, "video", D); os.makedirs(VDIR)
MP4 = os.path.join(VDIR, f"{D}.mp4"); open(MP4, "wb").write(b"mp4")
open(os.path.join(VDIR, "intro.png"), "wb").write(b"png")
DIGEST = {"date": D, "headline": "今天的标题", "tldr": "导语。",
          "themes": [{"title": "t", "items": [{"url": "https://e.com/a", "title": "第一件事", "summary": "摘要。"}]}]}
json.dump(DIGEST, open(os.path.join(TMP, f"digest_{D}.json"), "w"), ensure_ascii=False)
SL = {"date": D, "headline": "今天的标题", "stories": [{"id": "s1", "url": "https://e.com/a", "title": "第一件事"}],
      "shots": [{"id": 1, "kind": "chapter", "story": "s1", "label": "第一件事", "start": 0.0}],
      "video": {"file": MP4}}
VJ = os.path.join(TMP, f"video_{D}.json")
def reset_sl(**extra):
    json.dump(dict(SL, **extra), open(VJ, "w"), ensure_ascii=False)
GHO = os.path.join(TMP, "gh_output")
os.environ["GITHUB_OUTPUT"] = GHO
open(GHO, "w").close()
def gh_out():
    try: return open(GHO).read()
    finally: open(GHO, "w").close()

sent = []
notify_author.send = lambda subject, body, to=None, label="": sent.append((subject, body)) or "telegram"


class FakeSG:
    def __init__(self, login_err=None, upload_err=None):
        self.login_err, self.upload_err, self.calls, self.cookie_seen = login_err, upload_err, [], None
    def login_by_cookies(self, f):
        self.cookie_seen = (f, open(f).read(), stat.S_IMODE(os.stat(f).st_mode))
        self.cwd_seen = os.getcwd()
        if self.login_err: raise RuntimeError(self.login_err)
        return True
    def upload(self, paths, cookie, title, **kw):
        self.calls.append((paths, cookie, title, kw))
        # 和真 stream_gears 一样：Rust 直接往 1 号描述符写日志，bvid 只在这里出现
        os.write(1, b'INFO biliup::uploader::bilibili: ResponseData { code: 0, data: Some(Object {"aid": Number(1175), '
                    b'"bvid": String("BV1yusf6BE8N")}), message: "OK" }\n')
        if self.upload_err: raise RuntimeError(self.upload_err)


print("1. 设置：默认值、校验")
cfg = PB.settings({})
check("默认：分区 231、不设新版分区、3 小时后公开、web 接口", cfg == {"tid": 231, "tid_v2": None, "delay_h": 3, "submit": "web", "extra_fields": "", "copyright": 1, "declared": False}, cfg)
check("仓库变量能改", PB.settings({"BILIBILI_TID": "201", "BILIBILI_TID_V2": "2097", "BILIBILI_SUBMIT": "APP",
                                    "BILIBILI_DELAY_HOURS": "0", "BILIBILI_EXTRA_FIELDS": '{"x": 1}'})
      == {"tid": 201, "tid_v2": 2097, "delay_h": 0, "submit": "app", "extra_fields": '{"x": 1}', "copyright": 1, "declared": False})
check("AI 创作声明（作者抓包）：版权 3 + creation_statement", PB.settings({"BILIBILI_COPYRIGHT": "3", "BILIBILI_EXTRA_FIELDS": '{"creation_statement": {"id": 1}}'})
      ["declared"] is True)
for env, why in (({"BILIBILI_SUBMIT": "foo"}, "只能是"), ({"BILIBILI_TID": "abc"}, "数字"), ({"BILIBILI_EXTRA_FIELDS": "[1]"}, "JSON 对象"),
                 ({"BILIBILI_DELAY_HOURS": "-1"}, "负数"), ({"BILIBILI_COPYRIGHT": "4"}, "只能是"),
                 ({"BILIBILI_EXTRA_FIELDS": '{"copyright": 3}'}, "BILIBILI_COPYRIGHT"),
                 ({"BILIBILI_EXTRA_FIELDS": '{"tid": 1, "title": "x"}'}, "别写"),
                 ({"BILIBILI_COPYRIGHT": "3"}, "两个一起设"),
                 ({"BILIBILI_EXTRA_FIELDS": '{"creation_statement": {"id": 1}}'}, "两个一起设")):
    try:
        PB.settings(env); check(f"{env} → ValueError", False)
    except ValueError as e:
        check(f"{env} → ValueError（{why}）", why in str(e), str(e))

print("2. 定时发布时间")
N = 1_800_000_000
check("0 → 立即公开（None）", PB.publish_time(0, now=N) is None)
check("3 小时 → +3h", PB.publish_time(3, now=N) == N + 3 * 3600)
check("1 小时 → 抬到 2 小时 15 分（B站最早 2 小时）", PB.publish_time(1, now=N) == N + PB.MIN_DELAY_SEC)
check("1000 小时 → 压到 15 天以内", PB.publish_time(1000, now=N) == N + PB.MAX_DELAY_SEC)

print("3. 没配 cookie / 没装 biliup → skipped")
reset_sl(); gh_out()
check("没配 BILIBILI_COOKIES → skipped，不调 stream_gears", PB.run(VJ, sg=FakeSG()) == "skipped" and "bili_ok=skipped" in gh_out())
os.environ["BILIBILI_COOKIE_FILE"] = os.path.join(TMP, "nope.json")
check("本机默认 cookie 文件不存在也算没配", PB.run(VJ, sg=FakeSG()) == "skipped")
del os.environ["BILIBILI_COOKIE_FILE"]

print("4. 投稿：参数、cookie 临时文件、记录、提醒")
os.environ["BILIBILI_COOKIES"] = '{"cookie_info": "secret"}'
sg = FakeSG(); sent.clear()
r = PB.run(VJ, sg=sg, now=N)
check("投上了 → 1", r == "1" and "bili_ok=1" in gh_out(), r)
paths, cookie, title, kw = sg.calls[0]
check("传的是成片、标题和分发包同一份（2026-11-05 起和 YouTube 一样只写主标题，不带「｜栏目名 日期」）", paths == [MP4] and title == "今天的标题", (paths, title))
check("分区 / 自制（默认版权 1）/ 定时 / 接口 / 封面", kw["tid"] == 231 and kw["copyright"] == 1 and kw["dtime"] == N + 3 * 3600
      and kw["submit"] == "web" and kw["cover"].endswith("intro.png") and kw["tid_v2"] is None, kw)
check("标签逗号分隔、简介带合成声音声明", "," in kw["tag"] and " " not in kw["tag"] and "合成声音" in kw["desc"], kw["tag"])
check("cookie 临时文件：内容就是 secret、权限 0600", sg.cookie_seen[1] == '{"cookie_info": "secret"}' and sg.cookie_seen[2] == 0o600, sg.cookie_seen)
check("cookie 临时文件用完就删", not os.path.exists(sg.cookie_seen[0]))
check("投稿时工作目录在临时目录（upload.log 不落进仓库）、投完切回来",
      os.path.realpath(os.path.dirname(sg.cookie_seen[0])) == os.path.realpath(sg.cwd_seen) and   # macOS 上 /var 是 /private/var 的软链接
       os.getcwd() == _ROOT, (sg.cwd_seen, os.getcwd()))
rec = json.load(open(VJ))["video"].get("bilibili") or {}
check("记录写回分镜表 video.bilibili", rec.get("submitted_at") and rec.get("publish_at") and rec.get("submit") == "web", rec)
check("从 stream_gears 的日志里认出 bvid、记下链接", rec.get("bvid") == "BV1yusf6BE8N" and rec.get("url") == "https://www.bilibili.com/video/BV1yusf6BE8N", rec)
check("没带 AI 声明：提醒里说清楚、给公开时间和怎么设", sent and "没带 AI 声明" in sent[0][0] and "北京时间" in sent[0][0]
      and "BILIBILI_COPYRIGHT" in sent[0][1], sent)

def boom(*a, **k): raise RuntimeError("Telegram 挂了")
_send = notify_author.send; notify_author.send = boom
reset_sl(); gh_out()
r = PB.run(VJ, sg=FakeSG(), now=N)
check("提醒发不出去：投稿仍算成功（bili_ok=1）、记录照写", r == "1" and "bili_ok=1" in gh_out()
      and (json.load(open(VJ))["video"].get("bilibili") or {}).get("submitted_at"), r)
notify_author.send = _send

os.environ["BILIBILI_COPYRIGHT"], os.environ["BILIBILI_EXTRA_FIELDS"] = "3", '{"creation_statement": {"id": 1}}'
reset_sl(); sg_ai = FakeSG(); sent.clear(); PB.run(VJ, sg=sg_ai, now=N)
kw_ai = sg_ai.calls[0][3]
check("设了 AI 声明：不单独提醒（每日汇总里有「B站横屏」那一行）", not sent, sent)
check("设了 AI 声明：版权 3 走专门参数、creation_statement 走附加字段", kw_ai["copyright"] == 3
      and json.loads(kw_ai["extra_fields"]) == {"creation_statement": {"id": 1}}, kw_ai)
del os.environ["BILIBILI_COPYRIGHT"], os.environ["BILIBILI_EXTRA_FIELDS"]
print("5. 投过不重投；BILIBILI_REUPLOAD=1 再投")
sg2 = FakeSG()
check("已有记录 → 跳过、算 1", PB.run(VJ, sg=sg2, now=N) == "1" and not sg2.calls and "bili_ok=1" in gh_out())
os.environ["BILIBILI_REUPLOAD"] = "1"
check("REUPLOAD=1 → 再投一次", PB.run(VJ, sg=sg2, now=N) == "1" and len(sg2.calls) == 1)
del os.environ["BILIBILI_REUPLOAD"]

print("6. 失败：给人话、bili_ok=0、不抛异常")
import io, contextlib
def run_err(sg_):
    reset_sl(); gh_out()
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        r = PB.run(VJ, sg=sg_, now=N)
    return r, buf.getvalue(), gh_out()
r, err, out = run_err(FakeSG(login_err="账号未登录 -101"))
check("cookie 失效 → 0 + 提示重新扫码", r == "0" and "bili_ok=0" in out and "--login" in err, err)
r, err, out = run_err(FakeSG(upload_err="code: 603 系统检测到异常行为"))
check("603 风控 → 0 + 提示换 BILIBILI_SUBMIT", r == "0" and "BILIBILI_SUBMIT" in err, err)
check("失败不写记录（下次还会投）", not (json.load(open(VJ)).get("video") or {}).get("bilibili"))
os.remove(MP4)
r, err, out = run_err(FakeSG())
check("找不到成片 → 0", r == "0" and "bili_ok=0" in out, err)
open(MP4, "wb").write(b"mp4")
check("分镜表路径不存在 → 0", PB.run(os.path.join(TMP, "x.json"), sg=FakeSG()) == "0" and "bili_ok=0" in gh_out())
os.environ["BILIBILI_SUBMIT"] = "foo"
r, err, out = run_err(FakeSG())
check("设置不合法 → 0、提示哪里不对", r == "0" and "BILIBILI_SUBMIT" in err, err)
del os.environ["BILIBILI_SUBMIT"]

print("6b. upload_capture：抓 bvid、日志照样打回、出错也还原描述符")
import subprocess as _sp
code = r"""
import os, sys
sys.path.insert(0, 'scripts')
import publish_bilibili as PB
class G:
    def upload(self, *a, **k):
        os.write(1, b'"bvid": String("BV1AAAAAAAAA")\n'); os.write(2, b'stderr line\n')
        if k.get('boom'): raise RuntimeError('boom')
print('bvid=' + PB.upload_capture(G(), 'x'))
try:
    PB.upload_capture(G(), 'x', boom=True)
except RuntimeError as e:
    print('raised=' + str(e))
print('still-works')
"""
r_ = _sp.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=_ROOT)
check("认出 bvid；日志（含 stderr 那行）原样打回 stdout", "bvid=BV1AAAAAAAAA" in r_.stdout and r_.stdout.count("stderr line") == 2, r_.stdout + r_.stderr)
check("上传抛错：照样抛出、之后 print 还能正常输出（描述符已还原）", "raised=boom" in r_.stdout and r_.stdout.rstrip().endswith("still-works"), r_.stdout)
check("日志里没有 bvid → 返回空", PB.upload_capture(type("N", (), {"upload": lambda self, *a, **k: None})(), "x") == "")

print("7. dry-run / 封面优先缩好的 jpg / 扫码链接")
sg3 = FakeSG(); reset_sl()
check("dry-run 不投、不写记录", PB.run(VJ, dry_run=True, sg=sg3) == "dry-run" and not sg3.calls
      and not (json.load(open(VJ)).get("video") or {}).get("bilibili"))
open(os.path.join(VDIR, PB.YT.THUMB_NAME), "wb").write(b"jpg")
check("封面优先用片头卡原图（分辨率高）", PB.cover_for(MP4).endswith("intro.png"))
os.remove(os.path.join(VDIR, "intro.png"))
check("没有片头卡才用 YouTube 缩好的 jpg", PB.cover_for(MP4).endswith(PB.YT.THUMB_NAME))
open(os.path.join(VDIR, "intro.png"), "wb").write(b"png")
check("扫码链接：嵌套里找 url", PB._qr_url('{"code":0,"data":{"url":"https://passport.bilibili.com/x?a=1","auth_code":"z"}}')
      == "https://passport.bilibili.com/x?a=1")
check("扫码链接：认不出 → None", PB._qr_url("not json") is None and PB._qr_url('{"a": "b"}') is None)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
