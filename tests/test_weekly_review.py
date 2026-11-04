# -*- coding: utf-8 -*-
"""各平台周报（weekly_review.py）：上周一～周日、比上周、没填的平台、邮件订阅变化、最好的平台、数据不全提醒、
周一 / 周二才发、同一周不重复、发不出去不记。全部离线：Telegram 是假的。"""

import os, sys, json, tempfile, datetime
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_weekly_review_")
os.environ["DAILY_AI_DATA_DIR"] = TMP
import weekly_review as W
import notify_author

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")
D = datetime.date

print("1. 哪一周、哪天发")
check("周一：上周一～周日", W.last_week(D(2026, 11, 2)) == (D(2026, 10, 26), D(2026, 11, 1), "2026-W44"))
check("周二：还是同一周", W.last_week(D(2026, 11, 3))[2] == "2026-W44")
check("周日：是再上一周（这周还没完）", W.last_week(D(2026, 11, 1))[2] == "2026-W43")
check("周一、没发过 → 发", W.due({}, D(2026, 11, 2)))
check("周二（定时延迟）、没发过 → 补发", W.due({}, D(2026, 11, 3)))
check("这周已经发过 → 不发", not W.due({"weekly_review_sent": "2026-W44"}, D(2026, 11, 3)))
check("周三 → 不发；--force 不管", not W.due({}, D(2026, 11, 4)) and W.due({}, D(2026, 11, 4), force=True))

print("2. 内容")
def row(views=None, posts=1, likes=None, followers=None):
    r = {"posts": posts}
    if views is not None: r["views"] = views
    if likes is not None: r["likes"] = likes
    if followers is not None: r["followers"] = followers
    return r
ent = {}
for i in range(7):                                         # 上周（10/26–11/01）
    d = (D(2026, 10, 26) + datetime.timedelta(days=i)).isoformat()
    ent[d] = {"bilibili": row(views=3000, posts=3, likes=90, followers=5), "xiaohongshu": row(views=700, likes=60, followers=3)}
    if i < 2:
        ent[d]["channels"] = row(views=200)
for i in range(7):                                         # 再上周（10/19–10/25）：B站每条 500
    d = (D(2026, 10, 19) + datetime.timedelta(days=i)).isoformat()
    ent[d] = {"bilibili": row(views=1500, posts=3)}
stats = {"entries": ent}
hist = [{"date": "2026-10-25", "subscribers": 230}, {"date": "2026-10-28", "subscribers": 236}, {"date": "2026-11-01", "subscribers": 242}]
text, week = W.build(stats, hist, D(2026, 11, 2))
print("    " + text.replace("\n", "\n    "))
check("标题：日期范围", text.startswith("📊 <b>各平台周报 · 10/26–11/1</b>"), text[:60])
check("B站：7 天 · 21 条 · 播放 2.1万（每条 1,000，比上周 ↑100%）· 涨粉 +35",
      "<b>B站</b>：7 天 · 21 条 · 播放 2.1万（每条 1,000，比上周 ↑100%） · 互动 3.0% · 涨粉 +35" in text, text)
check("没上周数据的平台不写环比", "<b>小红书</b>：7 天 · 7 条 · 播放 4,900（每条 700） · 互动 8.6% · 涨粉 +21" in text, text)
check("这周没填的平台列出来", "这周没填：抖音、YouTube、X" in text, text)
check("邮件订阅：这周之前最后一行 → 这周最后一行", "📬 邮件订阅：+12（230 → 242）" in text, text)
check("最好的平台只在数据齐的平台里比（视频号只有 2 天不参与）", "🏆 每条播放最高：B站（1,000） · 每条涨粉最高：小红书（+3）" in text, text)
check("数据不全提醒", "⚠️ 数据不全：视频号只填了 2/7 天，先别下结论" in text, text)
check("攒满两周 → 提醒去看对比、做决定", "已经攒了 2 周" in text, text)
check("周标签", week == "2026-W44")
t0, _ = W.build({"entries": {}}, [], D(2026, 11, 2))
check("一周都没数据 → 一句提示、不列空表", "都没有数据" in t0 and "🏆" not in t0 and "📬" not in t0, t0)
check("周报末尾提醒发截图（国内三个平台不用手填）", t0.rstrip().endswith(W.SCREENSHOT_TIP) and "截" in W.SCREENSHOT_TIP, t0[-80:])
check("数字写法：1.2万 / 3,100 / —", W._n(12345) == "1.2万" and W._n(3100) == "3,100" and W._n(None) == "—")

print("3. 发送与标记")
P = W.STATS_PATH
json.dump(stats, open(P, "w"), ensure_ascii=False)
HP = os.path.join(TMP, "history.json"); json.dump(hist, open(HP, "w"))
sent = []
notify_author.telegram = lambda text, label="": sent.append(text) or True
W.local_today = lambda now=None: D(2026, 11, 2)
W.main(["--history", HP])
check("周一：发了一条，记下这周", len(sent) == 1 and "B站" in sent[0] and json.load(open(P))["weekly_review_sent"] == "2026-W44")
W.local_today = lambda now=None: D(2026, 11, 3)
W.main(["--history", HP])
check("周二再跑：不重复发", len(sent) == 1)
W.main(["--history", HP, "--force", "--print"])
check("--force --print：只打印、不发", len(sent) == 1)
json.dump(stats, open(P, "w"), ensure_ascii=False)
notify_author.telegram = lambda text, label="": False
W.main(["--history", HP])
check("Telegram 发不出去 → 不记（明天再试）", "weekly_review_sent" not in json.load(open(P)))
open(P, "w").write("{坏")
check("数据文件坏了 → 不发不崩", W.main([]) == 0 and open(P).read() == "{坏")

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
