# -*- coding: utf-8 -*-
"""日播播客源（build_podcast_feed.py）· 期次索引、RSS 结构与转义、保留上限与清理、digest 回填、没有素材时跳过。

离线：ffmpeg 只用来转码一段合成的音频（没有 ffmpeg 时跳过转码那几项）；不联网、不需要密钥。
"""

import os, sys, json, shutil, tempfile, subprocess
import xml.etree.ElementTree as ET
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_podcast_")
for k, sub in (("DAILY_AI_DATA_DIR", "data"), ("SITE_DIR", "site"), ("VIDEO_OUTPUT_DIR", "output")):
    os.environ[k] = os.path.join(TMP, sub)
    os.makedirs(os.environ[k], exist_ok=True)
os.environ["SITE_BASE_URL"] = "https://pod.example.com/"
import build_podcast_feed as P

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

print("1. 小工具")
check("hms", P.hms(0) == "00:00:00" and P.hms(3661.4) == "01:01:01" and P.hms(None) == "00:00:00")
check("pubDate 是北京时间 18:30", "18:30:00 +0800" in P.rfc822("2026-10-15") and P.rfc822("2026-10-15").startswith("Thu, 15 Oct 2026"))
check("站点地址去掉结尾斜杠", P.base_url() == "https://pod.example.com")

print("2. 期次索引：同一天只留一条、从新到旧、超出上限被挤掉")
idx = {"episodes": []}
for d in ("2026-10-13", "2026-10-15", "2026-10-14"):
    P.add_episode(idx, {"date": d, "audio": f"daily_{d}.mp3", "title": d})
check("按日期从新到旧", [e["date"] for e in idx["episodes"]] == ["2026-10-15", "2026-10-14", "2026-10-13"])
P.add_episode(idx, {"date": "2026-10-14", "audio": "daily_2026-10-14.mp3", "title": "重跑"})
check("同一天重跑只替换", len(idx["episodes"]) == 3 and [e["title"] for e in idx["episodes"] if e["date"] == "2026-10-14"] == ["重跑"])
big = {"episodes": [{"date": f"2026-{m:02d}-{d:02d}", "audio": "x"} for m in (7, 8, 9) for d in range(1, 29)]}
dropped = P.add_episode(big, {"date": "2026-10-01", "audio": "y"})
check("最多保留 KEEP 期，最旧的被挤掉", len(big["episodes"]) == P.KEEP and big["episodes"][0]["date"] == "2026-10-01"
      and len(dropped) == 85 - P.KEEP, (len(big["episodes"]), len(dropped)))
check("损坏 / 不存在的索引文件当作空", P.load_index(os.path.join(TMP, "nope.json")) == {"episodes": []})

print("3. RSS：结构、转义、enclosure 与时长")
idx = {"episodes": [{"date": "2026-10-15", "title": "A <b>&</b> B", "description": "x\n\n<script>1</script>", "audio": "daily_2026-10-15.mp3",
                     "bytes": 4500000, "duration_sec": 541.6, "page": "digests/digest_2026-10-15.html"}]}
xml = P.build_feed(idx, "https://pod.example.com")
root = ET.fromstring(xml)
ns = {"itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd"}
ch = root.find("channel")
check("合法 XML，语言 zh-CN，有封面与分类", ch.find("language").text == "zh-CN" and ch.find("itunes:image", ns).get("href").endswith("/podcast_cover.png")
      and ch.find("itunes:category", ns).get("text") == "Technology")
it = ch.find("item")
enc = it.find("enclosure")
check("enclosure：绝对地址、字节数、audio/mpeg", enc.get("url") == "https://pod.example.com/audio/daily_2026-10-15.mp3"
      and enc.get("length") == "4500000" and enc.get("type") == "audio/mpeg")
check("时长 hh:mm:ss、guid 稳定", it.find("itunes:duration", ns).text == "00:09:02" and it.find("guid").text == "daily_2026-10-15.mp3")
check("标题 / 简介里的标签被转义，不会变成元素", it.find("title").text == "A <b>&</b> B" and "<script>" in it.find("description").text
      and it.find("script") is None)
check("链接指向日报网页", it.find("link").text == "https://pod.example.com/digests/digest_2026-10-15.html")

print("4. 简介：速览 + 今天讲的几件事")
d = P.describe({"tldr": "今天<b>重点</b>是验证。"}, {"stories": [{"title": "甲"}, {"title": "乙"}, {"title": ""}]})
check("去标签、编号、跳过空标题", d == "今天重点是验证。\n\n今天讲的几件事：1. 甲；2. 乙", repr(d))
check("什么都没有 → 空串", P.describe({}, None) == "")
d = P.describe({"tldr": "x"}, None, page_url="https://s/digests/digest_2026-10-15.html", subscribe_url="https://s/subscribe.html")
check("给了链接 → 末尾两行「全文 / 订阅邮件版」（兑现旁白结尾的「入口在简介里」）",
      d == "x\n\n全文：https://s/digests/digest_2026-10-15.html\n订阅邮件版：https://s/subscribe.html", repr(d))
_env = os.environ.get("SUBSCRIBE_URL"); os.environ.pop("SUBSCRIBE_URL", None)
check("订阅入口默认站内 subscribe.html", P.subscribe_link() == P.base_url() + "/subscribe.html")
os.environ["SUBSCRIBE_URL"] = "https://buttondown.com/neuronx"
check("设了 SUBSCRIBE_URL 就用它", P.subscribe_link() == "https://buttondown.com/neuronx")
os.environ["SUBSCRIBE_URL"] = "not a url"
check("SUBSCRIBE_URL 不是网址 → 回到站内页", P.subscribe_link() == P.base_url() + "/subscribe.html")
os.environ.pop("SUBSCRIBE_URL", None)
if _env is not None: os.environ["SUBSCRIBE_URL"] = _env

print("5. 清理旧音频：只删不在名单里的 daily_*.mp3")
ad = os.path.join(TMP, "site", "audio"); os.makedirs(ad, exist_ok=True)
for n in ("daily_2026-01-01.mp3", "daily_2026-10-15.mp3", "digest_2026-06-23.mp3", "notes.txt"):
    open(os.path.join(ad, n), "wb").write(b"x")
gone = P.prune_audio(ad, {"daily_2026-10-15.mp3"})
check("只删旧的 daily_*.mp3，六月的老音频和别的文件不碰",
      gone == ["daily_2026-01-01.mp3"] and sorted(os.listdir(ad)) == ["daily_2026-10-15.mp3", "digest_2026-06-23.mp3", "notes.txt"], gone)
os.remove(os.path.join(ad, "daily_2026-10-15.mp3"))

print("6. 端到端：旁白 → mp3 → 索引 / 订阅源 / digest 回填；缺素材跳过")
logs = []
check("没有 digest → 跳过", P.run("2026-10-15", log=logs.append) is None)
json.dump({"date": "2026-10-15", "headline": "今天的标题", "tldr": "速览一句。"},
          open(os.path.join(TMP, "data", "digest_2026-10-15.json"), "w", encoding="utf-8"), ensure_ascii=False)
json.dump({"stories": [{"title": "甲事件"}]}, open(os.path.join(TMP, "data", "video_2026-10-15.json"), "w", encoding="utf-8"), ensure_ascii=False)
check("没有旁白音频 → 跳过", P.run("2026-10-15", log=logs.append) is None)
if shutil.which("ffmpeg"):
    vdir = os.path.join(TMP, "output", "video", "2026-10-15"); os.makedirs(vdir)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                    "-ac", "2", os.path.join(vdir, "narration.mp3")], check=True)
    ep = P.run("2026-10-15", log=logs.append)
    mp3 = os.path.join(TMP, "site", "audio", "daily_2026-10-15.mp3")
    check("转成 mp3 并落到 site/audio，大小与时长登记", ep and os.path.isfile(mp3) and ep["bytes"] == os.path.getsize(mp3)
          and 2.5 < ep["duration_sec"] < 3.6, ep)
    feed = ET.parse(os.path.join(TMP, "site", "podcast.xml")).getroot()
    check("订阅源里有这一期", feed.find("channel/item/title").text == "今天的标题")
    dg = json.load(open(os.path.join(TMP, "data", "digest_2026-10-15.json"), encoding="utf-8"))
    check("digest 回填 podcast.audio / duration_hms（网页出播放器用）",
          dg["podcast"]["audio"] == "daily_2026-10-15.mp3" and dg["podcast"]["duration_hms"].startswith("00:00:0"))
    n2 = len(json.load(open(os.path.join(TMP, "data", P.INDEX_NAME), encoding="utf-8"))["episodes"])
    P.run("2026-10-15", log=logs.append)
    n3 = len(json.load(open(os.path.join(TMP, "data", P.INDEX_NAME), encoding="utf-8"))["episodes"])
    check("重跑同一天不产生重复期次", n2 == n3 == 1)
    cov = os.path.join(TMP, "site", P.COVER_NAME)
    check("用 ffmpeg 生成 1400×1400 封面", os.path.isfile(cov) and subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", cov],
        capture_output=True, text=True).stdout.strip() == "1400,1400")
    open(cov, "wb").write(b"custom")
    P.make_cover(cov)
    check("已有封面不覆盖（作者放了自己的图）", open(cov, "rb").read() == b"custom")
else:
    print("  - 没有 ffmpeg，跳过转码相关项")

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
