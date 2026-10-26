#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地编辑台 · 把改过的中文译成英文（scripts/admin.py 的「翻译成英文」按钮背后）
══════════════════════════════════════════════════════════════════════════
你在编辑台改了中文，对应的英文不会自己变。这里把「中文改了、英文还没动」的那几处交给模型翻译，
结果只是**填进英文输入框**（算作你的改动，存在本机）——你切到 English 看过、改过，再推送。
它不会自己推送，也不会动你已经手改过的英文。

- 翻译规则与每天自动出刊用的是同一份：prompts/translate-digest.md 的「翻译铁律」
  （只翻译不增删事实、专有名词保持原样、保留 hl / hl-d / term 三种行内高亮标签）。
- 模型会同时拿到「原来的中文」和「原来的英文」：中文只改了几个字时，英文也只跟着改那几个字，
  不会整段重写成另一种说法。
- 用的是本机的 OpenAI 密钥：环境变量 OPENAI_API_KEY，没有就读仓库根目录的 .env（已被 git 忽略）。
  模型取 OPENAI_MODEL，没设就和 generate_brief.py 的默认值一致。密钥只交给 OpenAI 的客户端，
  不进日志、不回给页面。
"""

import os
import re
import sys
import json
import usage_log  # 用量记账（token / 配音 / 邮件），见 usage_log.py

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import desk_issues as DI  # noqa: E402

DEFAULT_MODEL = "gpt-6.1-sol"       # 与 generate_brief.py 的默认值一致
TIMEOUT = 90
MAX_OUTPUT_TOKENS = 8000
TAKE_KEY = "my_take.en"


def env_file():
    return os.environ.get("DESK_ENV_FILE") or os.path.join(ROOT, ".env")


def read_env_file(path=None):
    """读 .env 里的 KEY=VALUE（忽略注释与空行，去掉两头的引号）。读不到返回 {}。"""
    out = {}
    try:
        with open(path or env_file(), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip().removeprefix("export ").strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return out


def settings():
    """(密钥, 模型)。环境变量优先，其次 .env。"""
    env = read_env_file()
    key = (os.environ.get("OPENAI_API_KEY") or env.get("OPENAI_API_KEY") or "").strip()
    model = (os.environ.get("OPENAI_MODEL") or env.get("OPENAI_MODEL") or DEFAULT_MODEL).strip()
    return key, model


def ready():
    return bool(settings()[0])


def en_path(path):
    """中文字段对应的英文字段路径。"""
    return "watchlist_en." + path.split(".")[1] if path.startswith("watchlist.") else path + "_en"


def jobs(base, draft):
    """要翻译的地方：中文改了、对应的英文没改。返回 {英文路径: {"where","zh","old_zh","old_en"}}。

    与 desk_issues.stale_english 数的是同一批（那边只数个数）。已经被删掉的条目、你手改过的英文、
    这一期根本没有英文版的位置（比如观察清单没有对应的英文行），都不在里面。
    """
    draft = draft if isinstance(draft, dict) else {}
    sets = draft.get("set") or {}
    removed = sorted(draft.get("remove") or {})
    out = {}
    for path, e in sets.items():
        if path.endswith("_en") or path.startswith("watchlist_en.") or DI._under(path, removed):
            continue
        ep = en_path(path)
        if not DI._matches(ep, DI.SET_PATTERNS) or ep in sets:
            continue
        try:
            old_en = DI.get_field(base, ep)
            old_zh = DI.get_field(base, path)
        except DI.DeskError:
            continue
        if not old_en or not e.get("after"):
            continue                      # 原来就没有英文（或中文被清空了）：不凭空造一段
        out[ep] = {"where": DI.where(base, path), "zh": e["after"], "old_zh": old_zh, "old_en": old_en}
    take, cur = draft.get("take"), DI._take_state(base)
    if take and take.get("zh") and take["zh"] != cur["zh"] and take.get("en") and take["en"] == cur["en"]:
        out[TAKE_KEY] = {"where": "我的判断（作者署名的第一人称观点，保持第一人称）",
                         "zh": take["zh"], "old_zh": cur["zh"], "old_en": cur["en"]}
    return out


def clears(base, draft):
    """中文被清空、英文还留着的字段：英文跟着清空就行，不用问模型。返回 {英文路径: ""}。"""
    draft = draft if isinstance(draft, dict) else {}
    sets = draft.get("set") or {}
    removed = sorted(draft.get("remove") or {})
    out = {}
    for path, e in sets.items():
        if path.endswith("_en") or path.startswith("watchlist_en.") or DI._under(path, removed) or e.get("after"):
            continue
        ep = en_path(path)
        if not DI._matches(ep, DI.SET_PATTERNS) or ep in sets:
            continue
        try:
            if DI.get_field(base, ep):
                out[ep] = ""
        except DI.DeskError:
            pass
    return out


def _mostly_chinese(text):
    """译文里汉字占了三成以上 = 模型没翻（个别中文专名夹在英文里不算）。"""
    chars = [c for c in text if not c.isspace()]
    return bool(chars) and sum("\u4e00" <= c <= "\u9fff" for c in chars) / len(chars) > 0.3


def _rules():
    """prompts/translate-digest.md 里「一、翻译铁律」那一节（与每日出刊同源）。"""
    try:
        with open(os.path.join(ROOT, "prompts", "translate-digest.md"), encoding="utf-8") as f:
            text = f.read()
        m = re.search(r"## 一、.*?(?=\n## 二、)", text, re.S)
        return m.group(0).strip() if m else ""
    except OSError:
        return ""


def build_prompt(todo):
    payload = {k: {"field": v["where"], "old_zh": v["old_zh"], "old_en": v["old_en"], "zh": v["zh"]} for k, v in todo.items()}
    return (
        "你在维护一份中英双语的 AI 日报。作者刚改了下面这些字段的中文，请把对应的英文更新成与新中文一致。\n\n"
        f"{_rules()}\n\n"
        "## 这次任务的额外要求\n"
        "- 每个条目给了 old_zh（原中文）、old_en（原英文）、zh（作者改后的中文）。输出 zh 的英文。\n"
        "- **只改中文里变了的地方**：中文没变的部分，英文沿用 old_en 的措辞，不要整段换一种说法重写。\n"
        "- zh 里有的行内标签（<span class='hl'> / <span class='hl-d'> / <span class='term'>）照样保留；zh 里没有的不要加。\n"
        "- field 只是告诉你这是哪个位置，不要翻译它、不要输出它。\n\n"
        "**只返回一个 JSON 对象**：键与输入完全相同，值是对应的英文字符串。不要任何 JSON 以外的文字或 markdown 围栏。\n\n"
        f"{json.dumps(payload, ensure_ascii=False, indent=1)}"
    )


def _call_openai(prompt, key, model):
    from openai import OpenAI
    client = OpenAI(api_key=key, timeout=TIMEOUT, max_retries=1)
    resp = client.responses.create(model=model, input=prompt, max_output_tokens=MAX_OUTPUT_TOKENS)
    usage_log.llm(resp, label="desk-translate", model=model)
    return (resp.output_text or "").strip()


def parse_reply(text, todo):
    """从模型输出里取出译文：只认我们问过的键、非空字符串、不超长。返回 (译文, 没译出来的位置)。"""
    t = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.M).strip()
    m = re.search(r"\{.*\}", t, re.S)
    try:
        data = json.loads(m.group(0)) if m else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise DI.DeskError("模型的回复不是预期的格式，没有改动任何英文。再点一次试试。")
    done, missed = {}, []
    for k, job in todo.items():
        v = data.get(k)
        v = v.strip() if isinstance(v, str) else ""
        if v and len(v) <= DI.MAX_FIELD_CHARS and not _mostly_chinese(v):
            done[k] = v
        else:
            missed.append(job["where"])          # 空的、超长的、还是一串中文的：不采用
    return done, missed


def translate(base, draft, call=None):
    """翻译草稿里「中文改了、英文没改」的地方。返回 {"set": {英文路径: 译文}, "take_en": 译文或 None,
    "count": 几处, "missed": [没译出来的位置]}。没有可翻译的 → count 0。失败抛 DeskError。"""
    todo, emptied = jobs(base, draft), clears(base, draft)
    if not todo:
        return {"set": emptied, "take_en": None, "count": len(emptied), "missed": []}
    key, model = settings()
    if not key and call is None:
        raise DI.DeskError("没找到 OpenAI 密钥：在仓库根目录的 .env 里写一行 OPENAI_API_KEY=…（这个文件不会被提交）。")
    try:
        text = (call or _call_openai)(build_prompt(todo), key, model)
    except DI.DeskError:
        raise
    except ImportError:
        raise DI.DeskError("本机没装 openai 这个包：pip install openai") from None
    except Exception as e:  # noqa: BLE001  网络 / 限流 / 模型名不对——把原因说出来，但别把密钥带出去
        msg = str(e).replace(key, "***") if key else str(e)
        raise DI.DeskError(f"翻译请求失败（模型 {model}）：{msg[:300]}") from None
    done, missed = parse_reply(text, todo)
    take_en = done.pop(TAKE_KEY, None)
    done.update(emptied)
    return {"set": done, "take_en": take_en, "count": len(done) + (1 if take_en else 0), "missed": missed}
