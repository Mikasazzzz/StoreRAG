"""混合检索共享的查询规范化和技术词项分词。"""

import re
import unicodedata

import jieba


SPACE_PATTERN = re.compile(r"\s+")
TECH_TOKEN_PATTERN = re.compile(
    r"[a-z0-9]+(?:[._:/+-][a-z0-9]+)*"
)
TOKEN_SPLIT_PATTERN = re.compile(
    r"([a-z0-9]+(?:[._:/+-][a-z0-9]+)*)"
)
TOKEN_CONTENT_PATTERN = re.compile(
    r"[0-9a-z\u4e00-\u9fff]"
)

TOKENIZER_VERSION = "jieba-tech-v1"

GREETING_PATTERN = re.compile(
    r"^\s*(?:你好|您好|嗨|哈喽|在吗|hi|hello|hey|"
    r"谢谢|感谢|早上好|下午好|晚上好)"
    r"[\s，。！？,.!?]*$",
    re.IGNORECASE,
)

# 这些短追问只有在已有会话历史时才生效，避免把普通问题误判成追问。
FOLLOWUP_PATTERN = re.compile(
    r"^\s*(?:"
    r"啥|啥意思|什么意思|为什么|为啥|怎么|如何|"
    r"没懂|不懂|没看懂|不太理解|不理解|"
    r"继续|详细点|详细说说|展开说说|然后呢|还有呢|"
    r"哪个|哪一个|哪种|哪两种|"
    r"那.{0,12}呢|这.{0,12}呢|"
    r"[A-Za-z0-9\u4e00-\u9fff]{1,8}呢"
    r")\s*[，。！？,.!?]*\s*$",
    re.IGNORECASE,
)


def is_greeting(text: str) -> bool:
    """是否为明确的问候、感谢或寒暄。"""

    return bool(GREETING_PATTERN.match(text or ""))


def is_short_followup(text: str) -> bool:
    """是否为一个依赖上一轮上下文的短追问。"""

    return bool(FOLLOWUP_PATTERN.match(text or ""))



def normalize_query(query: str) -> str:
    """统一问题的全角字符、空白和查询首尾标点。"""

    normalized = unicodedata.normalize("NFKC", query)
    normalized = SPACE_PATTERN.sub(" ", normalized).strip()
    return normalized.strip(" \t\r\n，。！？；：,.!?;:")

# 正则表达式提取英文技术词 + jieba 中文分词
def tokenize_text(text: str) -> list[str]:
    """使用 jieba 分词，同时完整保留英文、数字和错误码词项。将文本拆分为 BM25 可以处理的词项

    技术词示例：
    HTTP_500、ERR_403、redis-py、v1.2.3。
    中文片段交给 jieba，英文技术词不会被拆成单字符。
    """

    normalized = unicodedata.normalize("NFKC", text).lower()
    tokens = []

    for segment in TOKEN_SPLIT_PATTERN.split(normalized):
        if not segment or not segment.strip():
            continue

        if TECH_TOKEN_PATTERN.fullmatch(segment):
            tokens.append(segment)
            continue

        for token in jieba.lcut(segment, cut_all=False):
            cleaned = token.strip()
            if cleaned and TOKEN_CONTENT_PATTERN.search(cleaned):
                tokens.append(cleaned)

    return tokens
