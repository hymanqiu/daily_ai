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

built, texts, videos, photos = [], [], [], []
def fake_build(sl, shots_dir, out_dir, stories=(), brand=""):
    built.append((list(stories), brand, out_dir))
    os.makedirs(out_dir, exist_ok=True)
    outs = []
    for sid in stories:
        p = os.path.join(out_dir, f"{D}_{sid}_vertical.mp4")
        open(p, "wb").write(b"v" * (60_000_000 if sid == BIG else 100))
        outs.append(p)
    return outs
BIG = None
def fake_text(t): texts.append(t)
def fake_video(p, cap, duration=None): videos.append((os.path.basename(p), cap, duration))
def fake_photos(paths, cap): photos.append(([os.path.basename(p) for p in paths], cap))
def go(**kw):
    built.clear(); texts.clear(); videos.clear(); photos.clear()
    return PP.run(VJ, shots_dir=SHOTS, build=kw.pop("build", fake_build), send_text=kw.pop("send_text", fake_text),
                  send_video=kw.pop("send_video", fake_video), send_photos=kw.pop("send_photos", fake_photos),
                  probe=lambda p: 41.6, log=lambda m: None, **kw)

print("1. 没配 Telegram → skipped，不出竖屏")
reset()
check("skipped、没调出竖屏", go() == "skipped" and not built and "phone_ok=skipped" in gh_out())

print("2. 正常发：说明 → 每件事视频 + 文案")
os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"] = "123:abc", "42"
reset()
r = go()
check("发完 → 1", r == "1" and "phone_ok=1" in gh_out(), r)
check("出的是小红书人设竖屏（brand=xhs）、每件事一条、放在素材包的 vertical/", built == [(["s1", "s2"], "xhs", os.path.join(SHOTS, "vertical"))], built)
check("第一条是说明：几条、AI 声明、B站投过就提一句", "竖屏 2 条" in texts[0] and "AI 生成声明" in texts[0] and "B站已自动投" in texts[0], texts[0])
check("视频按顺序发、带时长、标题转义", [v[0] for v in videos] == [f"{D}_s1_vertical.mp4", f"{D}_s2_vertical.mp4"]
      and videos[0][2] == 41.6 and "&lt;b&gt;" in videos[0][1] and "<b>s1</b>" in videos[0][1], videos)
s1msg = texts[1]
check("每件事一条文案，抖音 / 小红书 / 视频号三段", all(f"<b>{n}</b>" in s1msg for n in ("抖音", "小红书", "视频号")), s1msg[:200])
check("标题放 <code>（点一下复制）、正文 + 话题放 <pre>", "标题：<code>" in s1msg and "短标题：<code>第一件事小标题</code>" in s1msg
      and "<pre>" in s1msg and "#AI" in s1msg, s1msg)
check("文案里的 < > & 都转义了（Telegram HTML 不会解析失败）", "<b>事</b>" not in s1msg.replace("<b>抖音</b>", "") and "&amp;" in s1msg, s1msg)
check("消息顺序：说明、s1 视频后跟 s1 文案、再 s2、最后小红书图文", len(texts) == 4 and "第二件事" in texts[2] and texts[3].startswith("<b>小红书图文</b>"),
      [t[:20] for t in texts])
check("素材包里没有图文卡：不发相册，文案里提示去编辑台出图", not photos and "没出成" in texts[3], texts[3][:80])
rec = json.load(open(VJ))["video"]["phone_pack"]
check("记下已发的件和图文", rec["sent"] == ["s1", "s2"] and rec["sent_at"] and rec["xhs_sent_at"] and rec["xhs_cards"] == 0, rec)
check("没设 DESK_URL：不带「发完记一笔」", not any("记一笔" in t for t in texts))

print("3. 重跑：都发过 → 跳过；PHONE_PACK_RESEND=1 全部重发")
check("都发过 → 1、不出竖屏、不发", go() == "1" and not built and not texts and "phone_ok=1" in gh_out())
os.environ["PHONE_PACK_RESEND"] = "1"
check("RESEND=1 → 再发两件 + 图文", go() == "1" and len(videos) == 2 and texts[-1].startswith("<b>小红书图文</b>"))
del os.environ["PHONE_PACK_RESEND"]

print("4. 发到一半挂了：已发的记下，重跑只补剩下的、不重复说明")
reset()
calls = {"n": 0}
def flaky_video(p, cap, duration=None):
    calls["n"] += 1
    if calls["n"] == 2:
        raise RuntimeError("HTTP 429：Too Many Requests")
    videos.append(os.path.basename(p))
check("第二条视频报错 → 0", go(send_video=flaky_video) == "0" and "phone_ok=0" in gh_out())
check("s1 已记下", json.load(open(VJ))["video"]["phone_pack"]["sent"] == ["s1"])
r = go()
check("重跑只出 / 发 s2，不再发说明", r == "1" and built[0][0] == ["s2"] and len(videos) == 1 and not any("手机发布包" in t for t in texts),
      (built, texts[:1]))
check("图文在竖屏之后：第一次挂在半路没发，重跑补上", texts[-1].startswith("<b>小红书图文</b>"))

print("5. 超 50 MB 只发文案；出竖屏失败 → 0")
reset(); BIG = "s2"
r = go()
check("s2 超 50 MB：不发视频、发提示 + 文案", r == "1" and len(videos) == 1 and any("50 MB" in t for t in texts), [t[:30] for t in texts])
BIG = None
def bad_build(*a, **k): raise RuntimeError("ffmpeg 没有 libass")
reset()
check("出竖屏失败 → 0、什么都没发", go(build=bad_build) == "0" and not texts and not videos and "phone_ok=0" in gh_out())

print("6. 文案超长按平台拆（不在 <pre> 中间切）")
posts = {k: [{"story": "s1", "title": "t", "description": "长" * 1800, "tags": ["AI"], "warns": []}] for k in ("douyin", "xiaohongshu")}
posts["channels"] = [{"story": "s1", "title": "t", "short_title": "", "description": "长" * 1800, "tags": ["AI"], "warns": ["提示"]}]
msgs = PP.story_messages("s1", posts)
check("三段合起来超 4000 → 一个平台一条", len(msgs) == 3 and all(len(m) <= PP.TG_TEXT_MAX and m.count("<pre>") == m.count("</pre>") == 1 for m in msgs))
check("视频号没凑出短标题 → 提示自己写；warn 也带上", "请自己写" in msgs[2] and "⚠ 提示" in msgs[2])
check("没有这件事的文案 → 不发", PP.story_messages("s9", posts) == [])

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

print("9. 小红书图文卡 + 「发完记一笔」链接")
import build_xhs as XH
pack = XH.build_pack(DIGEST)
XD = os.path.join(SHOTS, PP.XHS_DIR); os.makedirs(XD, exist_ok=True)
for c in pack["cards"]:
    open(os.path.join(XD, c["name"]), "wb").write(b"\x89PNG")
os.environ["DESK_URL"] = "https://cut.tail.ts.net:8443/"
reset(phone_pack={"sent": ["s1", "s2"], "sent_at": "x"})
r = go()
check("竖屏都发过、图文没发过 → 只发图文（不出竖屏、不发说明）", r == "1" and not built and not videos and len(texts) == 1, [t[:20] for t in texts])
check("相册：按卡片清单的顺序、一组发完、说明写张数", photos and photos[0][0] == [c["name"] for c in pack["cards"]] and f"{len(pack['cards'])} 张" in photos[0][1], photos)
x = texts[0]
check("图文文案：标题 <code>、正文 + 话题 <pre>", f"标题：<code>{PP._e(pack['title'])}</code>" in x and "<pre>" in x and "#" in x, x[:200])
check("图文文案带链接：编辑台各平台、日期 + 小红书", f'href="https://cut.tail.ts.net:8443/metrics#platform:{D}:xiaohongshu"' in x, x[-200:])
check("记下图文发过、几张", json.load(open(VJ))["video"]["phone_pack"]["xhs_cards"] == len(pack["cards"]))
check("再跑：图文也发过 → 什么都不发", go() == "1" and not texts and not photos)
os.remove(os.path.join(XD, pack["cards"][-1]["name"]))
reset(phone_pack={"sent": ["s1", "s2"]})
go()
check("缺一张卡 → 不发残缺的一组，只发文案 + 提示", not photos and "没出成" in texts[0])
reset()
go()
m = texts[1]
for key, name in PP.PLATFORMS:
    check(f"每件事的文案：{name}一段下面有自己平台的链接", f"#platform:{D}:{key}" in m, m[-300:])
check("链接是 <a href>，& 等转义（Telegram HTML 合法）", m.count('<a href="') == 3 and m.count("</a>") == 3)
os.environ["DESK_URL"] = "javascript:alert(1)"
check("DESK_URL 不是 http(s) → 不带链接", PP.desk_link(D, "douyin") == "")
os.environ.pop("DESK_URL")
seen.clear()
p1, p2 = os.path.join(TMP, "a.png"), os.path.join(TMP, "b.png")
open(p1, "wb").write(b"PNG1"); open(p2, "wb").write(b"PNG2")
PP.tg_photos([p1, p2], "<b>图文</b>", opener=opener_ok)
req = seen[-1]; body = req.data
media = json.loads(body.split(b'name="media"\r\n\r\n')[1].split(b"\r\n--")[0])
check("sendMediaGroup：两张图都在、attach:// 对上、说明只挂第一张", req.full_url.endswith("/sendMediaGroup")
      and [m["media"] for m in media] == ["attach://p0", "attach://p1"] and media[0]["caption"] == "<b>图文</b>" and "caption" not in media[1]
      and b'name="p0"; filename="a.png"' in body and b"PNG2" in body and b"Content-Type: image/png" in body, media)
long = PP.xhs_messages({"title": "t", "body": "长<&" * 3000, "tags": ["AI"], "warns": []}, D)
check("图文正文超长：截正文不截 HTML（<pre> 成对、在上限内、写明截断）", len(long) == 1 and len(long[0]) <= PP.TG_TEXT_MAX
      and long[0].count("<pre>") == long[0].count("</pre>") == 1 and "截断" in long[0] and "长&lt;&amp;" in long[0], len(long[0]))
one = dict(DIGEST); XH_cards = XH.build_pack
XH.build_pack = lambda d: dict(XH_cards(d), cards=[{"name": "01_cover.png", "kind": "cover"}])
open(os.path.join(XD, "01_cover.png"), "wb").write(b"\x89PNG")
check("只有 1 张卡（sendMediaGroup 要 2～10 张）→ 不发相册，只发文案", PP.xhs_pack(SL, SHOTS, DIGEST)[1] == [])
XH.build_pack = XH_cards
wf = open(os.path.join(_ROOT, ".github", "workflows", "news-video.yml"), encoding="utf-8").read()
i_x, i_art = wf.find("python scripts/build_xhs.py"), wf.find("name: news-pack-")
check("工作流：视频 job 在上传素材包之前出图文卡到 xhs/，素材包带上", 0 < i_x < i_art and "output/video/*/xhs/*.png" in wf, (i_x, i_art))
check("工作流：手机发布包带 DESK_URL", "DESK_URL: ${{ secrets.DESK_URL }}" in wf)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
