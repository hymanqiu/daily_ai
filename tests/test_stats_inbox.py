# -*- coding: utf-8 -*-
"""各平台截图收件箱（stats_inbox.py）：只认作者的聊天、识图结果校验、按标题 / 日期对回期次、每条作品 + 每天汇总写回、
手填不覆盖、数不往回改、粉丝快照、offset 往前走、回复内容。全部离线：Telegram 和识图模型都是假的。"""

import os, sys, json, tempfile, datetime
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_inbox_")
os.environ["DAILY_AI_DATA_DIR"] = TMP
os.environ["DAILY_AI_USAGE"] = "0"
os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"] = "123:abc", "42"
import stats_inbox as S

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

def put_video(date, short_story, titles, stories, extra=None, sent=None):
    v = {"short": {"story": short_story, "posts": {"xhs": {"title": titles[0]}, "douyin": {"title": titles[1]}, "channels": {"title": titles[2]}}}}
    if extra:
        v["short_extra"] = {"story": extra[0], "posts": {"douyin": {"title": extra[1]}, "channels": {"title": extra[2]}}}
        if len(extra) > 3:                                      # build_short 一直会写 posts.xhs；真发没发看 phone_pack.sent
            v["short_extra"]["posts"]["xhs"] = {"title": extra[3]}
    if sent:
        v["phone_pack"] = {"sent": sent}
    json.dump({"date": date, "stories": [{"id": k, "title": t} for k, t in stories], "video": v},
              open(os.path.join(TMP, f"video_{date}.json"), "w"), ensure_ascii=False)

put_video("2026-11-02", "s1", ["Figma把产品经理工作拆成31项技能", "Figma用31项Claude Code技能覆盖产品经理", "Figma的31项技能"],
          [("s1", "Figma用31项技能支撑产品经理日常工作"), ("s2", "美国人口普查局：大企业AI采用率约四成")])
put_video("2026-11-03", "s1", ["0.016%权重改动，Qwen得分提升", "Astra改写Qwen权重，数学得分升至48.1%", "Astra直接改写模型权重"],
          [("s1", "Astra直接改写Qwen模型权重"), ("s4", "Oracle拟融资200亿美元扩建AI设施")],
          extra=("s4", "Oracle要融200亿美元建AI设施", "Oracle融资200亿", "Oracle为建AI机房要融资200亿"),
          sent=["xhs", "neuronx", "extra", "copy"])
put_video("2026-10-20", "s1", ["英伟达市值突破五万亿美元", "英伟达市值破五万亿", "英伟达五万亿"],
          [("s1", "英伟达市值突破五万亿美元"), ("s3", "微软自研芯片Maia 3量产")],
          extra=("s3", "微软Maia 3芯片开始量产", "微软芯片量产", "微软自研AI芯片Maia 3量产了"),
          sent=["xhs", "neuronx", "extra_xhs", "extra", "copy"])
TODAY = datetime.date(2026, 11, 4)
NOW = "2026-11-04T10:00:00+00:00"

print("1. 对回期次")
C = S.candidates()
check("抖音：截断的标题也对得上", S.match({"title": "Astra改写Qwen权重，数学得分升…", "published": ""}, "douyin", C, TODAY) == ("2026-11-03", "s1"))
check("抖音：第 2 条（short_extra）对得上", S.match({"title": "Oracle要融200亿美元建AI设施", "published": ""}, "douyin", C, TODAY) == ("2026-11-03", "s4"))
check("小红书第 2 条没真发（sent 里没有 extra_xhs）：Oracle 那条对不上小红书",
      S.match({"title": "Oracle为建AI机房要融资200亿", "published": ""}, "xiaohongshu", C, TODAY) is None)
check("小红书第 2 条真发过（2026-11-11 起）→ 对得上", S.match({"title": "微软自研AI芯片Maia 3量产了", "published": ""}, "xiaohongshu", C, TODAY) == ("2026-10-20", "s3"))
check("记了发布标题的那天，没发的那件（人口普查）不认", S.match({"title": "美国人口普查局：大企业AI采用率约四成", "published": ""}, "douyin", C, TODAY) is None)
check("标题对不上、日期那天只发了一条 → 按日期归", S.match({"title": "完全不像的标题", "published": "11-02"}, "xiaohongshu", C, TODAY) == ("2026-11-02", "s1"))
check("标题对不上、日期那天抖音发了两条 → 不猜", S.match({"title": "完全不像的标题", "published": "11-03"}, "douyin", C, TODAY) is None)
check("日期：昨天 / 3天前 / 跨年", S._date_from("昨天", TODAY) == "2026-11-03" and S._date_from("3天前", TODAY) == "2026-11-01"
      and S._date_from("12-30", datetime.date(2027, 1, 2)) == "2026-12-30")
check("数：1.2万 / 3.4w / 1,024 / - / 负数", (S._num("1.2万"), S._num("3.4w"), S._num("1,024"), S._num("-"), S._num(-3)) == (12000, 34000, 1024, None, None))

print("2. 识图结果校验")
try:
    S.clean_reading({"platform": "unknown", "posts": []}); check("认不出平台 → 报错", False)
except ValueError as e:
    check("认不出平台 → 报错（提示在说明里写平台）", "说明" in str(e))
r = S.clean_reading({"platform": "unknown", "posts": [{"title": "a", "views": "1.5万"}, {"title": "", "views": 3}, {"title": "b"}]}, hint="douyin")
check("图片说明里写的平台优先；没标题 / 没数的行丢掉", r["platform"] == "douyin" and [p["title"] for p in r["posts"]] == ["a"] and r["posts"][0]["views"] == 15000, r)
check("说明认平台：小红书 / 红书 / 视频号", S.platform_hint("这是小红书") == "xiaohongshu" and S.platform_hint("红书数据") == "xiaohongshu" and S.platform_hint("视频号") == "channels")

print("3. 整个流程：Telegram → 识图 → 写回 → 回复")
sent, served = [], {}
def fake_api(method, payload=None, **kw):
    if method == "getUpdates":
        return [u for u in served.get("updates", []) if u["update_id"] >= payload["offset"]]
    if method == "getFile":
        return {"file_path": f"photos/{payload['file_id']}.jpg", "file_size": 10}
    if method == "sendMessage":
        sent.append(payload); return {}
    raise AssertionError(method)
class R:
    def __init__(self, b): self.b = b
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, n=-1): return self.b
fake_open = lambda req, timeout=0: R(b"img-" + req.full_url.rsplit("/", 1)[-1].encode())
READINGS = {
    "img-dy.jpg": {"platform": "douyin", "account_followers": 321, "posts": [
        {"title": "Astra改写Qwen权重，数学得分升至48.1%", "published": "11-03", "views": "1.2万", "likes": 300, "followers": 12},
        {"title": "Oracle要融200亿美元建AI设施", "published": "11-03", "views": 800, "likes": 9},
        {"title": "Figma用31项Claude Code技能覆盖产品经理", "published": "11-02", "views": 450, "likes": 5},
        {"title": "某条更早的作品", "published": "10-01", "views": 99}]},
    "img-x.jpg": "这不是 JSON",
}
def fake_llm(prompt, url):
    import base64
    key = base64.b64decode(url.split(",", 1)[1]).decode()
    v = READINGS[key]
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
msg = lambda uid, chat, fid, cap="": {"update_id": uid, "message": {"chat": {"id": chat}, "caption": cap,
                                                                   "photo": [{"file_id": "small", "width": 90, "height": 160}, {"file_id": fid, "width": 900, "height": 1600}]}}
# 11-02 抖音编辑台手填过 → 不覆盖
json.dump({"entries": {"2026-11-02": {"douyin": {"posts": 1, "views": 111}}}}, open(S.STATS_PATH, "w"))
served["updates"] = [msg(10, 42, "dy", "抖音"), msg(11, 999, "dy"), msg(12, 42, "x", "小红书"),
                     {"update_id": 13, "message": {"chat": {"id": 42}, "text": "你好"}}]
n = S.run(api=fake_api, opener=fake_open, llm=fake_llm, log=lambda m: None, now=NOW, today=TODAY)
check("只处理作者聊天里的图（别人的那张不管、纯文字不管）", n == 2, n)
st = json.load(open(S.STATS_PATH)); posts = json.load(open(S.POSTS_PATH))
row = st["entries"]["2026-11-03"]["douyin"]
check("11-03 抖音：两条加起来、source=screenshot", row["posts"] == 2 and row["views"] == 12800 and row["likes"] == 309
      and row["followers"] == 12 and row["source"] == "screenshot", row)
check("11-02 抖音手填过 → 不覆盖", st["entries"]["2026-11-02"]["douyin"] == {"posts": 1, "views": 111}, st["entries"]["2026-11-02"])
check("每条作品都记下（选题回测用），11-02 那条也在", posts["posts"]["douyin"]["2026-11-03"]["s4"]["views"] == 800
      and posts["posts"]["douyin"]["2026-11-02"]["s1"]["views"] == 450, posts)
check("粉丝总数记快照", st["follower_totals"]["douyin"]["snaps"] == [[NOW, 321]], st.get("follower_totals"))
check("offset 往前走（重跑不重复处理）", json.load(open(S.STATE_PATH))["offset"] == 14)
check("回复一条：平台、对上几条、日期、手填没覆盖、粉丝、没对上的标题、认不出的那张",
      len(sent) == 1 and str(sent[0]["chat_id"]) == "42" and "抖音：认出 4 条，对上 3 条（11/03）" in sent[0]["text"]
      and "1 天编辑台手填过" in sent[0]["text"] and "粉丝 321" in sent[0]["text"] and "某条更早的作品" in sent[0]["text"]
      and "这张没认出来" in sent[0]["text"], sent[0]["text"] if sent else sent)

print("4. 再来一张旧截图：数比上次少的不往回改；没有新消息什么都不写")
READINGS["img-dy2.jpg"] = {"platform": "douyin", "posts": [{"title": "Astra改写Qwen权重，数学得分升至48.1%", "views": 5000}]}
served["updates"] = [msg(14, 42, "dy2")]; sent.clear()
S.run(api=fake_api, opener=fake_open, llm=fake_llm, log=lambda m: None, now="2026-11-04T14:00:00+00:00", today=TODAY)
check("旧截图（播放更少）不覆盖", json.load(open(S.POSTS_PATH))["posts"]["douyin"]["2026-11-03"]["s1"]["views"] == 12000)
before = open(S.STATS_PATH).read(); sent.clear()
check("没有新消息 → 0、不回复", S.run(api=fake_api, opener=fake_open, llm=fake_llm, log=lambda m: None) == 0 and not sent and open(S.STATS_PATH).read() == before)
del os.environ["TELEGRAM_CHAT_ID"]
check("没配 Telegram → 跳过", S.run(api=fake_api, log=lambda m: None) == 0)
os.environ["TELEGRAM_CHAT_ID"] = "42"

print("4b. 推送撞车：--replay 在最新的数据上把这批重写一遍（不碰 Telegram、不调模型）")
SAVE = os.path.join(TMP, "batch.json")
READINGS["img-dy3.jpg"] = {"platform": "douyin", "account_followers": 400, "posts": [{"title": "Oracle要融200亿美元建AI设施", "views": 2000}]}
served["updates"] = [msg(15, 42, "dy3")]; sent.clear()
S.run(api=fake_api, opener=fake_open, llm=fake_llm, log=lambda m: None, now="2026-11-04T18:00:00+00:00", today=TODAY, save=SAVE)
saved = json.load(open(SAVE))
check("另存了这批认出的数和 offset", saved["offset"] == 16 and len(saved["readings"]) == 1, saved)
# 模拟：重置到最新 main（别的工作流刚写了 11-04 的 YouTube 一行，而且这批的数还没进去）
other = json.load(open(S.STATS_PATH)); other["entries"]["2026-11-04"] = {"youtube": {"posts": 5, "views": 157, "source": "auto"}}
other["entries"]["2026-11-03"]["douyin"]["views"] = 12800
json.dump(other, open(S.STATS_PATH, "w")); json.dump({"offset": 15}, open(S.STATE_PATH, "w"))
p_before = json.load(open(S.POSTS_PATH)); p_before["posts"]["douyin"]["2026-11-03"]["s4"]["views"] = 800; json.dump(p_before, open(S.POSTS_PATH, "w"))
def no_api(*a, **k): raise AssertionError("replay 不该碰 Telegram")
S._api = no_api; sent.clear()
check("replay 写了 1 张", S.replay(SAVE, log=lambda m: None) == 1)
st = json.load(open(S.STATS_PATH))
check("别的工作流写的行还在，这批的数重新写进去", st["entries"]["2026-11-04"]["youtube"]["views"] == 157
      and st["entries"]["2026-11-03"]["douyin"]["views"] == 14000, st["entries"]["2026-11-03"])
check("offset 用这批的（不回退）、没有回复", json.load(open(S.STATE_PATH))["offset"] == 16 and not sent)
check("没有另存文件 → 0", S.replay(os.path.join(TMP, "nope.json"), log=lambda m: None) == 0)

print("5. 工作流")
wf = open(os.path.join(_ROOT, ".github", "workflows", "stats-inbox.yml"), encoding="utf-8").read()
check("定时 ≤ 每 6 小时（Telegram 只留 24 小时）、带 Telegram / OpenAI 密钥、提交三个文件",
      "*/4" in wf and "secrets.TELEGRAM_CHAT_ID" in wf and "secrets.OPENAI_API_KEY" in wf and "data/platform_posts.json" in wf)
check("推送撞车：重置到最新 main 后 --replay 存下的这批（--save），不再识图", "--save \"$SAVE\"" in wf and "--replay \"$SAVE\"" in wf
      and "git reset -q --hard origin/main" in wf)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
