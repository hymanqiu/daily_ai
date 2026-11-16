# -*- coding: utf-8 -*-
"""Telegram 通知（scripts/notify_author.py）与每日汇总（scripts/daily_report.py）。

不变量：
  1. 发给作者的提醒先走 Telegram，失败或没配才发邮件；两边都不行不抛异常；
  2. 邮件 HTML 转成 Telegram 文本：标题加粗、链接保留、其余标签去掉、文字转义；超长分段；
  3. 每日汇总：新闻视频跑完发完整版；出刊 / 发布失败、停在草稿马上发；正常的中间步骤不发；
  4. 每一项 ✅ / ❌，出问题的附运行链接；播客、Shorts、用量都在。
全部离线：Telegram 接口和邮件都是假的。
"""

# ── 路径自举 ──
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests", "telegram")
import io, re, json, shutil, types

fake_resend = types.ModuleType("resend")
fake_resend.sent = []
fake_resend.Emails = types.SimpleNamespace(send=lambda p: fake_resend.sent.append(p) or {"id": "x"})
sys.modules["resend"] = fake_resend

import notify_author as NA
import daily_report as DR

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

KEYS = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "RESEND_API_KEY", "FROM_EMAIL")
SAVED = {k: os.environ.get(k) for k in KEYS}
def env(**kw):
    for k in KEYS: os.environ.pop(k, None)
    os.environ.update(kw)

# ── 1. 文本转换与分段 ─────────────────────────────────────────
print("1. 邮件 HTML → Telegram")
t = NA.html_to_telegram("[失败] 日播 <x>", '<style>.a{}</style><h1>没出成片</h1><p>原因 &amp; 说明 <b>粗</b></p><ul><li>一</li><li>二</li></ul>'
                         '<a href="https://github.com/o/r/actions/runs/1?a=1&amp;b=2">查看日志 &rarr;</a>')
check("标题加粗、标题里的尖括号转义", t.startswith("<b>[失败] 日播 &lt;x&gt;</b>"), t)
check("段落、列表变换行，其余标签去掉，& 转义", "没出成片\n原因 &amp; 说明 粗\n• 一\n• 二" in t and "<style" not in t and "<p>" not in t, t)
check("链接保留成 <a>，地址里的 & 正确", '<a href="https://github.com/o/r/actions/runs/1?a=1&amp;b=2">查看日志 →</a>' in t, t)
parts = NA.split_message("x" * 9000 + "\n短行\n" + "y" * 10, 4000)
check("超长分段：每段不超过上限、内容不丢", all(len(p) <= 4000 for p in parts) and "".join(parts).replace("\n", "") == "x" * 9000 + "短行" + "y" * 10, [len(p) for p in parts])

# ── 2. 先 Telegram、不行再邮件 ─────────────────────────────────
print("2. 发送路线")
posts = []
def fake_post(method, payload, timeout=20):
    posts.append(payload); return {"ok": True}
NA._post = fake_post
env(TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="42", RESEND_API_KEY="k", FROM_EMAIL="f@x")
fake_resend.sent.clear()
via = NA.send("主题", "<p>正文</p>", to=["me@x"], label="t")
check("配了 Telegram：走 Telegram，不发邮件", via == "telegram" and posts and posts[-1]["chat_id"] == "42" and posts[-1]["parse_mode"] == "HTML" and not fake_resend.sent)
def broken(method, payload, timeout=20): return {"ok": False, "description": "chat not found"}
NA._post = broken
via = NA.send("主题", "<p>正文</p>", to=["me@x"], label="t")
check("Telegram 出错 → 改发邮件", via == "email" and fake_resend.sent and fake_resend.sent[-1]["to"] == ["me@x"])
env(RESEND_API_KEY="k", FROM_EMAIL="f@x")
fake_resend.sent.clear(); posts.clear(); NA._post = fake_post
check("没配 Telegram → 直接发邮件", NA.send("s", "<p>b</p>", to=["me@x"]) == "email" and not posts and fake_resend.sent)
import urllib.error as _ue
env(TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="42")
sent400 = []
def html_400(method, payload, timeout=20):
    sent400.append(payload)
    if payload.get("parse_mode") == "HTML":
        raise _ue.HTTPError("u", 400, "Bad Request", {}, io.BytesIO(b'{"ok":false,"description":"Bad Request: can\'t parse entities"}'))
    return {"ok": True}
NA._post = html_400
ok400 = NA.telegram("<b>汇总</b>\n只有 6 分（< 7）&amp; 其他")
check("Telegram 拒收 HTML（400，11-09 那次）→ 去掉标签改发纯文本，整条不丢", ok400 and len(sent400) == 2
      and "parse_mode" not in sent400[1] and sent400[1]["text"] == "汇总\n只有 6 分（< 7）& 其他", sent400)
def other_500(method, payload, timeout=20):
    raise _ue.HTTPError("u", 500, "Server Error", {}, io.BytesIO(b"{}"))
NA._post = other_500
check("别的 HTTP 错误（500）→ 照旧算失败（改走邮件），不乱重发", NA.telegram("x") is False)
NA._post = fake_post
env()
check("两边都没配 → 返回 None，不抛异常", NA.send("s", "<p>b</p>", to=[]) is None)
src = lambda p: io.open(p, encoding="utf-8").read()  # noqa: E731
check("不在日志里打出 token（报错只打原因）", "TELEGRAM_BOT_TOKEN" not in re.sub(r'os\.environ(\.get)?\[?\(?"TELEGRAM_BOT_TOKEN"', "", src("scripts/notify_author.py")).split("def _post")[1].split("def split_message")[0])
for wf in ("daily-ai", "review", "news-video", "weekly", "metrics"):
    w = src(f".github/workflows/{wf}.yml")
    # 按步骤看：带邮件密钥（会发提醒）的步骤都要带 Telegram；只用 Telegram 的步骤（手机发布包）不要求邮件
    steps = re.split(r"\n      - (?:name|uses):", w)
    mail = [st for st in steps if "RESEND_API_KEY: ${{ secrets.RESEND_API_KEY }}" in st]
    check(f"{wf}.yml：发提醒的步骤都带 TELEGRAM_BOT_TOKEN / CHAT_ID", mail and all(
        "TELEGRAM_BOT_TOKEN: ${{ secrets.TELEGRAM_BOT_TOKEN }}" in st and "TELEGRAM_CHAT_ID: ${{ secrets.TELEGRAM_CHAT_ID }}" in st
        for st in mail), [st[:60] for st in mail if "TELEGRAM_BOT_TOKEN" not in st])

# ── 3. 每日汇总 ───────────────────────────────────────────────
print("3. 每日汇总")
shutil.rmtree(_TMP, ignore_errors=True); os.makedirs(os.path.join(_TMP, "usage", "2026-10-26"))
D = "2026-10-26"
def put(name, obj): json.dump(obj, open(os.path.join(_TMP, name), "w"), ensure_ascii=False)
digest = {"date": D, "status": "published", "themes": [{"items": [{}] * 6}],
          "pipeline": {"version": "v2", "check_numbers": [{}, {}], "weak_links": [], "fact_check": {"mode": "shadow", "flagged": 0}}}
put(f"digest_{D}.json", digest)
put(f"video_{D}.json", {"stories": [1, 2, 3, 4, 5], "qc": {"errors": [], "warnings": ["w"]},
                        "video": {"file": "x.mp4", "duration_sec": 158.1, "youtube": {"url": "https://youtu.be/abc"}, "shorts": {"s1": {}, "s2": {}, "s3": {}, "s4": {}}}})
put("podcast_episodes.json", {"episodes": [{"date": D, "duration_sec": 156.6}]})
with open(os.path.join(_TMP, "usage", D, "r.jsonl"), "w") as f:
    for r in ({"kind": "llm", "input": 60000, "output": 12000}, {"kind": "tts", "chars": 1974},
              {"kind": "email", "provider": "buttondown", "label": "buttondown_send", "ok": True}):
        f.write(json.dumps(r) + "\n")
ev = {"path": ".github/workflows/news-video.yml", "conclusion": "success", "url": "https://gh/run/9"}
text, bad = DR.report(D, data_dir=_TMP, event=ev)
plain = re.sub(r"<[^>]+>", "", text)
check("标题：日期", plain.startswith("📰 一手 AI 日报 · 10月26日"))
for line in ("✅ 出刊：6 条（v2） · 事实核对 0 处问题（shadow）", "✅ 发布：网站已更新 · 订阅邮件已群发", "✅ 日播：2:38 · 质检通过（1 处警告）",
             "✅ 播客：已进订阅源（2:37）", "✅ YouTube：youtu.be/abc", "✅ Shorts：4/4", "⚠️ 请核对数字：2 条", "💰 今天 tokens 7.2 万 · 配音 1,974 字"):
    check(f"一切正常：{line}", line in plain, plain)
check("一切正常：没有 ❌", not bad and "❌" not in plain)
put(f"video_{D}.json", {"stories": [1, 2, 3, 4, 5], "qc": {"errors": [], "warnings": [], "fixed": ["第 3 镜删了「…」", "第 5 镜删了「…」"]},
                        "video": {"file": "x.mp4", "duration_sec": 158.1}})
plain = re.sub(r"<[^>]+>", "", DR.report(D, data_dir=_TMP, event=ev)[0])
check("配音前自动删过句子：日播那行写上删了几句", "✅ 日播：2:38 · 质检通过 · 配音前自动删了 2 句" in plain, plain)

put(f"video_{D}.json", {"stories": [1, 2, 3, 4, 5], "qc": {}, "video": {"file": "x.mp4", "duration_sec": 158}})
put("podcast_episodes.json", {"episodes": []})
text, bad = DR.report(D, data_dir=_TMP, event=dict(ev, conclusion="failure"))
plain = re.sub(r"<[^>]+>", "", text)
check("YouTube 没传上：❌ 附运行链接；播客没进订阅源也 ❌；Shorts 跳过", bad and "❌ YouTube：没传上 查看运行" in plain and "❌ 播客：没进订阅源" in plain
      and "Shorts：横屏没传上，跳过" in plain and 'href="https://gh/run/9"' in text, plain)

put(f"video_{D}.json", {"stories": [1, 2, 3], "audio": {"file": "n.mp3"}})
text, bad = DR.report(D, data_dir=_TMP, event=ev)
check("视频工作流成功但没成片 = 素材包模式：不报 ❌", not bad and "素材包模式" in text and "YouTube" not in text, text)
put(f"digest_{D}.json", dict(digest, status="draft", pipeline=dict(digest["pipeline"], fact_check={"mode": "on", "flagged": 3, "block": True})))
text, bad = DR.report(D, data_dir=_TMP, event={"path": ".github/workflows/daily-ai.yml", "conclusion": "success", "url": "https://gh/run/1"})
plain = re.sub(r"<[^>]+>", "", text)
check("停在草稿：❌ 写明原因，后面的步骤不列", bad and "❌ 发布：停在草稿（事实核对拿掉太多）" in plain and "日播" not in plain, plain)
put(f"digest_{D}.json", dict(digest, status="draft", pipeline=dict(digest["pipeline"], fact_check={"mode": "on", "errors": 1, "block": True})))
text, bad = DR.report(D, data_dir=_TMP, event={"path": ".github/workflows/daily-ai.yml", "conclusion": "success", "url": "https://gh/run/1"})
check("停在草稿：核对出错和「拿掉太多」分开写", bad and "停在草稿（事实核对出错，没核对成）" in re.sub(r"<[^>]+>", "", text), text)
put(f"digest_{D}.json", dict(digest, status="draft", pipeline=dict(digest["pipeline"], fact_check={"mode": "on", "errors": 0, "digest": {"action": "error"}, "block": True})))
text, bad = DR.report(D, data_dir=_TMP, event={"path": ".github/workflows/daily-ai.yml", "conclusion": "success", "url": "https://gh/run/1"})
check("停在草稿：汇编部分核对出错也写「核对出错」", "停在草稿（事实核对出错，没核对成）" in re.sub(r"<[^>]+>", "", text), text)
os.remove(os.path.join(_TMP, f"digest_{D}.json"))
text, bad = DR.report(D, data_dir=_TMP, event={"path": ".github/workflows/daily-ai.yml", "conclusion": "failure", "url": "https://gh/run/1"})
check("出刊失败：❌ 出刊没生成 + 运行链接", bad and "❌ 出刊：没生成" in text and "gh/run/1" in text, text)

print("3b. 每日汇总：B站横屏 / B站竖屏 / 手机发布包")
put(f"digest_{D}.json", digest)
put("podcast_episodes.json", {"episodes": [{"date": D, "duration_sec": 156.6}]})
STO = [{"id": f"s{i}", "title": f"OpenAI 发布第{i}件"} for i in range(1, 5)]
full = {"file": "x.mp4", "duration_sec": 158, "youtube": {"url": "https://youtu.be/abc"}, "shorts": {f"s{i}": {} for i in range(1, 5)},
        "bilibili": {"submitted_at": "x", "publish_at": "", "bvid": "BV1abc"},
        "bilibili_shorts": {"s1": {"publish_at": "2026-10-27T00:00:00+00:00"}, "s2": {"publish_at": "2026-10-27T04:30:00+00:00"}},
        "phone_pack": {"sent": ["s1", "s2", "s3", "s4"]}}
put(f"video_{D}.json", {"stories": STO, "qc": {}, "video": full})
env(BILIBILI_ENABLED="true")
text, bad = DR.report(D, data_dir=_TMP, event=ev)
plain = re.sub(r"<[^>]+>", "", text)
for line in ("✅ B站横屏：BV1abc · 审核过就公开", "✅ B站竖屏：2/2 · 08:00 / 12:30 公开（北京）", "✅ 手机发布包：4/4 已发到 Telegram"):
    check(f"都成了：{line}", line in plain, plain)
check("都成了：没有 ❌", not bad, plain)
part = dict(full, bilibili={}, bilibili_shorts={"s1": {"publish_at": "2026-10-27T00:00:00+00:00"}}, phone_pack={"sent": ["s1"]})
put(f"video_{D}.json", {"stories": STO, "qc": {}, "video": part})
text, bad = DR.report(D, data_dir=_TMP, event=dict(ev, conclusion="failure"))
plain = re.sub(r"<[^>]+>", "", text)
check("视频跑完还缺：B站横屏没投上 ❌、竖屏 1/2 ❌、手机发布包 1/4 ❌，都附运行链接", bad and "❌ B站横屏：没投上 查看运行" in plain
      and "❌ B站竖屏：1/2 · 08:00 公开（北京） 查看运行" in plain and "❌ 手机发布包：1/4 已发到 Telegram 查看运行" in plain, plain)
text, bad = DR.report(D, data_dir=_TMP, event={"path": ".github/workflows/review.yml", "conclusion": "success", "url": "u"})
check("视频还没跑完（别的阶段发的汇总）：缺的不算 ❌", "B站横屏：没投上" not in text and "❌ B站竖屏" not in text, text)
env(BILIBILI_ENABLED="false")
put(f"video_{D}.json", {"stories": STO, "qc": {}, "video": full})
text, bad = DR.report(D, data_dir=_TMP, event=ev)
check("没配 B站 cookie：不列 B站两行，手机发布包照列", "B站" not in text and "手机发布包：4/4" in text, text)
put(f"video_{D}.json", {"stories": STO, "qc": {}, "video": dict(full, phone_pack={"mode": "short", "story": "s1", "sent": ["xhs", "neuronx"]})})
text, bad = DR.report(D, data_dir=_TMP, event=ev)
check("新格式（每天一条两组）：精修版 2/2", "✅ 手机发布包（精修版）：2/2 已发到 Telegram" in re.sub(r"<[^>]+>", "", text), text)
put(f"video_{D}.json", {"stories": STO, "qc": {}, "video": dict(full, phone_pack={"mode": "trial", "story": "s1", "sent": ["xhs", "neuronx"]})})
text, bad = DR.report(D, data_dir=_TMP, event=ev)
check("精修版没出成、发的试水版 → ❌ 并说明", bad and "❌ 手机发布包（试水版）：2/2" in text and "精修版没出成" in text, text)
put(f"video_{D}.json", {"stories": STO, "qc": {}, "video": dict(full, phone_pack={})})
text, bad = DR.report(D, data_dir=_TMP, event=ev)
check("视频跑完还没有记录 → ❌ 0/3（两条视频 + 一条文案）", bad and "手机发布包：0/3" in text, text)
put(f"video_{D}.json", {"stories": STO, "qc": {}, "video": dict(full, phone_pack={"mode": "short", "story": "s1", "sent": ["xhs", "neuronx", "copy"], "want": 3})})
text, bad = DR.report(D, data_dir=_TMP, event=ev)
check("11-01 起的记录：精修版 3/3", "✅ 手机发布包（精修版）：3/3" in re.sub(r"<[^>]+>", "", text), text)
put(f"video_{D}.json", {"stories": STO, "qc": {}, "video": dict({k: v for k, v in full.items() if k != "youtube"},
                                                                  youtube_held={"reason": "本周已传 3 条横屏（上限 3）"})})
env(BILIBILI_ENABLED="false")
text, bad = DR.report(D, data_dir=_TMP, event=ev)
_pl = re.sub(r"<[^>]+>", "", text)
check("横屏按周限额没传：⏸ 写原因、不算 ❌，Shorts / 手机发布包照列", "⏸ YouTube 横屏：这期不传（本周已传 3 条横屏（上限 3））" in _pl
      and "YouTube：没传上" not in _pl and "Shorts：4/4" in _pl and "手机发布包" in _pl and not bad, _pl)
put(f"video_{D}.json", {"stories": STO, "qc": {}, "video": dict({k: v for k, v in full.items() if k != "youtube"},
                                                                  youtube_held={"reason": "今天最强的一件只有 6 分（< 7），本周已传 0 条"})})
text, _ = DR.report(D, data_dir=_TMP, event=ev)
check("不传的原因里有 < & 这种字符：转义（11-09 汇总因此被 Telegram 整条拒收）", "（&lt; 7）" in text and "（< 7）" not in text, text)
env(BILIBILI_ENABLED="true", BILIBILI_SHORTS_MAX="0")
text, bad = DR.report(D, data_dir=_TMP, event=ev)
check("BILIBILI_SHORTS_MAX=0：不列 B站竖屏", "B站竖屏" not in text and "B站横屏" in text, text)
env()
for _k in ("BILIBILI_ENABLED", "BILIBILI_SHORTS_MAX"):     # env() 只清它自己那几个变量
    os.environ.pop(_k, None)

print("4. 什么时候发")
pub, draft = {"status": "published"}, {"status": "draft"}
check("新闻视频跑完：不论成败都发", DR.should_send("news-video.yml", "success", pub) and DR.should_send("news-video.yml", "failure", pub))
check("出刊成功且已自动发布：不发（等视频）", not DR.should_send("daily-ai.yml", "success", pub))
check("出刊「成功」但没有今天这期：17 点后发（真没生成）；17 点前不发（兜底定时器被闸门跳过的空跑）",
      DR.should_send("daily-ai.yml", "success", None, hour=19) and DR.should_send("daily-ai.yml", "success", None)
      and not DR.should_send("daily-ai.yml", "success", None, hour=0) and not DR.should_send("daily-ai.yml", "success", None, hour=16))
check("出刊失败：几点都发", DR.should_send("daily-ai.yml", "failure", None, hour=1))
check("出刊成功但停在草稿（没有流水线信息、不会自动发布）：发", DR.should_send("daily-ai.yml", "success", draft))
v2_draft = {"status": "draft", "pipeline": {"version": "v2", "fact_check": {"block": False}}}
check("出刊成功、草稿、自动发布会接着跑（v2、核对没拦）：不发，等发布 / 视频那次", not DR.should_send("daily-ai.yml", "success", v2_draft, auto_publish="1"))
check("AUTO_PUBLISH=0：草稿要人工审核 → 发", DR.should_send("daily-ai.yml", "success", v2_draft, auto_publish="0"))
check("v2 回落 v1 → 停在草稿，发", DR.should_send("daily-ai.yml", "success", {"status": "draft", "pipeline": {"version": "v1"}}, auto_publish="1"))
check("事实核对拿掉太多 → 停在草稿，发", DR.should_send("daily-ai.yml", "success",
      {"status": "draft", "pipeline": {"version": "v2", "fact_check": {"block": True}}}, auto_publish="1"))
check("出刊失败：发", DR.should_send("daily-ai.yml", "failure", None))
check("发布成功：不发（等视频）；发布失败：发", not DR.should_send("review.yml", "success", pub) and DR.should_send("review.yml", "failure", pub))
# 豆包 2.0 额度
import tempfile as _tf
_q = _tf.mkdtemp()
os.makedirs(os.path.join(_q, "cfg")); os.makedirs(os.path.join(_q, "usage", "2026-10-27")); os.makedirs(os.path.join(_q, "usage", "2026-10-28")); os.makedirs(os.path.join(_q, "usage", "2026-10-29"))
def _cfg(**kw):
    json.dump({"tts2_quota": dict({"free_chars": 20000, "used_before": 2370, "counted_after": "2026-10-27", "warn_below": 3000}, **kw)},
              open(os.path.join(_q, "cfg", "metrics.json"), "w"))
def _use(day, n, provider="doubao2"):
    with open(os.path.join(_q, "usage", day, "x.jsonl"), "a") as f:
        f.write(json.dumps({"kind": "tts", "provider": provider, "chars": n}) + "\n")
_cfg(); _use("2026-10-27", 5000); _use("2026-10-28", 1000); _use("2026-10-28", 800, "doubao_podcast"); _use("2026-10-29", 1200)
ql = DR.tts2_quota_line("2026-10-29", data_dir=_q, config_dir=os.path.join(_q, "cfg"))
check("额度：起点之后的 doubao2 字数累加（起点那天、别的引擎不算），按最近每期用量估还能出几期",
      ql == "🎙 豆包 2.0 额度：剩 15,430 字（约 14 期）", ql)
check("只算到汇总那天", "剩 16,630 字" in DR.tts2_quota_line("2026-10-28", data_dir=_q, config_dir=os.path.join(_q, "cfg")))
_cfg(used_before=15000)
check("低于 warn_below → ⚠️", DR.tts2_quota_line("2026-10-29", data_dir=_q, config_dir=os.path.join(_q, "cfg")).startswith("⚠️ 豆包 2.0 额度：剩 2,800"))
_cfg(used_before=19000)
check("用完 → 写明超出多少、按量计费", "已用完（超出 1,200 字" in DR.tts2_quota_line("2026-10-29", data_dir=_q, config_dir=os.path.join(_q, "cfg")))
_cfg(used_before=21200, topup_yuan=30, price_per_10k=3, warn_below_yuan=5)
ql = DR.tts2_quota_line("2026-10-29", data_dir=_q, config_dir=os.path.join(_q, "cfg"))
check("充了钱：免费额度用完后估算余额和还能出几期（超出 3,400 字 × 3 元/万字 ≈ 1.02 元；每期约 1,100 字 ≈ 0.33 元）",
      ql == "🎙 豆包 2.0：按量计费（3 元/万字），充值 30 元约剩 29.0 元（约 87 期）", ql)
_cfg(used_before=21200, topup_yuan=2, price_per_10k=3, warn_below_yuan=5)
check("余额低于 warn_below_yuan → ⚠️ 提醒充值", DR.tts2_quota_line("2026-10-29", data_dir=_q, config_dir=os.path.join(_q, "cfg")).startswith("⚠️") and "去火山引擎充值" in DR.tts2_quota_line("2026-10-29", data_dir=_q, config_dir=os.path.join(_q, "cfg")))
_cfg(used_before=200000, topup_yuan=30, price_per_10k=3)
check("估算已花完充值 → ⚠️ 去看余额", "按估算已用完" in DR.tts2_quota_line("2026-10-29", data_dir=_q, config_dir=os.path.join(_q, "cfg")))
check("没配 tts2_quota → 不显示", DR.tts2_quota_line("2026-10-29", data_dir=_q, config_dir=os.path.join(_q, "nope")) is None)
check("仓库配置里有额度起点", json.load(open("config/metrics.json", encoding="utf-8"))["tts2_quota"]["free_chars"] == 20000)

wf = src(".github/workflows/daily-report.yml")
check("daily-report.yml：三个工作流结束时触发、读最新 main、带 Telegram 密钥、可手动补发",
      all(n in wf for n in ("AI内参日报 · 每日自动出刊", "AI内参日报 · 审核与发布（填表，手机可用）", "一手 AI 日报 · 新闻视频（发布后出片）"))
      and "types: [completed]" in wf and "ref: main" in wf and "TELEGRAM_CHAT_ID" in wf and "workflow_dispatch" in wf)
for n in ("AI内参日报 · 每日自动出刊", "AI内参日报 · 审核与发布（填表，手机可用）", "一手 AI 日报 · 新闻视频（发布后出片）"):
    check(f"触发名和工作流的 name 一字不差：{n}", any(f"name: {n}\n" in src(f".github/workflows/{w}.yml") for w in ("daily-ai", "review", "news-video")))

for k, v in SAVED.items():
    if v is None: os.environ.pop(k, None)
    else: os.environ[k] = v
# ── 工作日没有 AINews → 提醒素材偏薄 ──
print("素材偏薄提醒")
ss = lambda n: {"sources": [{"group": "简报", "name": "AINews", "entries": n}, {"group": "简报", "name": "Techmeme", "entries": 1}]}
thin = DR.thin_material_line({"source_stats": ss(0), "pipeline": {"headline_only": 4}}, "2026-11-16")
check("周一 AINews 0 条 → 提醒，带只有标题的条数", thin and "没有 AINews" in thin and "4 条" in thin, thin)
check("AINews 有更新 → 不提醒", DR.thin_material_line({"source_stats": ss(1)}, "2026-11-16") is None)
check("周末 AINews 本来不发 → 不提醒", DR.thin_material_line({"source_stats": ss(0)}, "2026-11-15") is None)
check("老期数没有 source_stats → 不提醒", DR.thin_material_line({}, "2026-11-16") is None)
check("AINews 根本不在来源列表里也算没有", "没有 AINews" in (DR.thin_material_line({"source_stats": {"sources": []}}, "2026-11-17") or ""))

shutil.rmtree(_TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
