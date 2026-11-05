# -*- coding: utf-8 -*-
"""日播的视频 / 音频接进分发渠道：
  1. 网页：有 digest.youtube.url（或分镜表 video.youtube.url）就在播放器下嵌 youtube-nocookie（16:9、懒加载）+「在 YouTube 看」；
     草稿页、没视频的期次不出；中英两版都出；首页列表「▶ 有视频」标记。
  2. 邮件：发邮件时已有视频 / 音频才加「▶ 看视频 · 🎧 听音频」；音频链到网页播放器锚点，不直链 mp3。
  3. YouTube 缩略图：片头标题卡 → 1280×720 jpg → thumbnails().set（假执行器）；失败只警告；scope 不变。
  4. 播客源：<itunes:type>episodic</itunes:type>、<itunes:owner>（邮箱读 PODCAST_OWNER_EMAIL，没设就不写）；正式封面 1400×1400。
全部离线：不联网、不需要密钥、不调 ffmpeg（都打桩）。
"""

import os, sys, io, re, json, types, struct, tempfile, shutil
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_media_")
os.environ["DAILY_AI_DATA_DIR"] = os.path.join(TMP, "data")
os.environ["SITE_DIR"] = os.path.join(TMP, "site")
os.environ["VIDEO_OUTPUT_DIR"] = os.path.join(TMP, "output")
for k in ("DAILY_AI_DATA_DIR", "SITE_DIR", "VIDEO_OUTPUT_DIR"):
    os.makedirs(os.environ[k], exist_ok=True)
os.environ["YOUTUBE_CACHE_PATH"] = os.path.join(TMP, "yt_cache_test.json")
os.environ.pop("PODCAST_OWNER_EMAIL", None)
sys.modules.setdefault("resend", types.ModuleType("resend"))

import build_site as BS
import send_email as SE
import send_buttondown as SB
import publish_youtube as Y
Y.LONG_PER_WEEK = 0     # 这里测上传本身（缩略图、回写），横屏周限额在 test_video_workflow 里单测
import build_podcast_feed as P
import brand

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

BASE = json.load(io.open(os.path.join(_ROOT, "data", "digest_2026-10-15.json"), encoding="utf-8"))
BASE["status"] = "published"
BASE["podcast"] = {"audio": "daily_2026-10-15.mp3", "duration_sec": 691.0, "duration_hms": "00:11:31"}
URL = "https://youtu.be/dQw4w9WgXcQ"
SITE = "https://ai.example.com"
def dg(**kw):
    d = json.loads(json.dumps(BASE)); d.update(kw); return d

# ═══════════════════════════════════════════════════════════════════
print("1. 网页：YouTube 区块")
pg = BS.render_page(dg(youtube={"id": "dQw4w9WgXcQ", "url": URL, "privacy": "unlisted"}), "2026-10-15", "zh", site_base=SITE, has_other=True)
blk = pg[pg.find('<div class="yt">'):]
blk = blk[:blk.find("</div></div>") + 12] if '<div class="yt">' in pg else ""
check("有 youtube.url → 出区块", '<div class="yt">' in pg)
check("iframe 用 youtube-nocookie 嵌入、懒加载、允许全屏", 'src="https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"' in blk
      and 'loading="lazy"' in blk and "allowfullscreen" in blk, blk[:300])
check("纯文字链接「在 YouTube 看」指向原链接、新开页", f'href="{URL}" target="_blank" rel="noopener">在 YouTube 看' in blk)
check("16:9 响应式容器与样式都在页里", ".yt .yframe{" in pg and "aspect-ratio:16/9" in pg and ".yt .yt-link{" in pg)
check("区块紧跟播放器之后、专题之前", pg.index('id="player"') < pg.index('<div class="yt">') < pg.index('<section class="theme">'))
check("播放器带 #player 锚点（邮件「听音频」链过来）", '<div class="player" id="player">' in pg)
en = BS.render_page(dg(youtube={"url": URL}), "2026-10-15", "en", site_base=SITE, has_other=True)
check("英文页也出视频（英文文案），但仍不出中文播放器", '<div class="yt">' in en and "Watch on YouTube" in en and "在 YouTube 看" not in en
      and "<audio" not in en)
check("没有视频的期次不出区块", '<div class="yt">' not in BS.render_page(dg(), "2026-10-15", "zh", site_base=SITE))
check("草稿页不出区块", '<div class="yt">' not in BS.render_page(dg(youtube={"url": URL}, status="draft"), "2026-10-15", "zh", site_base=SITE))
check("非 http(s) 链接当没有", BS.youtube_url(dg(youtube={"url": "javascript:alert(1)"})) == "" and BS.youtube_url(dg(youtube="oops")) == "")
check("privacy=private 的视频读者看不了 → 不展示；unlisted 照常", BS.youtube_url(dg(youtube={"url": URL, "privacy": "private"})) == ""
      and BS.youtube_url(dg(youtube={"url": URL, "privacy": "unlisted"})) == URL)
odd = BS.render_page(dg(youtube={"url": "https://example.com/not-youtube"}), "2026-10-15", "zh")
check("认不出视频 id → 只给文字链接、不嵌 iframe", "<iframe" not in odd and 'href="https://example.com/not-youtube"' in odd)
check("视频 id 解析：youtu.be / watch?v= / 带参数；垃圾不放行",
      BS.youtube_id("https://youtu.be/abc_DEF-12") == "abc_DEF-12" and BS.youtube_id("https://www.youtube.com/watch?v=xyz987654&t=5") == "xyz987654"
      and BS.youtube_id('https://youtu.be/<script>') == "" and BS.youtube_id("") == "")
xss = BS.render_page(dg(youtube={"url": 'https://youtu.be/abc12345?x="><script>alert(1)</script>'}), "2026-10-15", "zh")
check("链接里的尖括号被转义", "<script>" not in xss.split("</style>")[-1])

print("1b. 兜底：digest 没回填时读分镜表 video.youtube.url")
json.dump({"date": "2026-10-15", "video": {"youtube": {"url": "https://youtu.be/fromVideo1"}}},
          io.open(os.path.join(TMP, "data", "video_2026-10-15.json"), "w", encoding="utf-8"))
check("digest 没有 youtube → 用分镜表的", BS.youtube_url(dg()) == "https://youtu.be/fromVideo1")
check("digest 有就优先 digest", BS.youtube_url(dg(youtube={"url": URL})) == URL)
check("周刊不去找分镜表", BS.youtube_url(dg(edition="weekly")) == "")
json.dump({"date": "2026-10-15", "video": {"youtube": {"url": "ftp://nope"}}}, io.open(os.path.join(TMP, "data", "video_2026-10-15.json"), "w", encoding="utf-8"))
check("分镜表里非 http(s) 也不放行", BS.youtube_url(dg()) == "")
os.remove(os.path.join(TMP, "data", "video_2026-10-15.json"))

print("1c. 首页列表「▶ 有视频」标记 + 归档清单字段")
E = {"date": "2026-10-15", "edition": "", "title": "t", "summary": "s", "path": "digests/digest_2026-10-15.html",
     "path_en": "digests/digest_2026-10-15.en.html", "audio": "audio/daily_2026-10-15.mp3", "youtube": URL}
idx = BS.render_index([E], "zh", other_exists=True)
check("有音频 + 有视频两个标记并排、同一样式", '<span class="au">🎧 有音频</span><span class="au">▶ 有视频</span>' in idx)
check("英文首页用英文标记", '<span class="au">▶ video</span>' in BS.render_index([E], "en", other_exists=True))
check("没视频就没标记", "有视频" not in BS.render_index([dict(E, youtube="")], "zh"))
check("旧清单条目（没有 youtube 字段）照常", "有视频" not in BS.render_index([{k: v for k, v in E.items() if k != "youtube"}], "zh"))
ent = BS.ingest(dg(youtube={"url": URL}))
check("ingest 把视频链接记进清单", ent["youtube"] == URL and ent["audio"] == "audio/daily_2026-10-15.mp3")
check("草稿不记视频链接（首页本来也不列草稿）", BS.ingest(dg(youtube={"url": URL}, status="draft"))["youtube"] == "")
check("没视频记空串", BS.ingest(dg())["youtube"] == "")

# ═══════════════════════════════════════════════════════════════════
print("2. 邮件：「▶ 看视频 · 🎧 听音频」")
plain = dg(); plain["podcast"] = {"audio": "", "duration_hms": ""}
m0 = SE.render_email(plain, SITE)
check("视频 / 音频都没有 → 这一行不出现", "看视频" not in m0 and "听音频" not in m0)
m1 = SE.render_email(dg(youtube={"url": URL}), SITE)
row = m1[m1.find("▶ 看视频") - 200:m1.find("🎧 听音频") + 60]
check("两个链接都在、用 · 隔开", f'href="{URL}"' in row and "▶ 看视频</a> &middot; <a" in row, row)
check("音频链到这期网页的播放器锚点，不直链 mp3", f'href="{SITE}/digests/digest_2026-10-15.html#player"' in m1 and "/audio/daily_" not in m1 and "收听单人口播" not in m1)
check("带时长", "🎧 听音频 · 00:11:31" in m1)
check("放在「阅读完整日报」按钮之后", m1.index("阅读完整日报") < m1.index("▶ 看视频"))
m2 = SE.render_email(dg(youtube={"url": URL}, podcast={"audio": ""}), SITE)
check("只有视频 → 只出看视频", "▶ 看视频" in m2 and "听音频" not in m2 and "&middot;" not in m2.split("阅读完整日报")[1][:400])
m3 = SE.render_email(dg(), SITE)
check("只有音频 → 只出听音频", "🎧 听音频" in m3 and "看视频" not in m3)
check("非 http(s) 的视频链接不放行", "看视频" not in SE.render_email(dg(youtube={"url": "javascript:alert(1)"}, podcast={"audio": ""}), SITE))
body = SB.email_body(dg(youtube={"url": URL}), SITE)
check("Buttondown 正文（同一渲染）也带这一行", "▶ 看视频" in body and "#player" in body)
src = io.open("scripts/send_email.py", encoding="utf-8").read()
check("代码注释写明：只在发邮件时已存在才加（视频比邮件晚十几分钟）", "只在发邮件时视频 / 音频已经存在" in src and "十几分钟" in src)

# ═══════════════════════════════════════════════════════════════════
print("3. YouTube 缩略图（假执行器）")
vdir = os.path.join(TMP, "output", "video", "2026-10-15"); os.makedirs(vdir, exist_ok=True)
intro = os.path.join(vdir, "intro.png"); io.open(intro, "wb").write(b"\x89PNG fake")
dst = os.path.join(vdir, Y.THUMB_NAME)
calls = []
def runner_ok(cmd, **kw):
    calls.append(cmd); io.open(cmd[-1], "wb").write(b"\xff\xd8 small jpg")
    return types.SimpleNamespace(returncode=0, stderr="")
check("scope 仍只有 youtube.upload（文档：它同时覆盖 thumbnails.set；加 scope 会让旧 token 刷新失败）",
      Y.SCOPES == ["https://www.googleapis.com/auth/youtube.upload"])
check("没有片头图 → 不调 ffmpeg、返回 None", Y.make_thumbnail(os.path.join(vdir, "nope.png"), dst, runner=runner_ok) is None and not calls)
check("没有 ffmpeg → 跳过", Y.make_thumbnail(intro, dst, runner=runner_ok, which=lambda x: None) is None and not calls)
got = Y.make_thumbnail(intro, dst, runner=runner_ok, which=lambda x: "/usr/bin/ffmpeg")
check("缩成 1280×720 jpg、质量 2、输出到成片目录", got == dst and len(calls) == 1 and "scale=1280:720:flags=lanczos" in calls[0]
      and calls[0][calls[0].index("-q:v") + 1] == "2" and calls[0][calls[0].index("-i") + 1] == intro and calls[0][-1] == dst, calls)
calls.clear()
def runner_fail(cmd, **kw):
    calls.append(cmd); return types.SimpleNamespace(returncode=1, stderr="boom")
err = io.StringIO(); saved = sys.stderr; sys.stderr = err
try: r = Y.make_thumbnail(intro, dst, runner=runner_fail, which=lambda x: "ffmpeg")
finally: sys.stderr = saved
check("ffmpeg 失败 → None + 警告，不抛", r is None and "缩略图" in err.getvalue())
calls.clear()
def runner_big_then_small(cmd, **kw):
    calls.append(cmd); q = cmd[cmd.index("-q:v") + 1]
    io.open(cmd[-1], "wb").write(b"x" * (Y.THUMB_MAX_BYTES + 1 if q == "2" else 100))
    return types.SimpleNamespace(returncode=0, stderr="")
r = Y.make_thumbnail(intro, dst, runner=runner_big_then_small, which=lambda x: "ffmpeg")
check("超 2 MB → 降质量重压一次", r == dst and [c[c.index("-q:v") + 1] for c in calls] == ["2", "5"])
def runner_always_big(cmd, **kw):
    io.open(cmd[-1], "wb").write(b"x" * (Y.THUMB_MAX_BYTES + 1)); return types.SimpleNamespace(returncode=0, stderr="")
err = io.StringIO(); sys.stderr = err
try: r = Y.make_thumbnail(intro, dst, runner=runner_always_big, which=lambda x: "ffmpeg")
finally: sys.stderr = saved
check("压不到 2 MB 以内 → 跳过", r is None and "2 MB" in err.getvalue())

class FakeYT:
    """假 YouTube 客户端：记录 videos().insert 与 thumbnails().set 的参数。"""
    def __init__(self, thumb_error=None):
        self.inserted = []; self.thumbs = []; self.thumb_error = thumb_error
    def videos(self):
        yt = self
        class V:
            def insert(self, **kw):
                yt.inserted.append(kw)
                class Req:
                    def next_chunk(self): return None, {"id": "vid123"}
                return Req()
        return V()
    def thumbnails(self):
        yt = self
        class T:
            def set(self, **kw):
                class Ex:
                    def execute(self_):
                        if yt.thumb_error: raise yt.thumb_error
                        yt.thumbs.append(kw); return {"ok": 1}
                return Ex()
        return T()
media = []
def media_factory(p, **kw): media.append((p, kw)); return ("media", p)
mp4 = os.path.join(vdir, "2026-10-15.mp4"); io.open(mp4, "wb").write(b"mp4")
io.open(dst, "wb").write(b"jpg")
yt = FakeYT()
vid = Y.upload(mp4, "t", "d", ["a"], thumb_jpg=dst, client=yt, media_factory=media_factory)
check("上传后用 jpg 调 thumbnails().set(videoId=…)", vid == "vid123" and yt.thumbs == [{"videoId": "vid123", "media_body": ("media", dst)}])
check("缩略图用 image/jpeg，成片用 video/mp4 可续传", [(p, kw.get("mimetype")) for p, kw in media] == [(mp4, "video/mp4"), (dst, "image/jpeg")]
      and media[0][1].get("resumable") is True)
yt2 = FakeYT(thumb_error=RuntimeError("insufficientPermissions"))
err = io.StringIO(); sys.stderr = err
try: vid2 = Y.upload(mp4, "t", "d", [], thumb_jpg=dst, client=yt2, media_factory=media_factory)
finally: sys.stderr = saved
check("缩略图失败只警告，上传结果照常返回", vid2 == "vid123" and "缩略图没设上" in err.getvalue() and "insufficientPermissions" in err.getvalue())
yt3 = FakeYT()
check("没有 jpg 就不碰 thumbnails", Y.upload(mp4, "t", "d", [], thumb_jpg=None, client=yt3, media_factory=media_factory) == "vid123" and yt3.thumbs == [])

print("3b. main()：片头图按成片目录找，上传后回写 digest / 分镜表")
json.dump({"date": "2026-10-15", "status": "published", "headline": "h"}, io.open(os.path.join(TMP, "data", "digest_2026-10-15.json"), "w", encoding="utf-8"))
vjson = os.path.join(TMP, "data", "video_2026-10-15.json")
json.dump({"date": "2026-10-15", "headline": "h", "shots": [], "stories": [], "video": {"file": mp4}}, io.open(vjson, "w", encoding="utf-8"))
seen = {}
_mk, _up, _hc = Y.make_thumbnail, Y.upload, Y.has_credentials
Y.has_credentials = lambda: True          # 凭证检查在 upload 之前；这里只测 main() 的拼装与回写，不测凭证
Y.make_thumbnail = lambda src, d, **kw: seen.update(src=src, dst=d) or "/tmp/fake.jpg"
Y.upload = lambda *a, **kw: seen.update(thumb=kw.get("thumb_jpg")) or "vid999"
out = io.StringIO(); so, argv = sys.stdout, sys.argv; sys.stdout, sys.argv = out, ["publish_youtube.py", vjson]
try: Y.main()
finally: sys.stdout, sys.argv = so, argv; Y.make_thumbnail, Y.upload, Y.has_credentials = _mk, _up, _hc
check("片头图 = 成片同目录的 intro.png，jpg 放旁边", seen.get("src") == os.path.join(vdir, "intro.png") and seen.get("dst") == dst)
check("jpg 传给 upload", seen.get("thumb") == "/tmp/fake.jpg")
dgj = json.load(io.open(os.path.join(TMP, "data", "digest_2026-10-15.json"), encoding="utf-8"))
vj = json.load(io.open(vjson, encoding="utf-8"))
check("digest.youtube 与 video.youtube 回写（网页 / 邮件读这里）", dgj["youtube"]["url"] == "https://youtu.be/vid999" and vj["video"]["youtube"]["id"] == "vid999")

# ═══════════════════════════════════════════════════════════════════
print("4. 播客源：itunes:type / itunes:owner / 封面")
import xml.etree.ElementTree as ET
ns = {"itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd"}
IDX = {"episodes": [{"date": "2026-10-15", "title": "A", "audio": "daily_2026-10-15.mp3", "bytes": 1, "duration_sec": 1}]}
ch = ET.fromstring(P.build_feed(IDX, "https://pod.example.com")).find("channel")
check("<itunes:type>episodic</itunes:type>", ch.find("itunes:type", ns) is not None and ch.find("itunes:type", ns).text == "episodic")
check("没设 PODCAST_OWNER_EMAIL → 不写 owner（Apple 要求 owner 必须带邮箱）", ch.find("itunes:owner", ns) is None)
os.environ["PODCAST_OWNER_EMAIL"] = " owner@example.com "
ch = ET.fromstring(P.build_feed(IDX, "https://pod.example.com")).find("channel")
own = ch.find("itunes:owner", ns)
check("设了 → owner 名字取品牌、邮箱取变量（去空白）", own is not None and own.find("itunes:name", ns).text == brand.BRAND_ZH
      and own.find("itunes:email", ns).text == "owner@example.com")
os.environ["PODCAST_OWNER_EMAIL"] = "a<b>&c"
check("邮箱里的特殊字符被转义，仍是合法 XML", ET.fromstring(P.build_feed(IDX, "https://pod.example.com")).find("channel/itunes:owner/itunes:email", ns).text == "a<b>&c")
os.environ.pop("PODCAST_OWNER_EMAIL", None)

def png_size(path):
    with io.open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24]) if head[:8] == b"\x89PNG\r\n\x1a\n" else None
cover = os.path.join(_ROOT, "site", P.COVER_NAME)
brand_cover = P.BRAND_COVER
check("site/podcast_cover.png 已提交、1400×1400 PNG", os.path.isfile(cover) and png_size(cover) == (1400, 1400), png_size(cover) if os.path.isfile(cover) else "missing")
check("与 assets/brand/podcast_cover_1400.png 同一张", os.path.isfile(brand_cover) and io.open(cover, "rb").read() == io.open(brand_cover, "rb").read())
check("build_brand_assets 负责出这张封面（文案取 brand.py）", "podcast_cover_1400.png" in io.open("scripts/build_brand_assets.py", encoding="utf-8").read()
      and all(x in io.open("scripts/build_brand_assets.py", encoding="utf-8").read() for x in ("def podcast_cover", "PRODUCT_ZH")))
tmp_cover = os.path.join(TMP, "site", "podcast_cover.png")
ran = []
check("缺封面时先拷正式封面，不调 ffmpeg", P.make_cover(tmp_cover, runner=lambda *a, **k: ran.append(a)) is True and not ran
      and io.open(tmp_cover, "rb").read() == io.open(brand_cover, "rb").read())
io.open(tmp_cover, "wb").write(b"custom")
P.make_cover(tmp_cover, runner=lambda *a, **k: ran.append(a))
check("已有封面不覆盖", io.open(tmp_cover, "rb").read() == b"custom" and not ran)

print("5. 工作流与文档")
WF = io.open(".github/workflows/news-video.yml", encoding="utf-8").read()
step7 = WF[WF.index("⑦"):WF.index("⑦") + 400]
check("⑦ 重建网页：播客或 YouTube 任一成功都跑（读 publish_youtube.py 写的 yt_ok）", "steps.podcast.outputs.podcast_ok == '1' || steps.yt.outputs.yt_ok == '1'" in step7)
check("提交 site/ 与部署也看 yt_ok；旧名 youtube_ok 不再出现", WF.count("steps.yt.outputs.yt_ok == '1'") >= 2 and 'steps.yt.outputs.yt_ok }}" = "1"' in WF
      and "youtube_ok" not in WF)
check("⑥ 把 PODCAST_OWNER_EMAIL（仓库变量）传给播客脚本", "PODCAST_OWNER_EMAIL: ${{ vars.PODCAST_OWNER_EMAIL }}" in WF)
guide = io.open("部署指南.md", encoding="utf-8").read()
check("部署指南：缩略图与 scope 说明、PODCAST_OWNER_EMAIL、网页 / 邮件入口", all(x in guide for x in ("缩略图", "PODCAST_OWNER_EMAIL", "youtube.upload", "看视频")))
plan = io.open("docs/进度与计划.md", encoding="utf-8").read()
check("进度文件记了这次接入", "youtube-nocookie" in plan and "缩略图" in plan)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
