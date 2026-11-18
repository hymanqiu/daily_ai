#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI 生成的示意画面：给积木垫底用的图片（默认）或短视频（实验）
══════════════════════════════════════════════════════════════════════════
找不到真实画面时，用模型生成一张**示意**画面垫在图表、数字、引语下面。它不是实拍，规矩写死在这里：

  · 只做氛围和示意（机房、芯片、实验室、城市、抽象的数据流……），不画具体的人、公司标志、产品界面、新闻现场
  · 画面里不许有字——字全部由积木用代码画，模型画的字是错字
  · 图表、数字、地图一律不用它生成
  · 画面右下角自动署「AI 生成示意」（footage.credit），分镜表里记 footage.ai = true；规范校验不把它算进实拍占比

风格前缀（STYLE）和审美手册一致：近黑底、金色点缀、低饱和、电影感。提示词 = 风格前缀 + 分镜表里写的主体（subject）。
主体里出现人名 / 公司名这类专有名词不拦（模型自己会处理），但 NEGATIVE 里明确要求不出现可辨认的人脸、标志和文字。

接口：OpenAI（沿用仓库已有的 OPENAI_API_KEY）。
  图片  POST /v1/images/generations，模型 FIN_GEN_IMAGE_MODEL（默认 gpt-image-2；2026-11-18 实测能用），1536×1024，渲染时裁成 16:9
  视频  实验，默认关（FIN_GEN_VIDEO=1 才用）：POST /v1/videos，模型 FIN_GEN_VIDEO_MODEL（默认 sora-2）。
        这一路写的时候读不到官方文档、没有实测过；调不通会退回图片，再不行就不垫画面。
缓存：同一段提示词只生成一次，文件名是提示词的哈希（output/finvideo/<slug>/footage/gen/<hash>.png|mp4），旁边的 .json 记提示词和模型。
没有密钥、接口报错、超时都不抛异常：返回 None，场景照旧用代码画的暗纹底。

用法：
  python scripts/gen_visual.py "数据中心的服务器机柜，俯拍" --out /tmp/x            # 生成一张看看
  python scripts/gen_visual.py "芯片晶圆特写" --kind video --out /tmp/x
分镜表里：  "footage": {"gen": {"subject": "数据中心的服务器机柜，俯拍"}}             # kind 默认 image
"""

import os
import sys
import json
import time
import base64
import hashlib
import argparse
import urllib.error
import urllib.request

API = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
IMAGE_MODEL = os.environ.get("FIN_GEN_IMAGE_MODEL", "gpt-image-2")
IMAGE_SIZE = "1536x1024"
IMAGE_QUALITY = os.environ.get("FIN_GEN_IMAGE_QUALITY", "medium")
VIDEO_MODEL = os.environ.get("FIN_GEN_VIDEO_MODEL", "sora-2")
VIDEO_SIZE = "1280x720"
VIDEO_SEC = "8"
VIDEO_WAIT = 600           # 视频最多等这么多秒
CREDIT = "AI 生成示意"
SUBJECT_MAX = 120          # 主体描述的字数上限（写长了就是在让模型编内容）

STYLE = ("Cinematic establishing shot for a serious finance / technology documentary. Near-black background, deep shadows, "
         "restrained warm gold accent light, low saturation, shallow depth of field, soft film grain, wide 16:9 composition "
         "with calm negative space in the center for overlaid charts.")
NEGATIVE = ("No text, no letters, no numbers, no captions, no watermarks, no logos, no brand marks, no user interfaces, no charts or graphs, "
            "no maps, no recognizable people or faces, no real persons, no news-event reenactment.")


def enabled():
    return bool(os.environ.get("OPENAI_API_KEY")) and os.environ.get("FIN_GEN_VISUALS", "1") != "0"


def video_enabled():
    return os.environ.get("FIN_GEN_VIDEO", "0") == "1"


def build_prompt(subject, kind="image"):
    subject = " ".join(str(subject or "").split())
    if not subject:
        raise ValueError("gen.subject 不能为空")
    if len(subject) > SUBJECT_MAX:
        raise ValueError(f"gen.subject 太长（{len(subject)} 字 > {SUBJECT_MAX}）：只写画面主体，不写情节")
    motion = " Slow, steady camera push-in; no cuts, no shake, no flashes." if kind == "video" else ""
    return f"{STYLE}{motion} Subject: {subject}. {NEGATIVE}"


def cache_key(prompt, kind, model):
    return hashlib.sha256(f"{kind}|{model}|{prompt}".encode("utf-8")).hexdigest()[:16]


def _request(url, body=None, raw=False, timeout=180, opener=urllib.request.urlopen):
    headers = {"Authorization": f"Bearer {os.environ.get('OPENAI_API_KEY', '')}"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    with opener(urllib.request.Request(url, data=data, headers=headers), timeout=timeout) as r:
        payload = r.read()
    return payload if raw else json.loads(payload.decode("utf-8"))


def gen_image(prompt, out_path, request=_request):
    res = request(f"{API}/images/generations", {"model": IMAGE_MODEL, "prompt": prompt, "size": IMAGE_SIZE, "quality": IMAGE_QUALITY, "n": 1})
    item = (res.get("data") or [{}])[0]
    if item.get("b64_json"):
        blob = base64.b64decode(item["b64_json"])
    elif item.get("url"):
        blob = request(item["url"], raw=True)
    else:
        raise RuntimeError("接口没有返回图片")
    if len(blob) < 1024:
        raise RuntimeError("返回的图片太小，不像是图片")
    with open(out_path, "wb") as f:
        f.write(blob)
    return out_path


def gen_video(prompt, out_path, request=_request, sleep=time.sleep, wait=VIDEO_WAIT):
    """实验：没有对着官方文档核过，也没实测。任何一步不对就抛异常，由 generate() 退回图片。"""
    job = request(f"{API}/videos", {"model": VIDEO_MODEL, "prompt": prompt, "size": VIDEO_SIZE, "seconds": VIDEO_SEC})
    vid, waited = job.get("id"), 0
    if not vid:
        raise RuntimeError("视频接口没有返回任务编号")
    while job.get("status") not in ("completed", "succeeded"):
        if job.get("status") in ("failed", "cancelled", "canceled") or waited >= wait:
            raise RuntimeError(f"视频没生成出来（状态 {job.get('status')}，等了 {waited} 秒）")
        sleep(10)
        waited += 10
        job = request(f"{API}/videos/{vid}")
    blob = request(f"{API}/videos/{vid}/content", raw=True, timeout=300)
    if len(blob) < 10240:
        raise RuntimeError("返回的视频太小，不像是视频")
    with open(out_path, "wb") as f:
        f.write(blob)
    return out_path


def generate(subject, out_dir, kind="image", log=print, request=_request, sleep=time.sleep):
    """主体描述 → 生成（或取缓存）→ {"file": 绝对路径, "kind": "image"|"video", "prompt", "model", "cached"}；用不了返回 None。"""
    if kind == "video" and not video_enabled():
        kind = "image"
    prompt = build_prompt(subject, kind)          # 写法不对（空 / 太长）直接抛：这是分镜表的错，不是接口的错
    os.makedirs(out_dir, exist_ok=True)
    for k in ([kind, "image"] if kind == "video" else [kind]):
        p = prompt if k == kind else build_prompt(subject, k)
        model = VIDEO_MODEL if k == "video" else IMAGE_MODEL
        path = os.path.join(out_dir, cache_key(p, k, model) + (".mp4" if k == "video" else ".png"))
        if os.path.exists(path) and os.path.getsize(path) > 1024:
            return {"file": path, "kind": k, "prompt": p, "model": model, "cached": True}
        if not enabled():
            continue
        try:
            (gen_video(p, path, request, sleep) if k == "video" else gen_image(p, path, request))
        except (urllib.error.URLError, RuntimeError, ValueError, KeyError, OSError, TimeoutError) as e:
            detail = ""
            if isinstance(e, urllib.error.HTTPError):
                try:
                    detail = " " + e.read().decode("utf-8", "replace")[:200]
                except Exception:  # noqa: BLE001
                    pass
            log(f"  [AI 画面] {('视频' if k == 'video' else '图片')}没生成出来（{str(e)[:120]}{detail}）")
            if os.path.exists(path):
                os.remove(path)
            continue
        with open(os.path.splitext(path)[0] + ".json", "w", encoding="utf-8") as f:
            json.dump({"subject": subject, "prompt": p, "model": model, "kind": k,
                       "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, f, ensure_ascii=False, indent=1)
        log(f"  [AI 画面] {('视频' if k == 'video' else '图片')} ✓ {os.path.basename(path)} · {subject[:40]}")
        return {"file": path, "kind": k, "prompt": p, "model": model, "cached": False}
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="AI 生成的示意画面")
    ap.add_argument("subject", help="画面主体（只写看得见的东西）")
    ap.add_argument("--kind", choices=["image", "video"], default="image")
    ap.add_argument("--out", required=True, help="输出目录")
    a = ap.parse_args(argv)
    if not enabled():
        print("没有 OPENAI_API_KEY（或 FIN_GEN_VISUALS=0）：只会用缓存", file=sys.stderr)
    r = generate(a.subject, a.out, a.kind)
    print(json.dumps(r, ensure_ascii=False, indent=1) if r else "没有生成出来")
    return 0 if r else 1


if __name__ == "__main__":
    sys.exit(main())
