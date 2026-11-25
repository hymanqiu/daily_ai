# -*- coding: utf-8 -*-
"""竖屏精修版（build_short.py）：选题（纯融资顺延）、数字核对、短稿校验（钩子卡、数字卡降级、打回规则）、打回后重写、
自动补画面、三个平台文案的品牌（小红书 AI晨读 / 抖音视频号 NeuronX）、截图裁切框、画面分段、时间轴、ASS。
全部离线：模型是假的，不调 ffmpeg / TTS。"""

import os, sys, json, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
TMP = tempfile.mkdtemp(prefix="daily_ai_short_")
os.environ["DAILY_AI_DATA_DIR"] = TMP
os.environ["DAILY_AI_USAGE"] = "0"
import build_short as BS

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

U1, U2 = "https://e.com/a", "https://e.com/b"
DIGEST = {"date": "2026-10-30", "themes": [{"title": "安全", "analysis": "", "items": [
    {"url": U1, "title": "Claude Code扩展遭植入后门", "summary": "Cursor 扩展市场的恶意扩展最多影响5000名用户，卸载后仍可能留下密钥。"}]}]}
SL = {"date": "2026-10-30",
      "stories": [{"id": "s1", "url": U1, "title": "Claude Code扩展遭植入后门", "why": "最多影响5000名用户"},
                  {"id": "s2", "url": U2, "title": "Cohere完成E轮首关"}],
      "shots": [{"id": 1, "kind": "hook", "narration": "冒牌扩展植入后门，版本 2.1.313。"},
                {"id": 3, "kind": "screenshot", "story": "s1", "image": "shot_03.png", "image_kind": "page", "host": "cursor.com",
                 "narration": "10月29日出现恶意版本。", "evidence": {"quote": "between 2:27 and 1:35", "rect": {"x": 400, "y": 1800, "width": 1000, "height": 70},
                                                                   "lines": [{"x": 400, "y": 1800, "width": 1000, "height": 36}]}},
                {"id": 4, "kind": "number", "story": "s1", "number": "5000", "label": "受影响用户上限"}]}
SRC = BS.source_text(SL, DIGEST, "s1")
ASSETS = [{"id": "fx:3", "kind": "fx", "file": "fx_03.mp4", "host": "cursor.com", "desc": ""},
          {"id": "page:3", "kind": "page", "file": "shot_03.png", "host": "cursor.com", "desc": ""},
          {"id": "media:1", "kind": "media", "file": "story_s1_m1.png", "host": "", "desc": ""}]

def good(**over):
    obj = {"hook": {"big": "卸载仍可能有残留", "number": "5000人"},
           "lines": [{"text": "Claude Code 出了冒牌扩展，最多5000名用户可能受影响。", "visual": "number"},
                     {"text": "10月29日，扩展市场出现了恶意版 Claude Code 2.1.313。", "visual": "fx:3"},
                     {"text": "它会收集电脑信息，还会写入可以远程登录的密钥。", "visual": "number", "number": "5000人", "label": "受影响用户上限"},
                     {"text": "装过这个版本的人，单纯卸载可能清不掉这些残留。", "visual": "bogus:9"},
                     {"text": "多数电脑因为权限限制没能启用远程登录，但密钥和脚本仍被写入。", "visual": "page:3"}],
           "titles": {"xhs": "最多5000人受影响，卸载也有残留", "douyin": "恶意扩展最多影响5000名用户", "channels": "恶意扩展卸载仍有残留"},
           "cover": {"big": "卸载仍有残留", "sub": "Cursor 市场的冒牌扩展", "number": "5000"},
           "body": "Cursor 扩展市场出现冒牌 Claude Code。装过的用户要检查密钥。", "tags": ["AI安全", "#Claude", "x"]}
    obj.update(over)
    return obj

print("1. 选题：选题分最高的那件（story_score）")
check("后门新闻分最高 → s1", BS.pick_story(SL) == "s1")
sl2 = json.loads(json.dumps(SL)); sl2["stories"].reverse()
check("排第一的是小公司融资（E轮首关）→ 换成分高的", BS.pick_story(sl2) == "s1")
sl3 = {"stories": [{"id": "s1", "title": "A公司估值100亿"}, {"id": "s2", "title": "OpenAI融资未达300亿美元目标一半"}]}
check("大公司的钱不跳过（以前一律跳过融资）", BS.pick_story(sl3) == "s2")
sl4 = {"stories": [{"id": "s1", "title": "A公司估值100亿"}, {"id": "s2", "title": "B公司完成收购"}]}
check("小公司融资扣分、普通收购不扣 → s2", BS.pick_story(sl4) == "s2")

sl5 = {"stories": [{"id": "s1", "title": "Claude Code扩展遭植入后门"}, {"id": "s2", "title": "Blacksmith获6600万美元融资"},
                   {"id": "s3", "title": "OpenAI融资未达300亿美元目标一半"}]}
check("第 2 条：第二高且够分的那件", BS.extra_story(sl5) == "s1" and BS.pick_story(sl5) == "s3", (BS.pick_story(sl5), BS.extra_story(sl5)))
check("第 2 条：第二件不够分 → None（不硬凑）", BS.extra_story(sl4) is None and BS.extra_story(SL) is None)

print("1a. 跨天去重：近 10 天发过的事排到最后")
import story_score as SS
check("打分：大公司 + 周活 / 亿美元 → 国内精修版（bonus=DOMESTIC_BONUS）加 1 分大数字",
      "+1 大数字" in SS.score({"title": "ChatGPT周活增至12亿"}, SS.DOMESTIC_BONUS)[1]
      and "+1 大数字" in SS.score({"title": "Anthropic年化收入超800亿美元"}, SS.DOMESTIC_BONUS)[1])
check("打分：默认（YouTube / B站）不加大数字分，别的平台排序不变",
      "+1 大数字" not in SS.score({"title": "ChatGPT周活增至12亿"})[1]
      and SS.score({"title": "ChatGPT周活增至12亿"})[0] + 1 == SS.score({"title": "ChatGPT周活增至12亿"}, SS.DOMESTIC_BONUS)[0])
_nv = {"title": "贝森特要求英伟达十天内解释对华销售", "source": "CNBC", "extra_urls": [{"url": "u", "source": "Bloomberg"}]}
_w = SS.score(_nv, SS.DOMESTIC_BONUS)[1]
check("打分（2026-11-16 视频号）：人物 +2、与中国有关 +3、主流媒体 +2、中文数字「十天」算数字；不开 bonus 时只多数字那 1 分",
      all(x in _w for x in ("+2 人物", "+3 与中国有关", "+2 主流媒体", "+1 有数字")) and SS.score(_nv, SS.DOMESTIC_BONUS)[0] == 11
      and SS.score(_nv)[0] == 4, _w)
check("打分：与中国有关只认政策 / 贸易词，要带大公司或人物；模型名、没有大公司的不加",
      "+3 与中国有关" not in SS.score({"title": "DeepSeek开源推理框架DeepInfer"}, SS.DOMESTIC_BONUS)[1]
      and "+3 与中国有关" not in SS.score({"title": "研究称六款中国模型带有某指纹"}, SS.DOMESTIC_BONUS)[1]
      and "+3 与中国有关" in SS.score({"title": "黄仁勋回应出口管制"}, SS.DOMESTIC_BONUS)[1])
check("打分：主流媒体只看出处标签，科技媒体和博客不算；计数类中文数字（三项、五个）不算数字",
      SS.press_sources({"source": "Blog", "extra_urls": [{"source": "TechCrunch"}, {"source": "WSJ"}]}) == ["WSJ"]
      and not SS.press_sources({"source": "X"}) and "+1 有数字" not in SS.score({"title": "Claude新版API移除三项采样参数"})[1]
      and "+1 有数字" in SS.score({"title": "大企业AI采用率约四成"})[1])
_small = {"id": "s9", "title": "Databento营收增至3亿美元", "source": "Bloomberg"}
check("打分：主流媒体只给大公司 / 人物的事加分——小公司的事被彭博报了也不够第 2 条的门槛",
      "+2 主流媒体" not in SS.score(_small, SS.DOMESTIC_BONUS)[1] and SS.score(_small, SS.DOMESTIC_BONUS)[0] < SS.MIN_SCORE
      and SS.shorts_picks({"stories": [dict(_nv, id="s1"), _small]}, 2, bonus=SS.DOMESTIC_BONUS) == ["s1"])
check("选题：同一天里「人物 + 对华 + 主流媒体」的事排到普通大公司新闻前面（以前同分、靠日报顺序）",
      SS.pick_story({"stories": [{"id": "s1", "title": "Gemini接入Google Wallet分析支出"}, dict(_nv, id="s2")]}, SS.DOMESTIC_BONUS) == "s2")
check("打分：只是提到「用户」不算大数字；小公司也不算", "+1 大数字" not in SS.score({"title": "Claude用户可以改默认设置"}, SS.DOMESTIC_BONUS)[1]
      and "+1 大数字" not in SS.score({"title": "某小公司完成5亿美元融资"}, SS.DOMESTIC_BONUS)[1])
check("提问：安全类不写死「密码」", "密码" not in BS.BX.engage_line("Anthropic模型安全评估"))
check("打分：型号名也算大公司（Fable / Opus / Haiku，标题里没写 Claude 也认）",
      SS.score({"title": "Fable 5.2降价，评测任务成本反升"}) == (5, ["+3 大公司", "+1 有数字", "+2 能直接用", "-1 小众评测/学术"])
      and "+3 大公司" in SS.score({"title": "Haiku 5.5发布，平均成本降约75%"})[1] and "+3 大公司" in SS.score({"title": "Opus生成61万行CPython形式化代码"})[1])
check("打分：英文名贴着别的字母不算大公司（Metaview ≠ Meta、GPTZero ≠ GPT），小公司融资照扣",
      SS.score({"title": "Metaview 完成 3500 万美元 B 轮融资"})[0] == -2 and SS.score({"title": "GPTZero 融资 1000 万美元"})[0] == -2
      and "+3 大公司" not in SS.score({"title": "Macrohard发布新品"})[1])
check("打分：后面跟数字 / 连字符 / 中文、大小写不同照常认",
      all("+3 大公司" in SS.score({"title": t})[1] for t in ("GPT-6发布", "Qwen3.8开源", "NVIDIA发布新卡", "iPhone17上市", "MacBook降价", "Meta发布Muse Ember", "谷歌发布新模型")))
check("打分：高管变动（辞职 / 离任 / 下台）算冲突 —— 11-12 黄仁勋辞任只得 3 分、排在 IPO 和 Gemini 后面没出竖屏",
      SS.score({"title": "英伟达宣布黄仁勋辞职，克雷斯临时接任"}) == (6, ["+3 大公司", "+3 冲突/风险"])
      and all("+3 冲突/风险" in SS.score({"title": t})[1] for t in ("OpenAI CTO离任", "微软高管卸任", "Meta AI负责人下台")))
check("同一个产品 / 型号换说法 → 算重复", SS.similar("Mistral Large 4开放预览", "Mistral Large 4开放万亿参数"))
check("同公司不同事（只共用 Claude / Code 这类通用词）→ 不算重复",
      not SS.similar("Claude Code被曝泄露密码", "Claude Code扩展遭植入后门") and not SS.similar("Mistral发布Voxtral 3", "Mistral Large 4开放预览"))
check("纯中文标题：二字组重合度高 → 重复", SS.similar("白宫设立超级智能工作组", "白宫成立超级智能工作小组"))
import tempfile as _tf0
_dd = _tf0.mkdtemp(prefix="daily_ai_dd_")
def _hist(day, stories, posted):
    json.dump({"date": day, "stories": stories, "video": {"shorts": {i: {} for i in posted}}},
              open(os.path.join(_dd, f"video_{day}.json"), "w"), ensure_ascii=False)
_hist("2026-11-03", [{"id": "s1", "title": "Mistral Large 4开放预览"}, {"id": "s2", "title": "别的事"}], ["s1"])
_hist("2026-10-01", [{"id": "s1", "title": "Cerebras万亿参数模型部署"}], ["s1"])
_sl = {"date": "2026-11-08", "stories": [{"id": "s1", "title": "Mistral Large 4开放万亿参数，OpenAI跟进"},
                                         {"id": "s2", "title": "某公司发布新工具"}]}
check("只取窗口内、真发过的：Mistral 在，别的事 / 10 月初的不在",
      SS.recent_posted(_sl, data_dir=_dd) == ["Mistral Large 4开放预览"], SS.recent_posted(_sl, data_dir=_dd))
_rec = SS.recent_posted(_sl, data_dir=_dd)
check("旧闻排到最后（即使分更高）", SS.rank(_sl, _rec) == ["s2", "s1"] and SS.rank(_sl, []) == ["s1", "s2"], SS.rank(_sl, _rec))
os.environ["DAILY_AI_DATA_DIR"] = _dd
check("shorts_picks 自动读历史：旧闻不选；全是旧闻 → 保底选一件",
      SS.shorts_picks(_sl, 2) == ["s2"] and SS.shorts_picks({"date": "2026-11-08", "stories": _sl["stories"][:1]}, 2) == ["s1"],
      SS.shorts_picks(_sl, 2))
check("没有 date 的分镜表不去重", SS.recent_posted({"stories": []}) == [])
del os.environ["DAILY_AI_DATA_DIR"]

check("提问：安全类", "检查" in BS.BX.engage_line("Claude Code被曝泄露密码"))
check("提问：只是带「安全」两个字（网络安全评测、安全研究）不问「你会检查电脑吗」",
      "检查" not in BS.BX.engage_line("OpenAI的5个网络安全评测智能体越界读取了私有评分代码") and "检查" not in BS.douyin_ask("OpenAI的5个网络安全评测智能体越界读取了私有评分代码"))
check("提问：钱", "价格" in BS.BX.engage_line("OpenAI融资未达目标"))
check("提问：发布 / 开源", "试试" in BS.BX.engage_line("Mistral开源新模型"))
check("提问：对不上 → 默认三句里的一句、同一条每次一样",
      BS.BX.engage_line("白宫设立工作组") in BS.BX.ENGAGE_DEFAULT_ZH and BS.BX.engage_line("白宫设立工作组") == BS.BX.engage_line("白宫设立工作组"))

print("1c. 钩子校验（前 3 秒）")
check("套话开场 → 打回", "套话" in BS.hook_problem("近日Claude发布了新功能，支持本地运行。", "Claude新功能"))
check("设问 → 打回", "设问" in BS.hook_problem("你知道Claude又发布了什么吗？", "Claude新功能"))
check("太短 → 打回", "字" in BS.hook_problem("Claude出事了。", "Claude出事"))
check("没有具体事实 → 打回", "事实" in BS.hook_problem("Anthropic谈到了模型能力与安全措施的关系。", "Anthropic谈安全"))
check("钩子卡大字太短 → 打回", "hook.big" in BS.hook_problem("Claude Code被曝泄露密码，涉及1122个文件。", "泄露"))
check("合格的钩子 → 通过", BS.hook_problem("Claude Code被曝泄露密码，涉及1122个公开文件。", "Claude Code密码泄露") == "")
try:
    BS.validate(good(lines=[dict(good()["lines"][0], text="近日有消息称，Claude Code 出了冒牌扩展，最多5000名用户受影响。")] + good()["lines"][1:]), SRC, ASSETS)
    check("validate 会把坏钩子打回", False)
except BS.ShortError as e:
    check("validate 会把坏钩子打回", "套话" in str(e), str(e))

print("1b. polished：YouTube Shorts / B站竖屏找这件事的精修版 NeuronX 竖屏")
import tempfile as _tf
_sd = _tf.mkdtemp(prefix="daily_ai_pol_")
def _put(sub_dir, sid, date="2026-10-30", video=True):
    d = os.path.join(_sd, sub_dir); os.makedirs(d, exist_ok=True)
    if video: open(os.path.join(d, f"x_{sid}_neuronx.mp4"), "wb").write(b"v")
    json.dump({"date": date, "story": sid, "posts": {"douyin": {"title": f"钩子标题{sid}"}},
               "files": {"neuronx": {"video": f"x_{sid}_neuronx.mp4"}}}, open(os.path.join(d, "short.json"), "w"), ensure_ascii=False)
_put("short", "s1"); _put("short_extra", "s2")
_p1, _p2 = BS.polished(SL, _sd, "s1"), BS.polished(SL, _sd, "s2")
check("第 1 条在 short/、第 2 条在 short_extra/，都带抖音标题", _p1 and _p1["title"] == "钩子标题s1" and _p1["video"].endswith("x_s1_neuronx.mp4")
      and _p2 and _p2["title"] == "钩子标题s2", (_p1, _p2))
check("没有精修版的件 → None", BS.polished(SL, _sd, "s3") is None)
_put("short", "s1", date="2026-10-01")
check("不是这一期的精修版 → None", BS.polished(SL, _sd, "s1") is None)
os.remove(os.path.join(_sd, "short", "x_s1_neuronx.mp4")); _put("short", "s1", video=False)
check("视频文件不在 → None", BS.polished(SL, _sd, "s1") is None)

print("2. 数字核对：完整数字比，5 不混进 5000，千分位逗号不计")
check("材料里有的数字通过", BS.bad_numbers("5000名用户，版本 2.1.313", SRC) == [])
check("5 不算出现过", BS.bad_numbers("影响5名用户", SRC) == ["5"])
check("千分位逗号不计", BS.bad_numbers("5,000 名", SRC) == [])
check("材料里没有的数字被挑出", BS.bad_numbers("增长了30%", SRC) == ["30"])

print("3. 校验：钩子卡强制、数字卡降级、提问补问号、话题清洗、画面自动补")
script, warns = BS.validate(good(), SRC, ASSETS)
vis = [l["visual"] for l in script["lines"]]
check("第一句强制钩子卡并告警", vis[0] == "hook" and any("钩子卡" in w for w in warns), (vis, warns))
check("合格的数字卡保留 number / label", script["lines"][2].get("number") == "5000人" and vis[2] == "number", script["lines"][2])
check("不在清单里的画面自动换成素材", vis[3] in {"fx:3", "page:3", "media:1"} and vis[3] != vis[2], vis)
check("不再有结尾提问", "question" not in script)
check("话题去 # 去太短", script["tags"] == ["AI安全", "Claude"], script["tags"])
bad_num = good(); bad_num["lines"][2]["number"] = "7000人"
script2, w2 = BS.validate(bad_num, SRC, ASSETS)
check("数字卡的数字不在材料里 → 降级成素材画面", script2["lines"][2]["visual"] != "number" and any("数字卡" in w for w in w2))

print("4. 打回：编数字、情绪词、账号名、链接、标题超长、太短")
def raises(obj, word):
    try:
        BS.validate(obj, SRC, ASSETS)
        return False, ""
    except BS.ShortError as e:
        return word in str(e), str(e)
o = good(); o["lines"][1]["text"] = "扩展市场出现了恶意版本，下载量达到12000次。"
r = raises(o, "12000"); check("编出来的数字打回并点名", r[0], r[1])
o = good(); o["lines"][1]["text"] = "扩展市场出现了恶意版本，冒充 Copilot Pro。"
r = raises(o, "Copilot"); check("材料里没有的英文名打回并点名", r[0], r[1])
o = good(); o["lines"][1]["text"] = "这个 AI 扩展会调用 API 收集信息。"
check("AI / API 这类通用词不算编名字", not raises(o, "英文名")[0])
o = good(); o["lines"][3]["text"] = "这件事细思极恐，装过的人要小心。"
r = raises(o, "细思极恐"); check("情绪词打回", r[0], r[1])
o = good(); o["body"] = "关注 AI晨读，每天一条。"
r = raises(o, "AI晨读"); check("账号名打回", r[0], r[1])
o = good(); o["body"] = "详情见 cursor.com 公告。"
r = raises(o, "cursor.com"); check("域名打回", r[0], r[1])
o = good(); o["titles"]["xhs"] = "最多5000人受影响而且卸载以后也可能残留"
r = raises(o, "xhs 标题"); check("小红书标题超 20 字打回", r[0], r[1])
o = good(); o["lines"] = o["lines"][:2]
r = raises(o, "lines"); check("句数不够打回", r[0], r[1])

print("4b. 开头要先点出主角，不能从数字起头")
T = "Claude Code扩展遭植入后门"
check("带上标题里的英文名 → 通过", BS.subject_problem("Claude Code 出了冒牌扩展，最多5000人中招。", T) == "")
check("没提主角 → 打回", "主角" in BS.subject_problem("卸载了恶意扩展也未必清得干净。", T))
check("以「最多 + 数字」开头 → 打回", "开头" in BS.subject_problem("最多5000名用户可能受影响。", T))
check("纯中文标题：共用两字词就算点到", BS.subject_problem("火狐浏览器被模型攻破。", "模型攻破火狐浏览器") == "")
r = raises(good(lines=[{"text": "卸载恶意扩展也未必清得干净，装过的要注意。", "visual": "hook"}] + good()["lines"][1:]), "主角")
check("validate 不带 title 时不查主角（只查数字开头）", not r[0])
try:
    BS.validate(good(lines=[{"text": "卸载恶意扩展也未必清得干净，装过的要注意。", "visual": "hook"}] + good()["lines"][1:]), SRC, ASSETS, title=T)
    check("validate 带 title：没提主角打回", False)
except BS.ShortError as e:
    check("validate 带 title：没提主角打回", "主角" in str(e), str(e))

print("5. 打回后把原因喂回去重写一次")
calls = []
def llm(prompt, label=""):
    calls.append(prompt)
    if len(calls) == 1:
        o = good(); o["lines"][1]["text"] = "下载量达到12000次。"
        return json.dumps(o, ensure_ascii=False)
    return json.dumps(good(), ensure_ascii=False)
s, _ = BS.generate(SRC, ASSETS, llm=llm)
check("第二次成功", len(calls) == 2 and s["lines"][0]["visual"] == "hook")
check("第二次的提示词里带上次的打回原因", "12000" in calls[1] and "上次被打回的原因" in calls[1])
check("提示词带原始材料和素材清单", "<原始材料>" in calls[0] and "fx:3" in calls[0])

print("6. 文案：小红书 AI晨读，抖音 / 视频号 NeuronX")
p = BS.posts(script)
check("小红书正文用 AI晨读 结尾", "AI晨读" in p["xhs"]["body"] and "NeuronX" not in p["xhs"]["body"])
check("抖音、视频号用 NeuronX，不出现 AI晨读",
      all("NeuronX" in p[k]["body"] and "AI晨读" not in p[k]["body"] for k in ("douyin", "channels")))
check("抖音话题不超过 5 个", len(p["douyin"]["tags"]) <= 5)
check("旁白里不提问（作者 11-09 定）", all("？" not in ln["text"] for ln in script["lines"]))
check("发布文案结尾有互动提问（在口号前）：小红书 / 视频号同一句",
      all(BS.BX.engage_line(script["titles"]["xhs"] + " " + script["body"]) in p[k]["body"] for k in ("xhs", "channels"))
      and p["xhs"]["body"].index(BS.BX.engage_line(script["titles"]["xhs"] + " " + script["body"])) < p["xhs"]["body"].index("AI晨读"))
check("抖音专用：站队式提问（评论 1 / 评论 2）+ 结果式关注引导，不影响其他平台",
      "评论 1" in p["douyin"]["body"] and BS.DOUYIN_OUTRO in p["douyin"]["body"] and "评论 1" not in p["xhs"]["body"] + p["channels"]["body"]
      and BS.DOUYIN_OUTRO not in p["xhs"]["body"] + p["channels"]["body"] and "NeuronX" in p["douyin"]["body"])
check("抖音提问按内容挑", "检查" in BS.douyin_ask("Claude Code被曝泄露密码") and "价格" in BS.douyin_ask("OpenAI融资未达目标")
      and BS.douyin_ask("白宫设立工作组") == BS.DOUYIN_ASK_DEFAULT)
check("竖屏顶部品牌：xhs=AI晨读，neuronx=NeuronX", "AI晨读" in BS.BRANDS["xhs"]["top"] and "NeuronX" in BS.BRANDS["neuronx"]["top"])

print("7. 截图裁切框：围着划亮句、4:3、不出界；没有划亮句取中间一半宽")
x, y, w, h = BS.page_crop({"rect": {"x": 400, "y": 1800, "width": 1000, "height": 70}}, 2560, 4320)
check("4:3 且包住划亮句", abs(w / h - 4 / 3) < 0.01 and x <= 400 and x + w >= 1400 and y <= 1800 <= y + h, (x, y, w, h))
x, y, w, h = BS.page_crop({"rect": {"x": 2400, "y": 4300, "width": 150, "height": 20}}, 2560, 4320)
check("贴边也不出界", x >= 0 and y >= 0 and x + w <= 2560 and y + h <= 4320, (x, y, w, h))
x, y, w, h = BS.page_crop({}, 2560, 4320)
check("没有划亮句：一半宽、居中、跳过顶栏", w == 1280 and x == 640 and y > 0, (x, y, w, h))

print("7b. 配图只用第一张（第二张起常是转载方的图）")
_md = tempfile.mkdtemp(prefix="daily_ai_short_media_")
for n in (1, 2, 10):
    open(os.path.join(_md, f"story_s1_m{n}.png"), "wb").write(b"x")
_ids = [a["id"] for a in BS.asset_list(SL, _md, "s1")]
check("只有 media:1", _ids == ["media:1"], _ids)

print("7c. YouTube 页面截图不进精修版；复用稿子里指向它的画面重新分配")
_yt = {"stories": SL["stories"], "shots": [{"id": 3, "kind": "screenshot", "story": "s1", "image": "shot_03.png",
                                             "image_kind": "page", "host": "youtube.com", "narration": "x"}]}
open(os.path.join(_md, "shot_03.png"), "wb").write(b"x")
_assets = BS.asset_list(_yt, _md, "s1")
check("YouTube 截图被排除", [a["id"] for a in _assets] == ["media:1"], [a["id"] for a in _assets])
_lines = [{"text": "a", "visual": "hook"}, {"text": "b", "visual": "page:3"}, {"text": "c", "visual": "quote"}]
BS.reassign_stale(_lines, _assets)
check("失效的 page:3 → media:1，其它不动", [l["visual"] for l in _lines] == ["hook", "media:1", "quote"], _lines)

print("8. 时间轴与分段：首句 0.15 秒开口、结尾卡多停、同画面合并")
spans, total = BS.timeline(script, [3.0, 4.0, 3.0, 3.0, 3.0])
check("首句在 LEAD 秒开口（钩子卡先进场）、句间 0.1 秒", spans[0] == (BS.snap(BS.LEAD), 3.0) and abs(spans[1][0] - (BS.LEAD + 3.1)) < 0.034, spans)
check("总长 = 最后一句结束 + 结尾停留", abs(total - (spans[-1][0] + 3.0 + BS.TAIL)) < 0.034, total)
sc = {"lines": [{"text": "a", "visual": "hook"}, {"text": "b", "visual": "page:3"}, {"text": "c", "visual": "page:3"},
                {"text": "d", "visual": "number", "number": "5000", "label": "x"}]}
sp, tt = BS.timeline(sc, [2, 2, 2, 2])
segs = BS.segments(sc, sp, tt)
check("相邻同素材合并成一段", [s["visual"] for s in segs] == ["hook", "page:3", "number", "end"], [s["visual"] for s in segs])
check("第一段从 0 开始，最后一段到结尾", segs[0]["start"] == 0.0 and segs[-1]["end"] == tt)
check("段与段首尾相接", all(abs(a["end"] - b["start"]) < 1e-6 for a, b in zip(segs, segs[1:])))

print("8b. 对齐到帧：段长都是整帧，拼起来不累积误差")
sp, tt = BS.timeline(sc, [2.017, 1.333, 2.211, 1.9, 1.07])
segs = BS.segments(sc, sp, tt)
check("每段起止都在 1/30 秒的格上", all(abs(x * 30 - round(x * 30)) < 0.01 for g in segs for x in (g["start"], g["end"])),
      [(g["start"], g["end"]) for g in segs])
check("总长也对齐到帧", abs(tt * 30 - round(tt * 30)) < 0.01, tt)
cmds = []
BS.mix_audio(["a.wav", "b.wav"], [(0.15, 1.0), (1.25, 1.0)], 3.0, "o.wav", runner=lambda a, **k: cmds.append(a))
check("混音时统一响度到 -14 LUFS", "loudnorm=I=-14" in " ".join(cmds[0]))

print("9. ASS：品牌、钩子数字、结尾卡关注引导、来源角标、字幕高亮")
spans, total = BS.timeline(script, [3.0, 4.0, 3.0, 3.0, 3.0])
for brand, name in (("xhs", "AI晨读"), ("neuronx", "NeuronX")):
    a = BS.build_ass(script, spans, total, "Claude Code扩展遭植入后门", brand, "10.30", ASSETS)
    check(f"{brand}：顶部和结尾卡都是 {name}", a.count(name) >= 2, brand)
a = BS.build_ass(script, spans, total, "Claude Code扩展遭植入后门", "neuronx", "10.30", ASSETS)
check("钩子卡大数字", ",Num,," in a and "5000人" in a)
subs = [l for l in a.splitlines() if ",Sub,," in l]
check("字幕里的数字高亮成强调色", any("{\\c" + BS.ACCENT + "}5000" in l for l in subs), subs[:2])
check("结尾卡写关注引导", "关注" in a)
check("AI晨读 不出现在 NeuronX 版里", "AI晨读" not in a)
check("右上角一直挂着 AI 合成配音", BS.AI_TAG in a)
import re as _re
check("字幕在右侧按钮列左边（中心 x 往左挪）", all(f"\\pos({BS.SUB_X},{BS.SUB_Y})" in l for l in subs) and BS.SUB_X < 540, subs[:1])
check("卡片整段慢放大（不是静止的）", "\\fscx106" in a)
_hook_num = a.split(",Num,,")[1].split("\n")[0]
_hook_big = next(l for l in a.splitlines() if ",Big,," in l and "卸载仍可能有残留" in l)
check("钩子卡第 1 帧就看得见：数字和大字都不从透明开始（可能被当封面）", "\\alpha&HFF&" not in _hook_num and "\\alpha&HFF&" not in _hook_big
      and "\\fad(" not in _hook_big)
check("钩子卡数字有落定动画（略大 → 原大小），之后慢放大", "\\fscx108" in _hook_num and "\\t(0,260,\\fscx100\\fscy100)" in _hook_num and "\\fscx106" in _hook_num)

print("10. 钩子卡 Remotion 版（SHORT_FX_HOOK）：字画在片段里、ASS 不再叠；渲不出来退回 ASS 版")
a2 = BS.build_ass(script, spans, total, "Claude Code扩展遭植入后门", "neuronx", "10.30", ASSETS, fx_hook=True)
_nums = lambda t: sum(",Num,," in l for l in t.splitlines())  # noqa: E731
check("fx_hook：ASS 里少了钩子那一行大数字（数字卡照旧）", _nums(a) - _nums(a2) == 1, (_nums(a), _nums(a2)))
check("fx_hook：字幕、顶部品牌、结尾卡照旧", sum(",Sub,," in l for l in a2.splitlines()) == len(subs) and "NeuronX" in a2 and "关注" in a2)
check("默认关", BS.FX_HOOK is False or os.environ.get("SHORT_FX_HOOK") == "1")
_orig = (BS.FX.fx_available, BS.render_hook_fx)
for boom in (False, True):
    calls, written = [], {}
    def _fake_hook(sc, d, bg, out, boom=boom):
        calls.append((round(d, 3), out))
        if boom:
            raise RuntimeError("remotion 挂了")
        open(out, "w").close()
    BS.FX.fx_available, BS.render_hook_fx = (lambda: True), _fake_hook
    work = tempfile.mkdtemp(prefix="daily_ai_short_fx_")
    def _ff(args, cwd):
        if any(str(x).endswith(".mp4") and "seg_" in str(x) for x in args[-1:]):
            open(args[-1], "w").close()
    logs = []
    BS.render_video(script, spans, total, ASSETS, work, work, os.path.join(work, "o.mp4"), "a.wav", "标题", "neuronx", "10.30",
                    runner=_ff, dims=lambda p: (1920, 1080), fx_hook=True, log=logs.append)
    ass = open(os.path.join(work, "neuronx.ass"), encoding="utf-8").read()
    concat = open(os.path.join(work, "concat.txt"), encoding="utf-8").read()
    if not boom:
        check("钩子段走 Remotion，只渲一次", len(calls) == 1 and "hookfx" in concat.splitlines()[0], (calls, concat[:80]))
        check("钩子段时长 = 第一段", abs(calls[0][0] - BS.segments(script, spans, total)[0]["end"]) < 1e-6, calls)
        check("Remotion 版成功时 ASS 不叠钩子大数字", _nums(ass) == _nums(a2), (_nums(ass), _nums(a2)))
    else:
        check("Remotion 失败：退回 ffmpeg 段 + ASS 钩子字", "hookfx" not in concat and ",Num,," in ass and any("回到 ASS 版" in l for l in logs), logs)
BS.FX.fx_available, BS.render_hook_fx = _orig

print("11. 观点候选（2026-11-16）：第一人称、不碰政府 / 官员、不给投资建议、数字出自材料；不合格的去掉、不打回整份稿子")
_tk = good(takes=["装了这种扩展的人，卸载那一下才最容易中招。",
                  "冒牌货都能上架，这个扩展市场的审核基本等于没有。",
                  "我认为卸载后的残留比扩展本身更值得在意。",               # AI 腔：我认为 / 更值得
                  "政府应该出手管管扩展市场的审核才对。",                   # 政府
                  "受影响的人可能多达12000名，比说的多。",                  # 编数字
                  "现在正好趁这个消息做空这家公司。",                       # 投资建议
                  "你的电脑里还有没有残留？"])                              # 提问
_s3, _w3 = BS.validate(_tk, SRC, ASSETS)
check("合格的两个留下、顺序不变", _s3["takes"] == ["装了这种扩展的人，卸载那一下才最容易中招。", "冒牌货都能上架，这个扩展市场的审核基本等于没有。"], _s3["takes"])
check("去掉的每个都有原因", sum("观点候选去掉" in w for w in _w3) == 5 and any("政府" in w for w in _w3) and any("12000" in w for w in _w3)
      and any("投资建议" in w for w in _w3) and any("AI 腔" in w for w in _w3) and any("提问" in w for w in _w3), _w3)
_s4, _w4 = BS.validate(good(takes=["我认为审核要更严格才行。"]), SRC, ASSETS)
check("一个合格的都没有：不打回，只提醒作者自己写", _s4["takes"] == [] and any("只剩 0 个" in w for w in _w4), _w4)
check("AI 腔（2026-11-17）：套话开头、说教、空话都去掉",
      all("AI 腔" in BS.take_problem(t, SRC) for t in ("我认为，最该分清的是募资目标和实际到账。", "在我看来，需要把认购热度和盈利分开看。",
                                                      "这件事值得关注，影响不容忽视。", "对于普通用户而言，需要留意后续进展。")))
try:
    BS.validate(good(takes=["我认为审核要更严格才行。"]), SRC, ASSETS, strict_takes=True)
    check("第一次生成（strict_takes）：合格的观点不到 2 个 → 打回重写", False)
except BS.ShortError as e:
    check("第一次生成（strict_takes）：合格的观点不到 2 个 → 打回重写，原因带 AI 腔", "AI 腔" in str(e), str(e))
_gc = []
def _llm_takes(prompt, label=""):
    _gc.append(prompt)
    return json.dumps(good(takes=["我认为审核要更严格才行。"] if len(_gc) == 1 else _tk["takes"]), ensure_ascii=False)
_sg, _ = BS.generate(SRC, ASSETS, llm=_llm_takes)
check("generate：第一次观点不合格 → 重写一次；最后一次不再因观点拦整份稿子", len(_gc) == 2 and len(_sg["takes"]) == 2 and "AI 腔" in _gc[1])
check("观点里的「我认为」不算旁白里的判断词（旁白照样不许）", "takes" in _s3 and not BS.BANNED_RE.search(" ".join(l["text"] for l in _s3["lines"])))
check("作者自己写的：只查长度、账号名、链接",
      BS.take_problem("这事儿我站审核更严那边", "", custom=True) == "" and "字" in BS.take_problem("好", "", custom=True)
      and "链接" in BS.take_problem("我认为看 cursor.com 的公告就懂了", "", custom=True) and "账号名" in BS.take_problem("关注 NeuronX 看后续吧朋友们", "", custom=True))

print("11b. --take：数字 = 第几个候选，文字 = 自己写的")
_prior = {"story": "s1", "script": dict(_s3)}
check("1 / 2 → 对应候选", BS.resolve_take(_prior, "2") == _s3["takes"][1] and BS.resolve_take(_prior, " 1 ") == _s3["takes"][0])
for bad_arg, word in (("3", "第 3 个"), ("", "空"), ("好", "字")):
    try:
        BS.resolve_take(_prior, bad_arg); check(f"--take {bad_arg!r} → 报错", False)
    except BS.ShortError as e:
        check(f"--take {bad_arg!r} → 报错（{word}）", word in str(e), str(e))
check("自己写的原样用", BS.resolve_take(_prior, "我觉得这次卸载不干净的问题更麻烦") == "我觉得这次卸载不干净的问题更麻烦")
try:
    BS.build(SL, DIGEST, _md, os.path.join(TMP, "take_out"), sid="s1", take="我认为……", prior={})
    check("加观点但分镜表里没有记下的稿子 → 报错，不重写稿子", False)
except BS.ShortError as e:
    check("加观点但分镜表里没有记下的稿子 → 报错，不重写稿子", "记下的稿子" in str(e), str(e))

print("11c. 加观点：旁白最后多一句、观点卡单独一段、文案带「我的看法」")
_wt = BS.with_take(script, "我认为卸载后的残留更值得在意。")
check("原稿不变，渲的稿子多一句观点卡", len(_wt["lines"]) == len(script["lines"]) + 1 and _wt["lines"][-1]["visual"] == "take"
      and script["lines"][-1]["visual"] != "take" and BS.with_take(script, "") is script)
_sp, _tt = BS.timeline(_wt, [3.0] * len(_wt["lines"]))
_sg = BS.segments(_wt, _sp, _tt)
check("观点卡是单独一段，后面才是结尾卡", [g["visual"] for g in _sg][-2:] == ["take", "end"], [g["visual"] for g in _sg])
_a3 = BS.build_ass(_wt, _sp, _tt, "Claude Code扩展遭植入后门", "neuronx", "10.30", ASSETS)
check("观点卡写「我的看法」和观点原文，底下不再重复字幕", "我的看法" in _a3 and "残留更值得在意" in _a3
      and not any("残留更值得在意" in l for l in _a3.splitlines() if ",Sub,," in l))
_p3 = BS.posts(script, "我认为卸载后的残留更值得在意。")
check("三个平台的文案都带观点，没选观点时不带",
      all("我的看法：我认为卸载后的残留更值得在意。" in _p3[k]["body"] for k in ("xhs", "douyin", "channels"))
      and all("我的看法" not in BS.posts(script)[k]["body"] for k in ("xhs", "douyin", "channels")))
check("记进分镜表的字段里有 take", "take" in BS.RECORD_KEYS)

print("11d. 多家出处：读到正文的才加，标明媒体；付费墙 / 报错跳过；最多 3 家")
_calls = []
def _fetch(url, max_chars=0):
    _calls.append(url)
    if url.endswith("/err"):
        raise RuntimeError("boom")
    if url.endswith("/pay"):
        return {"kind": "skipped", "text": "subscribe"}
    return {"kind": "article", "text": f"正文来自 {url}。" + "细节" * 150, "final_url": url}
_st = {"url": "https://cnbc.com/a", "source": "CNBC",
       "extra_urls": [{"url": "https://bloomberg.com/pay", "source": "Bloomberg"}, {"url": "https://x.com/err", "source": "X"},
                      {"url": "https://bi.com/b", "source": "Business Insider"}, {"url": "https://cnbc.com/a", "source": "CNBC"},
                      {"url": "https://r.com/c", "source": "Reuters"}, {"url": "https://t.com/d", "source": "TechCrunch"}]}
_ot = BS.other_sources(_st, fetch=_fetch, log=lambda m: None)
check("读到正文的按顺序加、标明媒体；付费墙和报错的跳过；同一个链接不抓两次",
      _ot.count("【出处 · ") == 3 and _ot.index("【出处 · CNBC】") < _ot.index("【出处 · Business Insider】") < _ot.index("【出处 · Reuters】")
      and "Bloomberg" not in _ot and _calls.count("https://cnbc.com/a") == 1, _ot[:200])
check("最多 3 家，够了就不再抓", "https://t.com/d" not in _calls, _calls)
check("每家截到上限", all(len(seg) <= BS.SOURCE_CHARS + 40 for seg in _ot.split("\n")))
check("出处正文接在原始材料最后（也是数字核对的依据）", BS.source_text(SL, DIGEST, "s1", "【出处 · CNBC】增至7000人").endswith("增至7000人")
      and BS.bad_numbers("7000人", BS.source_text(SL, DIGEST, "s1", "【出处 · CNBC】增至7000人")) == [])

print("11e. 作者的编辑要求 + 补充材料（2026-11-17）：要求进提示词但不算材料；补充的链接去抓、文字原样当材料")
_am = BS.author_material("https://a.com/ok | Anthropic's IPO is closed to institutional investors in mainland China\nhttps://a.com/pay",
                         fetch=lambda u, max_chars=0: ({"kind": "article", "title": "官方公告", "text": "限制条款 " * 100} if u.endswith("/ok")
                                                       else {"kind": "skipped", "reason": "付费墙"}), log=lambda m: None)
check("链接读到正文 → 带标题当材料；读不到 → 跳过；文字 → 【作者补充】原样",
      "【作者补充的出处 · 官方公告】" in _am and "【作者补充】Anthropic's IPO is closed" in _am and "pay" not in _am, _am[:160])
check("空的补充材料 → 空", BS.author_material("", fetch=lambda u, max_chars=0: {}) == "")
_pp = BS.build_prompt(SRC, ASSETS, note="结合 Claude 在国内被限制使用的背景")
check("编辑要求放在材料之后、单独一段，不混进 <原始材料>",
      "<作者的编辑要求>\n结合 Claude 在国内被限制使用的背景" in _pp and "限制使用" not in _pp.split("<原始材料>")[1].split("</原始材料>")[0])
check("没有要求时不出现这一段", "<作者的编辑要求>\n" not in BS.build_prompt(SRC, ASSETS))

print("2b. 标准单位换算（2026-11-17 作者定）：数值完全相等才算；Token 直接写")
_US = "Qwen4-Max is a 2.4T-parameter MoE model with a 1M-token context. Raise up to $90.4B. 7.5 亿元。15 million users"
for t in ("2.4万亿参数", "一次能读100万 Token", "至多904亿美元", "7.5亿元", "750 million", "1500万用户"):
    check(f"换算相等 → 通过：{t}", BS.bad_numbers(t, _US) == [], BS.bad_numbers(t, _US))
for t, bad in (("约1亿 Token", ["1"]), ("101万 Token", ["101"]), ("15亿用户", ["15"]), ("2.5万亿参数", ["2.5"])):
    check(f"换算不相等 / 约数 → 挑出来：{t}", BS.bad_numbers(t, _US) == bad, BS.bad_numbers(t, _US))
check("Token 不算编出来的英文名", "token" in BS.LATIN_OK)

print("11f. 只重新生成观点（2026-11-17）：旁白不变，只换观点候选；不够两个重写一次")
_tc = []
def _llm_t(prompt, label=""):
    _tc.append((label, prompt))
    return json.dumps({"takes": ["我认为要分清这两件不同的事情才行。"] if len(_tc) == 1 else _tk["takes"][:2]}, ensure_ascii=False)
_nt, _ntw = BS.generate_takes(SRC, script, llm=_llm_t, note="说狠一点")
check("第一次 AI 腔 → 带原因重写；第二次拿到两个", len(_tc) == 2 and _nt == _tk["takes"][:2] and "AI 腔「我认为」" in _tc[1][1], (_nt, [c[0] for c in _tc]))
check("提示词：只有观点那一节（不带画面规则）、带已定稿的旁白和编辑要求",
      "## 观点候选" in _tc[0][1] and "## 画面" not in _tc[0][1] and script["lines"][0]["text"] in _tc[0][1] and "说狠一点" in _tc[0][1])
os.environ["SHORT_TAKES_ONLY"] = "只重新生成观点"
check("SHORT_TAKES_ONLY 认表单里的选项文字", BS.takes_only())
try:
    BS.build(SL, DIGEST, _md, os.path.join(TMP, "takes_out"), sid="s1", prior={})
    check("只重新生成观点但没有记下的稿子 → 报错", False)
except BS.ShortError as e:
    check("只重新生成观点但没有记下的稿子 → 报错", "记下的稿子" in str(e), str(e))
os.environ.pop("SHORT_TAKES_ONLY")
check("没设时不是只生成观点", not BS.takes_only())

print("\n钩子校验：停用 / 弃用这类动作词（2026-11-21 那期两稿都被打回）")
check("「Cursor考虑逐步停用中国开放模型」算有具体事实", BS.hook_problem("Cursor考虑逐步停用中国开放模型。", "Cursor拟停用中国模型") == "")
check("没数字也没动作的空话照样打回，并把那句话带进原因", "你写的是「这家公司最近的情况值得大家关注一下」" in BS.hook_problem("这家公司最近的情况值得大家关注一下", "值得关注的公司"))

print("\n配音备用引擎：首选整条配不下来就整条换")
_calls = []
def _synth(text, out, voice=None, provider=None):
    _calls.append((provider, voice))
    if provider == "doubao2":
        raise RuntimeError("豆包 2.0 合成失败：code=45000292 msg=quota exceeded for types: text_words_lifetime")
    if provider == "doubao":
        raise RuntimeError("1.0 也挂了")
    open(out, "wb").write(b"x")
def _run(cmd, check=True, capture_output=True):
    open(cmd[-1], "wb").write(b"x")
_tmp = tempfile.mkdtemp(prefix="short_fb_")
os.environ["TTS_VOICE"] = "zh_male_liufei_uranus_bigtts"
_logs = []
out, used, warn = BS.voice_with_fallback(["第一句。", "第二句。"], _tmp, "doubao2", synth=_synth, runner=_run, log=_logs.append)
check("2.0 额度用完 → 依次试备用引擎，用上第一个能用的", used == "openai" and len(out) == 2 and [c[0] for c in _calls] == ["doubao2", "doubao", "openai", "openai"], _calls)
check("备用引擎用自己的默认声音，不带首选引擎的声音编号", _calls[-1][1] == "onyx" and _calls[0][1] == "zh_male_liufei_uranus_bigtts", _calls)
check("换了引擎要留一条提醒（写进记录的 warnings）", "备用引擎 openai" in warn and "quota exceeded" in warn and any("整条改用备用引擎" in x for x in _logs))
os.environ["SHORT_TTS_FALLBACK"] = ""
try:
    BS.voice_with_fallback(["第三句。"], _tmp, "doubao2", synth=_synth, runner=_run, log=lambda *a: None); _raised = False
except RuntimeError:
    _raised = True
check("SHORT_TTS_FALLBACK 设成空 → 不要备用，照旧失败", _raised)
del os.environ["SHORT_TTS_FALLBACK"], os.environ["TTS_VOICE"]
_calls.clear()
out, used, warn = BS.voice_with_fallback(["第四句。"], _tmp, "openai", synth=_synth, runner=_run, log=lambda *a: None)
check("首选引擎正常 → 不换、没有提醒", used == "openai" and warn == "" and len(_calls) == 1)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
