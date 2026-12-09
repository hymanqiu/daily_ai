# -*- coding: utf-8 -*-
"""手机发布包（send_phone_pack.py）：没配 Telegram 跳过、出小红书人设竖屏、先说明再每件事「视频 + 三个平台文案」、
超 50 MB 只发文案、发一件记一件（重跑只补剩下的）、HTML 转义、超长按平台拆、Telegram 报错带原因、multipart 拼对。
全部离线：出竖屏和 Telegram 都是假的。"""

import os, sys, io, json, tempfile, urllib.error, urllib.request
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_phone_")
os.environ["DAILY_AI_DATA_DIR"] = TMP
for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "PHONE_PACK_RESEND"):
    os.environ.pop(k, None)
GHO = os.path.join(TMP, "gh_output"); open(GHO, "w").close()
os.environ["GITHUB_OUTPUT"] = GHO
os.environ["DAILY_AI_USAGE"] = "0"
os.environ["PHONE_PACK_XHS"] = "1"          # 旧用例按「小红书也发」写；默认只发 NeuronX 见末尾用例
import send_phone_pack as PP

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")
def gh_out():
    try: return open(GHO).read()
    finally: open(GHO, "w").close()

D = "2026-10-29"
U1, U2 = "https://e.com/a", "https://e.com/b"
DIGEST = {"date": D, "headline": "标题", "tldr": "导语。",
          "themes": [{"title": "t", "items": [{"url": U1, "title": "第一件 <b>事</b> & 符号", "summary": "摘要一。摘要二。"},
                                              {"url": U2, "title": "第二件事", "summary": "另一条摘要。"}]}]}
json.dump(DIGEST, open(os.path.join(TMP, f"digest_{D}.json"), "w"), ensure_ascii=False)
SL = {"date": D, "headline": "标题", "stories": [{"id": "s1", "url": U1, "title": "第一件 <b>事</b> & 符号"},
                                                 {"id": "s2", "url": U2, "title": "第二件事"}],
      "shots": [{"id": 1, "kind": "chapter", "story": "s1", "label": "第一件事小标题", "start": 0.0},
                {"id": 2, "kind": "chapter", "story": "s2", "label": "第二件事小标题", "start": 5.0}],
      "video": {"bilibili": {"submitted_at": "2026-10-29T10:00:00+00:00"}}}
VJ = os.path.join(TMP, f"video_{D}.json")
SHOTS = os.path.join(TMP, "shots")
def reset(**video):
    sl = json.loads(json.dumps(SL)); sl["video"].update(video)
    json.dump(sl, open(VJ, "w"), ensure_ascii=False)

import build_short as BS
SHORT = os.path.join(SHOTS, "short")
built, texts, videos, docs = [], [], [], []
def fake_build(sl, shots_dir, out_dir, stories=(), brand=""):
    built.append((list(stories), brand, out_dir))
    os.makedirs(out_dir, exist_ok=True)
    outs = []
    for sid in stories:
        p = os.path.join(out_dir, f"{D}_{sid}_{brand}.mp4")
        open(p, "wb").write(b"v" * 100)
        outs.append(p)
    return outs
def put_short(big=None, date=D):
    """模拟 build_short 刚出过的精修版：short.json + 两个版本的视频和封面。"""
    os.makedirs(SHORT, exist_ok=True)
    script = {"titles": {"xhs": "小红书标题 <b>", "douyin": "抖音标题", "channels": "视频号短标题"},
              "body": "正文两句 & 符号。", "tags": ["AI安全"]}
    files = {}
    for b in ("xhs", "neuronx"):
        v, c = f"{D}_s1_short_{b}.mp4", f"{D}_s1_cover_{b}.png"
        open(os.path.join(SHORT, v), "wb").write(b"v" * (60_000_000 if big == b else 100))
        open(os.path.join(SHORT, c), "wb").write(b"png")
        files[b] = {"video": v, "cover": c}
    json.dump({"date": date, "story": "s1", "title": "第一件事", "warnings": ["xhs 标题偏长"], "posts": BS.posts(script),
               "files": files}, open(os.path.join(SHORT, "short.json"), "w"), ensure_ascii=False)
def clear_short():
    import shutil; shutil.rmtree(SHORT, ignore_errors=True)
def fake_text(t): texts.append(t)
def fake_video(p, cap, duration=None): videos.append((os.path.basename(p), cap, duration))
def go(**kw):
    built.clear(); texts.clear(); videos.clear(); docs.clear()
    return PP.run(VJ, shots_dir=SHOTS, build=kw.pop("build", fake_build), send_text=kw.pop("send_text", fake_text),
                  send_video=kw.pop("send_video", fake_video),
                  probe=lambda p: 41.6, log=lambda m: None, **kw)

print("1. 没配 Telegram → skipped，什么都不做")
reset(); put_short()
check("skipped、没出竖屏、没发", go() == "skipped" and not built and not texts and "phone_ok=skipped" in gh_out())

print("2. 精修版在：AI晨读 版视频 → NeuronX 版视频 → 一条文案（状态 + 三个平台）；不发封面、不发单独的说明、不发图文（11-11 停）")
os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"] = "123:abc", "42"
reset(); put_short()
r = go()
check("发完 → 1", r == "1" and "phone_ok=1" in gh_out(), r)
check("精修版不用再出竖屏", not built, built)
check("视频：先 AI晨读 版、再 NeuronX 版，带时长", [v[0] for v in videos] == [f"{D}_s1_short_xhs.mp4", f"{D}_s1_short_neuronx.mp4"]
      and videos[0][2] == 41.6 and "小红书 · AI晨读 版" in videos[0][1] and "NeuronX 版" in videos[1][1], videos)
check("不发封面（上传时从视频里选）", not hasattr(PP, "tg_document"))
check("消息：只有一条文案（没有单独的说明、没有图文）", len(texts) == 1 and "图文" not in texts[0], [t[:30] for t in texts])
c = texts[0]
check("文案最上面一行：日期、精修版、哪件事；有警告才附上；固定提醒不再发",
      c.startswith(f"📱 <b>{D} · 精修版</b>") and "第一件事" in c.split("\n")[0] and "⚠ xhs 标题偏长" in c
      and "AI 生成声明" not in c and "7～9 点" not in c, c[:200])
check("三个平台按顺序在同一条里", c.index("<b>小红书</b>") < c.index("<b>抖音</b>") < c.index("<b>视频号</b>"), c[:300])
xseg, nseg = c.split("<b>抖音</b>")[0], c.split("<b>抖音</b>")[1]
check("小红书那段结尾 AI晨读，抖音 / 视频号结尾 NeuronX", "AI晨读" in xseg and "NeuronX" not in xseg and "NeuronX" in nseg and "AI晨读" not in nseg)
check("视频号用短标题；标题放 <code>、正文 + 话题放 <pre>、都转义了", "短标题：<code>视频号短标题</code>" in c
      and "标题：<code>小红书标题 &lt;b&gt;</code>" in c and c.count("<pre>") == 3 and "&amp;" in c and "#AI安全" in c, c)
check("图文停了：没有相册接口", not hasattr(PP, "tg_photos") and not hasattr(PP, "xhs_pack"))
rec = json.load(open(VJ))["video"]["phone_pack"]
check("记录：mode=short、哪件事、三步都发了、want=3", rec["mode"] == "short" and rec["story"] == "s1"
      and rec["sent"] == ["xhs", "neuronx", "copy"] and rec["want"] == 3 and rec["sent_at"] and "xhs_sent_at" not in rec, rec)
check("没设 DESK_URL：不带「发完记一笔」", not any("记一笔" in t for t in texts))

print("3. 重跑：发过 → 跳过；PHONE_PACK_RESEND=1 全部重发")
check("发过 → 1、什么都不发", go() == "1" and not texts and not videos and "phone_ok=1" in gh_out())
os.environ["PHONE_PACK_RESEND"] = "1"
check("RESEND=1 → 两条视频 + 文案重发", go() == "1" and len(videos) == 2 and len(texts) == 1 and texts[0].startswith("📱"))
del os.environ["PHONE_PACK_RESEND"]

print("4. 发到一半挂了：已发的记下，重跑只补剩下的")
reset(); put_short()
calls = {"n": 0}
def flaky_video(p, cap, duration=None):
    calls["n"] += 1
    if calls["n"] == 2:
        raise RuntimeError("HTTP 429：Too Many Requests")
    videos.append(os.path.basename(p))
check("第二条视频报错 → 0", go(send_video=flaky_video) == "0" and "phone_ok=0" in gh_out())
check("AI晨读 版已记下", json.load(open(VJ))["video"]["phone_pack"]["sent"] == ["xhs"])
r = go()
check("重跑只发 NeuronX 版 + 文案", r == "1" and [v[0] for v in videos] == [f"{D}_s1_short_neuronx.mp4"]
      and len(texts) == 1 and texts[0].startswith("📱"), (videos, [t[:20] for t in texts]))

print("5. 精修版没出成 → 试水版（头条两个品牌各切一条），状态行写明")
reset(); clear_short()
r = go()
check("试水版发完 → 1", r == "1", r)
check("出了头条的两个品牌竖屏", built == [(["s1"], "xhs", os.path.join(SHOTS, "vertical")), (["s1"], "neuronx", os.path.join(SHOTS, "vertical"))], built)
c = texts[0]
check("状态行写明试水版、精修版没出成", "试水版" in c.split("\n")[0] and "精修版今天没出成" in c, c[:200])
xseg, nseg = c.split("<b>抖音</b>")[0], c.split("<b>抖音</b>")[1]
check("试水版：小红书结尾 AI晨读、抖音 / 视频号结尾 NeuronX", "AI晨读" in xseg and "NeuronX" in nseg and "AI晨读" not in nseg, nseg[-200:])
rec = json.load(open(VJ))["video"]["phone_pack"]
check("记录 mode=trial", rec["mode"] == "trial" and rec["sent"] == ["xhs", "neuronx", "copy"], rec)
put_short()
r = go()
check("之后精修版出来了（重跑）→ 换了 mode，重新发精修版", r == "1" and [v[0] for v in videos][0] == f"{D}_s1_short_xhs.mp4", videos)
clear_short(); put_short(date="2026-01-01")
reset()
check("short.json 是别的日期的 → 不用，改发试水版", go() == "1" and built)

print("6. 超 50 MB 只发提示；精修版不在、试水版也出不来 → 0")
reset(); clear_short(); put_short(big="neuronx")
r = go()
check("NeuronX 版超 50 MB：只发提示，文案照发", r == "1" and len(videos) == 1 and any("50 MB" in t for t in texts) and any(t.startswith("📱") for t in texts), texts)
def bad_build(*a, **k): raise RuntimeError("ffmpeg 没有 libass")
reset(); clear_short()
check("都没有 → 0、什么都没发", go(build=bad_build) == "0" and not texts and not videos and "phone_ok=0" in gh_out())
msgs = PP.part_messages([("抖音", {"title": "t", "description": "长" * 2500, "tags": ["AI"]}, "douyin"),
                         ("视频号", {"short_title": "", "description": "长" * 2500, "tags": ["AI"], "warns": ["提示"]}, "channels")])
check("文案超 4000 → 一个平台一条，不在 <pre> 中间切", len(msgs) == 2 and all(m.count("<pre>") == m.count("</pre>") == 1 for m in msgs))
check("视频号没凑出短标题 → 提示自己写；warn 也带上", "请自己写" in msgs[1] and "⚠ 提示" in msgs[1])

print("6b. 「发完记一笔」链接")
os.environ["DESK_URL"] = "https://cut.tail.ts.net:8443/"
clear_short(); put_short()
reset()
go()
c = texts[0]
for key in ("xiaohongshu", "douyin", "channels"):
    check(f"文案里 {key} 那段带自己平台的链接", f"#platform:{D}:{key}" in c, c[-300:])
check("链接都是成对的 <a href>", c.count('<a href="') == 3 and c.count("</a>") == 3)
os.environ["DESK_URL"] = "javascript:alert(1)"
check("DESK_URL 不是 http(s) → 不带链接", PP.desk_link(D, "douyin") == "")
os.environ.pop("DESK_URL")
wf = open(os.path.join(_ROOT, ".github", "workflows", "news-video.yml"), encoding="utf-8").read()
check("工作流：不再出小红书图文卡、素材包不带 xhs/", "scripts/build_xhs.py" not in wf and "output/video/*/xhs/" not in wf)
check("工作流：手机发布包带 DESK_URL", "DESK_URL: ${{ secrets.DESK_URL }}" in wf)

print("6c. 第 2 条（short_extra/；2026-11-04 起抖音 / 视频号，11-11 起小红书也发）")
EXTRA = os.path.join(SHOTS, "short_extra")
def put_extra(story="s2", date=D, brands=("xhs", "neuronx")):
    os.makedirs(EXTRA, exist_ok=True)
    script = {"titles": {"xhs": "第二条小红书标题", "douyin": "第二条抖音标题", "channels": "第二条短标题"}, "body": "第二条正文。", "tags": ["AI"]}
    files = {}
    for b in brands:
        v = f"{D}_{story}_short_{b}.mp4"
        open(os.path.join(EXTRA, v), "wb").write(b"v" * 100)
        files[b] = {"video": v, "cover": "c.png"}
    json.dump({"date": date, "story": story, "title": "第二件事", "warnings": [], "posts": BS.posts(script),
               "files": files}, open(os.path.join(EXTRA, "short.json"), "w"), ensure_ascii=False)
def clear_extra():
    import shutil; shutil.rmtree(EXTRA, ignore_errors=True)
reset(); put_short(); put_extra()
r = go()
check("有第 2 条：四条视频（AI晨读 版 → NeuronX 版 → 第 2 条小红书版 → 第 2 条 NeuronX 版）", r == "1" and [v[0] for v in videos] ==
      [f"{D}_s1_short_xhs.mp4", f"{D}_s1_short_neuronx.mp4", f"{D}_s2_short_xhs.mp4", f"{D}_s2_short_neuronx.mp4"]
      and "小红书 · 第 2 条" in videos[2][1] and "抖音 / 视频号 · 第 2 条" in videos[3][1], videos)
c = texts[0]
check("还是一条文案：状态行写明第 2 条三个平台都有，小红书 / 抖音 / 视频号各两段", len(texts) == 1 and "＋ 第 2 条「第二件事」：小红书 / 抖音 / 视频号" in c
      and c.count("<b>小红书</b>") == 1 and "<b>小红书 · 第 2 条</b>" in c and "标题：<code>第二条小红书标题</code>" in c
      and "<b>抖音 · 第 2 条</b>" in c and "短标题：<code>第二条短标题</code>" in c
      and c.index("<b>视频号</b>") < c.index("<b>小红书 · 第 2 条</b>") < c.index("<b>抖音 · 第 2 条</b>"), c[:500])
x2 = c.split("<b>小红书 · 第 2 条</b>")[1].split("<b>抖音 · 第 2 条</b>")[0]
check("第 2 条小红书那段结尾 AI晨读，不是 NeuronX", "AI晨读" in x2 and "NeuronX" not in x2, x2)
rec = json.load(open(VJ))["video"]["phone_pack"]
check("记录：五步、want=5", rec["sent"] == ["xhs", "neuronx", "extra_xhs", "extra", "copy"] and rec["want"] == 5, rec)
check("重跑：发过 → 不再发", go() == "1" and not videos and not texts)
reset(phone_pack={"mode": "short", "story": "s1", "sent": ["xhs", "neuronx", "copy"], "want": 3}); put_extra()
r = go()
check("第 2 条后补（文案已发过）：只补第 2 条两条视频 + 各自的文案", r == "1"
      and [v[0] for v in videos] == [f"{D}_s2_short_xhs.mp4", f"{D}_s2_short_neuronx.mp4"]
      and len(texts) == 2 and "小红书 · 第 2 条" in texts[0] and "抖音" not in texts[0]
      and "抖音 · 第 2 条" in texts[1] and "<b>小红书</b>" not in texts[1], (videos, [t[:40] for t in texts]))
reset(); clear_extra(); put_extra(brands=("neuronx",))
r = go()
check("旧的第 2 条（只有 NeuronX 版）→ 照旧只发抖音 / 视频号，状态行写明", r == "1"
      and [v[0] for v in videos][2:] == [f"{D}_s2_short_neuronx.mp4"] and "这条没有小红书版" in texts[0]
      and "小红书 · 第 2 条" not in texts[0] and json.load(open(VJ))["video"]["phone_pack"]["want"] == 4, (videos, texts[0][:200]))
reset(); clear_extra(); put_extra(brands=("xhs",))
check("第 2 条只有小红书版（NeuronX 版不在）→ 不发第 2 条", PP.extra_pack(json.load(open(VJ)), SHOTS, "s1") is None)
clear_extra()
reset(); put_extra(story="s1")
check("和第 1 条是同一件事 → 不发第 2 条", PP.extra_pack(json.load(open(VJ)), SHOTS, "s1") is None)
put_extra(date="2026-10-01")
check("不是这一期的 → 不发第 2 条", PP.extra_pack(json.load(open(VJ)), SHOTS, "s1") is None)
clear_extra()
check("没出第 2 条 → 照旧三步", PP.extra_pack(json.load(open(VJ)), SHOTS, "s1") is None)
wf = open(os.path.join(_ROOT, ".github", "workflows", "news-video.yml"), encoding="utf-8").read()
i_s, i_e, i_a, i_p = (wf.find("build_short.py \"data/video_${{ needs.video.outputs.date }}.json\" --record\n"), wf.find("--record --extra"),
                      wf.find("name: news-short-"), wf.find("python scripts/send_phone_pack.py"))
check("工作流：精修版 → 第 2 条 → 产物（带 short_extra/）→ 手机发布包", 0 < i_s < i_e < i_a < i_p and "output/video/*/short_extra/*.mp4" in wf, (i_s, i_e, i_a, i_p))

print("7. 真的 Telegram 调用：multipart、报错原因、不回显 token")
class Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False
seen = []
def opener_ok(req, timeout=0):
    seen.append(req); return Resp(json.dumps({"ok": True, "result": {}}).encode())
mp4 = os.path.join(TMP, "x.mp4"); open(mp4, "wb").write(b"\x00\x01VIDEO")
PP.tg_video(mp4, "<b>s1</b>", duration=41.6, opener=opener_ok)
req = seen[-1]
body = req.data
check("sendVideo：multipart、带 chat_id / 竖屏宽高 / 时长 / 文件本体", req.full_url.endswith("/sendVideo")
      and req.get_header("Content-type").startswith("multipart/form-data; boundary=")
      and b'name="chat_id"\r\n\r\n42' in body and b'name="height"\r\n\r\n1920' in body and b'name="duration"\r\n\r\n42' in body
      and b'filename="x.mp4"' in body and b"\x00\x01VIDEO" in body, body[:300])
PP.tg_text("hi", opener=opener_ok)
check("sendMessage：JSON、parse_mode=HTML", json.loads(seen[-1].data)["parse_mode"] == "HTML")
def opener_400(req, timeout=0):
    raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(b'{"ok":false,"description":"Bad Request: can\'t parse entities"}'))
try:
    PP.tg_text("x", opener=opener_400); check("400 → 抛错", False)
except RuntimeError as e:
    check("400 → 带 Telegram 的原因、不带 token", "can't parse entities" in str(e) and "123:abc" not in str(e), str(e))
def opener_notok(req, timeout=0):
    return Resp(b'{"ok": false, "description": "chat not found"}')
try:
    PP.tg_text("x", opener=opener_notok); check("ok=false → 抛错", False)
except RuntimeError as e:
    check("ok=false → 抛错带原因", "chat not found" in str(e))

print("8. 发太快（429）：按 retry_after 等一下再试一次；再 429 就报错")
naps = []
PP.time.sleep = lambda sec: naps.append(sec)
n429 = {"n": 0}
def opener_429_once(req, timeout=0):
    n429["n"] += 1
    if n429["n"] == 1:
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {},
                                     io.BytesIO(b'{"ok":false,"description":"Too Many Requests: retry after 7","parameters":{"retry_after":7}}'))
    return Resp(b'{"ok": true}')
naps.clear()
PP._call(urllib.request.Request("https://api.telegram.org/botX/sendMessage"), opener_429_once, 5, sleep=lambda s: naps.append(s))
check("429 一次 → 等 7 秒重试成功；成功后隔 1 秒", n429["n"] == 2 and naps == [7, PP.SEND_GAP_SEC], (n429, naps))
def opener_429(req, timeout=0):
    raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {},
                                 io.BytesIO(b'{"ok":false,"description":"Too Many Requests: retry after 999","parameters":{"retry_after":999}}'))
naps.clear()
try:
    PP._call(urllib.request.Request("https://api.telegram.org/botX/sendMessage"), opener_429, 5, sleep=lambda s: naps.append(s))
    check("连着 429 → 抛错", False)
except RuntimeError as e:
    check("连着 429 → 只重试一次、最多等 60 秒、然后抛错带原因", naps == [60] and "Too Many Requests" in str(e), (naps, str(e)))

print("9. 观点（2026-11-16）：有候选、没选 → 文案后面加一条「选一个观点」带填表链接；选过了就不发；最终版只发这一条")
def put_takes(take=""):
    m = json.load(open(os.path.join(SHORT, "short.json")))
    m["script"] = {"takes": ["我认为 <残留> 更值得在意。", "在我看来审核才是关键。"]}
    m["take"] = take
    if take:
        m["posts"] = BS.posts({"titles": {"xhs": "小红书标题", "douyin": "抖音标题", "channels": "视频号短标题"},
                               "body": "正文。", "tags": ["AI安全"]}, take)
    json.dump(m, open(os.path.join(SHORT, "short.json"), "w"), ensure_ascii=False)
os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SERVER_URL"] = "me/daily_ai", "https://github.com"
reset(); clear_short(); put_short(); put_takes()
r = go()
check("发完 → 1；文案一条 + 选观点一条", r == "1" and len(texts) == 2, [t[:30] for t in texts])
tm = texts[-1]
check("选观点那条：编号列出候选（HTML 转义）、填表链接指向 short-take.yml、提醒素材包只留 1 天",
      "1. 我认为 &lt;残留&gt; 更值得在意。" in tm and "2. 在我看来审核才是关键。" in tm
      and 'href="https://github.com/me/daily_ai/actions/workflows/short-take.yml"' in tm and "1 天" in tm and "第 1 条" in tm, tm)
reset(); clear_short(); put_short(); put_takes(take="我认为残留更值得在意。")
go()
check("已经选过观点 → 不再发「选一个观点」", len(texts) == 1 and "选一个观点" not in texts[0], [t[:30] for t in texts])
os.environ.pop("GITHUB_REPOSITORY")
reset(); clear_short(); put_short(); put_takes()
go()
check("本机没有仓库信息 → 不带链接，写明去 Actions 里运行哪个工作流", "short-take.yml" in texts[-1] and "href" not in texts[-1], texts[-1])

print("9b. --final：这一条的 NeuronX 版、小红书版视频 + 带观点的三段文案")
reset(); clear_short(); put_short(); put_takes(take="我认为残留更值得在意。")
texts.clear(); videos.clear()
r = PP.run_final(VJ, "short", shots_dir=SHOTS, send_text=fake_text, send_video=fake_video, probe=lambda p: 40.0, log=lambda m: None)
check("发完 → 1；先 NeuronX 版再小红书版", r == "1" and [v[0] for v in videos] == [f"{D}_s1_short_neuronx.mp4", f"{D}_s1_short_xhs.mp4"]
      and "最终版" in videos[0][1], videos)
check("文案：开头说明是带观点的最终版，三个平台的正文都带「我的看法」",
      texts and "最终版（带观点）" in texts[0] and "我的看法：我认为残留更值得在意。" in texts[0]
      and texts[0].count("我的看法：我认为残留更值得在意。") >= 4, texts[:1])
clear_short()
check("最终版不在 → 0", PP.run_final(VJ, "short", shots_dir=SHOTS, send_text=fake_text, send_video=fake_video, log=lambda m: None) == "0")
os.environ.pop("TELEGRAM_BOT_TOKEN")
check("没配 Telegram → skipped", PP.run_final(VJ, "short", shots_dir=SHOTS, log=lambda m: None) == "skipped")
os.environ["TELEGRAM_BOT_TOKEN"] = "123:abc"

print("9c. 只重出某一条（short-redo 选了一条）：发「重出版」+ 这一条的选观点")
reset(); clear_short(); put_short(); put_takes()
texts.clear(); videos.clear()
r = PP.run_final(VJ, "short", shots_dir=SHOTS, send_text=fake_text, send_video=fake_video, probe=lambda p: 40.0, log=lambda m: None)
check("重出版：说明 + 视频 + 文案 + 选观点", r == "1" and "重出版" in texts[0] and "重出版" in videos[0][1]
      and "选一个观点" in texts[-1] and "第 1 条" in texts[-1] and "最终版" not in texts[0], [t[:40] for t in texts])

print("9d. 不加观点（2026-11-17）：记进分镜表、回一句，不重渲")
reset(short={"story": "s1", "title": "第一件事", "take": ""})
texts.clear()
r = PP.run_no_take(VJ, "short", send_text=fake_text, log=lambda m: None)
_v = json.load(open(VJ))["video"]["short"]
check("记下 take_skipped、回一句「发之前那版」", r == "1" and _v["take_skipped"] is True and _v["take"] == ""
      and len(texts) == 1 and "不加观点" in texts[0] and "第 1 条" in texts[0], (r, _v, texts))
reset()
check("这一条没出过竖屏 → 0", PP.run_no_take(VJ, "short_extra", send_text=fake_text, log=lambda m: None) == "0")
reset(); clear_short(); put_short(); put_takes()
go()
check("选观点那条提示：不适合加观点就直接发", "不加观点" in texts[-1] and "直接发上面那版" in texts[-1])

print("10. 默认只发 NeuronX 版（2026-12-09）：没有小红书视频和小红书文案")
os.environ.pop("PHONE_PACK_XHS")
reset(); clear_short(); put_short()
go()
check("只发 NeuronX 视频", [v[0] for v in videos] == [f"{D}_s1_short_neuronx.mp4"], videos)
check("文案只有抖音 / 视频号", len(texts) == 1 and "<b>抖音</b>" in texts[0] and "<b>视频号</b>" in texts[0] and "<b>小红书</b>" not in texts[0], [t[:60] for t in texts])
os.environ["PHONE_PACK_XHS"] = "1"

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
