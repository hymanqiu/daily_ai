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
built, texts, videos, docs, photos = [], [], [], [], []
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
              "body": "正文两句 & 符号。", "question": "你装过吗？", "tags": ["AI安全"]}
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
def fake_doc(p, cap): docs.append(os.path.basename(p))
def fake_photos(paths, cap): photos.append(([os.path.basename(p) for p in paths], cap))
def go(**kw):
    built.clear(); texts.clear(); videos.clear(); docs.clear(); photos.clear()
    return PP.run(VJ, shots_dir=SHOTS, build=kw.pop("build", fake_build), send_text=kw.pop("send_text", fake_text),
                  send_video=kw.pop("send_video", fake_video), send_doc=kw.pop("send_doc", fake_doc),
                  send_photos=kw.pop("send_photos", fake_photos),
                  probe=lambda p: 41.6, log=lambda m: None, **kw)

print("1. 没配 Telegram → skipped，什么都不做")
reset(); put_short()
check("skipped、没出竖屏、没发", go() == "skipped" and not built and not texts and "phone_ok=skipped" in gh_out())

print("2. 精修版在：说明 → 小红书组（AI晨读 版视频 + 封面 + 文案）→ 抖音 / 视频号组（NeuronX 版）")
os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"] = "123:abc", "42"
reset(); put_short()
r = go()
check("发完 → 1", r == "1" and "phone_ok=1" in gh_out(), r)
check("精修版不用再出竖屏", not built, built)
check("说明：精修版、今天一条、品牌分工、AI 声明、定时、B站、警告",
      "精修版" in texts[0] and "今天一条" in texts[0] and "小红书发 AI晨读 版" in texts[0] and "抖音、视频号发 NeuronX 版" in texts[0]
      and "AI 生成声明" in texts[0] and "7～9 点" in texts[0] and "B站已自动投" in texts[0] and "⚠ xhs 标题偏长" in texts[0], texts[0])
check("视频：先 AI晨读 版、再 NeuronX 版，带时长", [v[0] for v in videos] == [f"{D}_s1_short_xhs.mp4", f"{D}_s1_short_neuronx.mp4"]
      and videos[0][2] == 41.6 and "小红书 · AI晨读 版" in videos[0][1] and "NeuronX 版" in videos[1][1], videos)
check("每组都发封面原图", docs == [f"{D}_s1_cover_xhs.png", f"{D}_s1_cover_neuronx.png"], docs)
xmsg, nmsg = texts[1], texts[2]
check("小红书组只有小红书文案、结尾 AI晨读", "<b>小红书</b>" in xmsg and "抖音" not in xmsg and "AI晨读" in xmsg and "NeuronX" not in xmsg, xmsg)
check("抖音 / 视频号组：两段、结尾 NeuronX、视频号用短标题", "<b>抖音</b>" in nmsg and "<b>视频号</b>" in nmsg and "NeuronX" in nmsg
      and "AI晨读" not in nmsg and "短标题：<code>视频号短标题</code>" in nmsg, nmsg)
check("标题放 <code>、正文 + 话题放 <pre>、都转义了", "标题：<code>小红书标题 &lt;b&gt;</code>" in xmsg and "<pre>" in xmsg
      and "&amp;" in xmsg and "#AI安全" in xmsg, xmsg)
check("最后是小红书图文；素材包里没有图文卡 → 不发相册，提示去编辑台出图", len(texts) == 4 and texts[3].startswith("<b>小红书图文</b>")
      and not photos and "没出成" in texts[3], [t[:20] for t in texts])
check("说明里提一句最后有图文", "小红书图文" in texts[0], texts[0])
rec = json.load(open(VJ))["video"]["phone_pack"]
check("记录：mode=short、哪件事、两组都发了、图文也记下", rec["mode"] == "short" and rec["story"] == "s1" and rec["sent"] == ["xhs", "neuronx"]
      and rec["sent_at"] and rec["xhs_sent_at"] and rec["xhs_cards"] == 0, rec)
check("没设 DESK_URL：不带「发完记一笔」", not any("记一笔" in t for t in texts))

print("3. 重跑：发过 → 跳过；PHONE_PACK_RESEND=1 全部重发")
check("发过 → 1、什么都不发", go() == "1" and not texts and not videos and "phone_ok=1" in gh_out())
os.environ["PHONE_PACK_RESEND"] = "1"
check("RESEND=1 → 两组 + 图文重发", go() == "1" and len(videos) == 2 and texts[-1].startswith("<b>小红书图文</b>"))
del os.environ["PHONE_PACK_RESEND"]

print("4. 发到一半挂了：已发的记下，重跑只补剩下那组、不重复说明")
reset(); put_short()
calls = {"n": 0}
def flaky_video(p, cap, duration=None):
    calls["n"] += 1
    if calls["n"] == 2:
        raise RuntimeError("HTTP 429：Too Many Requests")
    videos.append(os.path.basename(p))
check("第二组视频报错 → 0", go(send_video=flaky_video) == "0" and "phone_ok=0" in gh_out())
check("小红书组已记下", json.load(open(VJ))["video"]["phone_pack"]["sent"] == ["xhs"])
r = go()
check("重跑只发 NeuronX 组，不再发说明", r == "1" and [v[0] for v in videos] == [f"{D}_s1_short_neuronx.mp4"]
      and not any("手机发布包" in t for t in texts), (videos, texts[:1]))
check("图文在两组之后：第一次挂在半路没发，重跑补上", texts[-1].startswith("<b>小红书图文</b>"))

print("5. 精修版没出成 → 试水版（头条两个品牌各切一条），说明里写明")
reset(); clear_short()
r = go()
check("试水版发完 → 1", r == "1", r)
check("出了头条的两个品牌竖屏", built == [(["s1"], "xhs", os.path.join(SHOTS, "vertical")), (["s1"], "neuronx", os.path.join(SHOTS, "vertical"))], built)
check("说明写明试水版、精修版没出成", "试水版" in texts[0] and "精修版今天没出成" in texts[0], texts[0])
check("试水版没有封面", not docs)
nmsg = texts[2]
check("试水版抖音 / 视频号文案结尾换成 NeuronX", "NeuronX" in nmsg and "AI晨读" not in nmsg, nmsg)
check("试水版小红书文案保留 AI晨读", "AI晨读" in texts[1], texts[1])
rec = json.load(open(VJ))["video"]["phone_pack"]
check("记录 mode=trial", rec["mode"] == "trial" and rec["sent"] == ["xhs", "neuronx"], rec)
put_short()
r = go()
check("之后精修版出来了（重跑）→ 换了 mode，两组重新发精修版", r == "1" and [v[0] for v in videos][0] == f"{D}_s1_short_xhs.mp4", videos)
clear_short(); put_short(date="2026-01-01")
reset()
check("short.json 是别的日期的 → 不用，改发试水版", go() == "1" and built)

print("6. 超 50 MB 只发文案；精修版不在、试水版也出不来 → 0")
reset(); clear_short(); put_short(big="neuronx")
r = go()
check("NeuronX 版超 50 MB：只发提示 + 封面 + 文案", r == "1" and len(videos) == 1 and any("50 MB" in t for t in texts) and len(docs) == 2, texts)
def bad_build(*a, **k): raise RuntimeError("ffmpeg 没有 libass")
reset(); clear_short()
check("都没有 → 0、什么都没发", go(build=bad_build) == "0" and not texts and not videos and "phone_ok=0" in gh_out())
msgs = PP.part_messages([("抖音", {"title": "t", "description": "长" * 2500, "tags": ["AI"]}, "douyin"),
                         ("视频号", {"short_title": "", "description": "长" * 2500, "tags": ["AI"], "warns": ["提示"]}, "channels")])
check("一组的文案超 4000 → 一个平台一条，不在 <pre> 中间切", len(msgs) == 2 and all(m.count("<pre>") == m.count("</pre>") == 1 for m in msgs))
check("视频号没凑出短标题 → 提示自己写；warn 也带上", "请自己写" in msgs[1] and "⚠ 提示" in msgs[1])

print("6b. 小红书图文卡 + 「发完记一笔」链接")
import build_xhs as XH
xp = XH.build_pack(DIGEST)
XD = os.path.join(SHOTS, PP.XHS_DIR); os.makedirs(XD, exist_ok=True)
for c in xp["cards"]:
    open(os.path.join(XD, c["name"]), "wb").write(b"\x89PNG")
os.environ["DESK_URL"] = "https://cut.tail.ts.net:8443/"
clear_short(); put_short()
reset(phone_pack={"mode": "short", "story": "s1", "sent": ["xhs", "neuronx"], "sent_at": "x"})
r = go()
check("两组都发过、图文没发过 → 只发图文（不发视频、不发说明）", r == "1" and not built and not videos and len(texts) == 1, [t[:20] for t in texts])
check("相册：按卡片清单的顺序、一组发完、说明写张数", photos and photos[0][0] == [c["name"] for c in xp["cards"]] and f"{len(xp['cards'])} 张" in photos[0][1], photos)
x = texts[0]
check("图文文案：标题 <code>、正文 + 话题 <pre>、链接到小红书那一行", f"标题：<code>{PP._e(xp['title'])}</code>" in x and "<pre>" in x
      and f'href="https://cut.tail.ts.net:8443/metrics#platform:{D}:xiaohongshu"' in x, x[-200:])
check("再跑：图文也发过 → 什么都不发", go() == "1" and not texts and not photos)
os.remove(os.path.join(XD, xp["cards"][-1]["name"]))
reset(phone_pack={"mode": "short", "story": "s1", "sent": ["xhs", "neuronx"]})
go()
check("缺一张卡 → 不发残缺的一组，只发文案 + 提示", not photos and "没出成" in texts[0])
reset()
go()
check("小红书组的文案带小红书的链接", f"#platform:{D}:xiaohongshu" in texts[1] and "#platform:" + D + ":douyin" not in texts[1], texts[1][-200:])
check("抖音 / 视频号组：各带自己平台的链接", f"#platform:{D}:douyin" in texts[2] and f"#platform:{D}:channels" in texts[2]
      and texts[2].count('<a href="') == 2 and texts[2].count("</a>") == 2, texts[2][-300:])
os.environ["DESK_URL"] = "javascript:alert(1)"
check("DESK_URL 不是 http(s) → 不带链接", PP.desk_link(D, "douyin") == "")
os.environ.pop("DESK_URL")
long = PP.xhs_messages({"title": "t", "body": "长<&" * 3000, "tags": ["AI"], "warns": []}, D)
check("图文正文超长：截正文不截 HTML（<pre> 成对、在上限内、写明截断）", len(long) == 1 and len(long[0]) <= PP.TG_TEXT_MAX
      and long[0].count("<pre>") == long[0].count("</pre>") == 1 and "截断" in long[0], len(long[0]))
XH_cards = XH.build_pack
XH.build_pack = lambda d: dict(XH_cards(d), cards=[{"name": "01_cover.png", "kind": "cover"}])
open(os.path.join(XD, "01_cover.png"), "wb").write(b"\x89PNG")
check("只有 1 张卡（sendMediaGroup 要 2～10 张）→ 不发相册，只发文案", PP.xhs_pack(SL, SHOTS, DIGEST)[1] == [])
XH.build_pack = XH_cards
import shutil as _sh; _sh.rmtree(XD, ignore_errors=True)
wf = open(os.path.join(_ROOT, ".github", "workflows", "news-video.yml"), encoding="utf-8").read()
i_x, i_art = wf.find("python scripts/build_xhs.py"), wf.find("name: news-pack-")
check("工作流：视频 job 在上传素材包之前出图文卡到 xhs/，素材包带上", 0 < i_x < i_art and "output/video/*/xhs/*.png" in wf, (i_x, i_art))
check("工作流：手机发布包带 DESK_URL", "DESK_URL: ${{ secrets.DESK_URL }}" in wf)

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
png = os.path.join(TMP, "c.png"); open(png, "wb").write(b"\x89PNG")
PP.tg_document(png, "封面", opener=opener_ok)
check("sendDocument：封面原图、image/png", seen[-1].full_url.endswith("/sendDocument") and b"Content-Type: image/png" in seen[-1].data
      and b'name="document"; filename="c.png"' in seen[-1].data)
p1, p2 = os.path.join(TMP, "a.png"), os.path.join(TMP, "b.png")
open(p1, "wb").write(b"PNG1"); open(p2, "wb").write(b"PNG2")
PP.tg_photos([p1, p2], "<b>图文</b>", opener=opener_ok)
req = seen[-1]; body = req.data
media = json.loads(body.split(b'name="media"\r\n\r\n')[1].split(b"\r\n--")[0])
check("sendMediaGroup：两张图都在、attach:// 对上、说明只挂第一张", req.full_url.endswith("/sendMediaGroup")
      and [m["media"] for m in media] == ["attach://p0", "attach://p1"] and media[0]["caption"] == "<b>图文</b>" and "caption" not in media[1]
      and b'name="p0"; filename="a.png"' in body and b"PNG2" in body and b"Content-Type: image/png" in body, media)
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

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
