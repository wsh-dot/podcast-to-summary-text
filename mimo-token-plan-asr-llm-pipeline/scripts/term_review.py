"""Conservative, per-window terminology corrections. Never rewrite the ASR source file."""

import re
from collections import Counter
from functools import lru_cache

from evidence_checks import proofreading_issues


# Only distinctive spelling variants belong here. Ambiguous words are hints, not rules.
PROFILES = {
    "ai": {
        "OpenAI": ("open ai", "openai"),
        "ChatGPT": ("chat gpt", "chatgpt", "chat g p t"),
        "DeepSeek": ("deep seek", "deepseek"),
        "PyTorch": ("py torch", "pytorch"),
        "LangChain": ("lang chain", "langchain"),
        "Hugging Face": ("huggingface", "hugging face"),
        "TensorFlow": ("tensor flow", "tensorflow"),
        "LoRA": ("lo ra",),
        "检索增强生成": ("检索增墙生成", "检索增强生城"),
        "LLM": ("l l m", "llm"),
        "RAG": ("r a g",),
        "ASR": ("a s r", "asr"),
    },
    "software": {
        "GitHub": ("git hub", "github"),
        "GitLab": ("git lab", "gitlab"),
        "TypeScript": ("type script", "typescript"),
        "JavaScript": ("java script", "javascript"),
        "PostgreSQL": ("postgre sql", "postgresql"),
        "Kubernetes": ("kubernetes",),
        "Spring Boot": ("springboot", "spring boot"),
        "REST API": ("rest api",),
        "Node.js": ("node js", "nodejs", "node.js"),
        "Vue.js": ("vue js", "vuejs", "vue.js"),
        "FastAPI": ("fast api", "fastapi"),
        "MySQL": ("my sql", "mysql"),
    },
    "cost": {
        "工程量清单": ("工程量清丹", "工程量清单"),
        "综合单价": ("综合单架", "综合单价"),
        "消耗量定额": ("消耗量订额", "消耗量定额"),
        "措施项目费": ("措施项目废", "措施项木费"),
        "分部分项工程": ("分部份项工程",),
        "暂列金额": ("暂列金額", "暂列今额"),
        "暂估价": ("暂估架",),
        "规费": ("规废",),
        "招标控制价": ("招标控制架",),
        "工程造价": ("工程造架",),
        "工程计价": ("工程计架",),
        "定额子目": ("定额子幕", "定额字目"),
    },
}
COST_CONTEXT = re.compile(r"工程量|工程造[价架]|计价|造价|定额|施工|招标|投标|人材机|建安费")
AI_CONTEXT = re.compile(r"检索增强|向量库|向量检索|大语言模型|大模型|微调|\b(?:embedding|llm|retrieval)\b", re.I)
_PERSON_BEFORE = re.compile(r"(?:同事|嘉宾|经理|主持人|老师|同学|博士|女士|先生|我叫|我是|名叫|来自|邀请|采访|感谢|由|请|和|与|Mr\.?|Ms\.?|Dr\.?)\s*$", re.I)
_PERSON_AFTER = re.compile(r"\s*(?:是|说|表示|指出|认为|介绍|提到|负责|分享|谈到|老师|同学|博士|女士|先生|经理|今天|她|他|said\b|says\b|introduced\b|is our\b)", re.I)
_CLAUSE = re.compile(r"[，。！？；,!?;\n]")


def _ambiguous(target, left, right):
    if target not in {"LoRA", "RAG"}:
        return False
    if _PERSON_BEFORE.search(left) or (_PERSON_AFTER.match(right) and not re.match(
            r"\s*是(?:一种|常用|用于|基于|模型|大模型|低秩|检索)", right)):
        return True
    nearby = _CLAUSE.split(left[-28:])[-1] + " " + _CLAUSE.split(right[:28])[0]
    if target == "LoRA":
        return not re.search(r"微调|低秩|适配器|权重|训练|fine[- ]?tun|adapter", nearby, re.I)
    return not re.search(r"检索|召回|向量|知识库|大模型|retrieval|embedding", nearby, re.I)


PROTECTED = re.compile(
    r"(?P<protected>https?://[^\s，。！？；]+|[\w.+-]+@[\w.-]+\.\w+|"
    r"\x60\x60\x60[\s\S]*?\x60\x60\x60|\x60[^\x60\n]*\x60|(?:[A-Za-z]:\\|/)[^\s，。！？；]+)"
)


def _key(value):
    return re.sub(r"[ \t]+", " ", value).casefold()


def _mapping(terms):
    explicit = {}
    for line in terms.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not re.search(r"->|=>|→", line):
            continue  # Existing plain lists remain advisory for the proofreader.
        parts = [v.strip() for v in re.split(r"->|=>|→", line)]
        if len(parts) != 2 or any(not v or len(v) > 100 or re.search(r"[\[\]<>|]", v) for v in parts):
            raise ValueError("术语对照需每行一组：原词 -> 标准词")
        alias, name = parts
        key = _key(alias)
        if key in explicit and explicit[key] != name:
            raise ValueError("同一术语存在冲突映射，请统一后再运行。")
        if (re.fullmatch(r"[-+.\d%％]+", alias)
                or re.findall(r"\d+(?:\.\d+)?", alias) != re.findall(r"\d+(?:\.\d+)?", name)
                or proofreading_issues(name, alias)):
            raise ValueError("术语映射不得修改数字、单位、版本号或事实关系。")
        explicit[key] = name
    if any(_key(name) in explicit and explicit[_key(name)] != name for name in explicit.values()):
        raise ValueError("术语映射不允许循环或连续改写。")
    return explicit


@lru_cache(maxsize=24)
def _rules(terms, profile, cost_context, ai_context):
    names = {}
    if profile != "custom":
        for group, entries in PROFILES.items():
            if profile not in ("auto", group) or (group == "cost" and not cost_context and profile == "auto"):
                continue
            for name, aliases in entries.items():
                for alias in aliases:
                    names[_key(alias)] = (name, group)
    if profile in ("auto", "ai") and ai_context:
        names.update({"rag": ("RAG", "ai"), "lora": ("LoRA", "ai")})
    for key, name in _mapping(terms).items():
        names[key] = (name, "custom")
    if not names:
        return None, {}
    variants = [re.escape(v).replace(r"\ ", r"[ \t]+") for v in sorted(names, key=len, reverse=True)]
    pattern = re.compile(PROTECTED.pattern + r"|(?<![a-z0-9_])(?:" + "|".join(variants)
                         + r")(?![a-z0-9_])", re.IGNORECASE | re.ASCII)
    return pattern, names


def review_terms(blocks, terms="", profile="auto", *, review=None):
    if profile not in (*PROFILES, "auto", "custom", "off"):
        raise ValueError("未知术语词典")
    if profile == "off":
        return blocks, []
    _mapping(terms)
    corrected, audit = [], []
    for block in blocks:
        text = block["text"]
        pattern, names = _rules(terms, profile, bool(COST_CONTEXT.search(text)), bool(AI_CONTEXT.search(text)))
        changes = Counter()

        def replace(match):
            raw = match.group()
            if match["protected"]:
                return raw
            name, domain = names[_key(raw)]
            if raw != name:
                if _ambiguous(name, text[max(0, match.start()-28):match.start()], text[match.end():match.end()+28]):
                    if review is not None:
                        review.append({"window": block["window"], "stage": "terms", "action": "保留原词",
                                       "term": raw, "reason": "可能为人名或局部技术语境不足"})
                    return raw
                changes[(raw, name, domain)] += 1
            return name

        if pattern and not re.fullmatch(r"（(?:本窗口无有效语音|此窗口未返回可用转写)[^）]*）", text.strip()):
            text = pattern.sub(replace, text)
            if changes and proofreading_issues(text, block["text"]):
                if review is not None:
                    review.append({"window": block["window"], "stage": "terms", "action": "保留原文",
                                   "reason": "术语替换可能改变事实"})
                text = block["text"]
                changes.clear()
        corrected.append(dict(block, text=text))
        for (raw, target, domain), count in changes.items():
            audit.append({"window": block["window"], "before": raw, "after": target,
                          "profile": domain, "count": count})
    return corrected, audit
