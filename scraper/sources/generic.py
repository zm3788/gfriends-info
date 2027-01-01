"""通用日式档案页字段抽取。

很多日文档案站(avbase、av-wiki、javdatabase、minnano、javbus 等)用的是同一套标签:
``生年月日`` / ``誕生日``、``身長``、``スリーサイズ B88(C) W58 H86``、``出身地``。
与其给每个站写一套正则,不如写一个按标签定位的抽取器 —— 站点只负责"怎么找到这个人的页面"。

抽取原则: **宁可少抽,抽错更糟**。数值超出合理范围一律丢弃,标签找不到就不写该字段。
"""

from __future__ import annotations

import html as html_module
import re
from typing import Any

from scraper.sources.base import SourceResult

BLOCK_TAGS = re.compile(r"</?(?:br|p|div|li|tr|td|th|dt|dd|h[1-6]|table|section|article)\b[^>]*>", re.I)
TAGS = re.compile(r"<[^>]+>")
SCRIPT = re.compile(r"<(script|style)\b.*?</\1>", re.I | re.S)

BIRTH_LABEL = r"(?:生年月日|誕生日|出生年月日|生日|出生|Birthday|Born|Date\s*of\s*Birth)"
BIRTH_VALUE = re.compile(r"(\d{4})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})")
HEIGHT_LABEL = r"(?:身長|身高|身长|Height)"
HEIGHT_VALUE = re.compile(r"(\d{3})\s*(?:cm|センチ|公分|centimet(?:er|re)s?)?")
PLACE_LABEL = r"(?:出身地|出生地|出身|籍贯|籍貫|Birthplace|Born\s*in)"
CUP_VALUE = re.compile(r"[BＢ]\s*(\d{2,3})\s*[\(（]?\s*([A-K])\s*[\)）]?")
BUST_VALUE = re.compile(r"[BＢ]\s*(\d{2,3})")
WAIST_VALUE = re.compile(r"[WＷ]\s*(\d{2,3})")
HIP_VALUE = re.compile(r"[HＨ]\s*(\d{2,3})")
#: 中文站用"胸围/腰围/臀围/罩杯",日文站用"バスト/ウエスト/ヒップ",英文站用 Bust/Waist/Hips
BUST_LABEL = r"(?:胸圍|胸围|バスト|Bust)"
WAIST_LABEL = r"(?:腰圍|腰围|ウエスト|ウェスト|Waist)"
HIP_LABEL = r"(?:臀圍|臀围|ヒップ|Hips?)"
CUP_LABEL = r"(?:罩杯|カップ|Cup)"
THREE_VALUE = re.compile(r"(\d{2,3})\s*[-－/]\s*(\d{2,3})\s*[-－/]\s*(\d{2,3})")
CUP_ONLY = re.compile(r"([A-K])\s*カップ|カップ\s*([A-K])")
ALIAS_LABEL = r"(?:別名|别名|別名義|旧芸名|其他名|Aliases?)"

#: 合理范围,超出就当成抽错
LIMITS = {
    "height": (130, 190),
    "bust": (60, 120),
    "waist": (45, 100),
    "hip": (60, 120),
}


def to_text(html: str) -> str:
    """把 HTML 变成带换行的纯文本,保留标签之间的边界 —— 标签定位靠的就是这个换行。"""
    text = SCRIPT.sub(" ", html)
    text = BLOCK_TAGS.sub("\n", text)
    text = TAGS.sub(" ", text)
    text = html_module.unescape(text)
    text = text.replace("\u3000", " ").replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _near(text: str, label: str, width: int = 40) -> str:
    """取标签后面同一行的一小段;冒号、空格、全角空格都可能出现。"""
    match = re.search(label + r"[\s:：]{0,6}([^\n]{0,%d})" % width, text, re.IGNORECASE)
    return match.group(1) if match else ""


def _bounded(field: str, value: int) -> int | None:
    low, high = LIMITS[field]
    return value if low <= value <= high else None


def _birthday(snippet: str) -> str | None:
    match = BIRTH_VALUE.search(snippet)
    if not match:
        return None
    year, month, day = (int(part) for part in match.groups())
    if not (1900 < year < 2020) or not (1 <= month <= 12) or not (1 <= day <= 31):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def extract_profile(html: str, url: str | None = None) -> SourceResult | None:
    text = to_text(html)
    if not text:
        return None
    fields: dict[str, Any] = {}

    if birthday := _birthday(_near(text, BIRTH_LABEL, 30)):
        fields["birthday"] = birthday

    if height_text := _near(text, HEIGHT_LABEL, 12):
        if match := HEIGHT_VALUE.search(height_text):
            if height := _bounded("height", int(match.group(1))):
                fields["height"] = height

    place = _near(text, PLACE_LABEL, 24)
    if place and 1 < len(place) <= 20:
        candidate = re.split(r"[\s/|｜、]{1,}", place)[0].strip(" :：-－")
        if candidate and not re.search(r"\d{4}", candidate):
            fields["birthplace"] = candidate

    # 三围: 优先 B/W/H 标签式,再退回 88-58-86 连写式,最后才按中文/日文标签各取一个
    bust = WAIST = hip = None
    if match := CUP_VALUE.search(text):
        bust = _bounded("bust", int(match.group(1)))
        fields["cup"] = match.group(2)
    elif match := BUST_VALUE.search(text):
        bust = _bounded("bust", int(match.group(1)))
    if match := WAIST_VALUE.search(text):
        WAIST = _bounded("waist", int(match.group(1)))
    if match := HIP_VALUE.search(text):
        hip = _bounded("hip", int(match.group(1)))
    if not (bust and WAIST and hip):
        for match in THREE_VALUE.finditer(text):
            three = [_bounded(*pair) for pair in zip(("bust", "waist", "hip"), (int(part) for part in match.groups()))]
            if all(three):
                bust, WAIST, hip = three  # type: ignore[assignment]
                break
    if not bust:
        if match := re.search(BUST_LABEL + r"[\s:：]{0,6}(\d{2,3})", text, re.IGNORECASE):
            bust = _bounded("bust", int(match.group(1)))
    if not WAIST:
        if match := re.search(WAIST_LABEL + r"[\s:：]{0,6}(\d{2,3})", text, re.IGNORECASE):
            WAIST = _bounded("waist", int(match.group(1)))
    if not hip:
        if match := re.search(HIP_LABEL + r"[\s:：]{0,6}(\d{2,3})", text, re.IGNORECASE):
            hip = _bounded("hip", int(match.group(1)))
    for field_name, value in (("bust", bust), ("waist", WAIST), ("hip", hip)):
        if value:
            fields[field_name] = value
    if "cup" not in fields:
        if match := CUP_ONLY.search(text):
            fields["cup"] = match.group(1) or match.group(2)
        elif match := re.search(CUP_LABEL + r"[\s:：]{0,6}([A-K])", text, re.IGNORECASE):
            fields["cup"] = match.group(1)

    aliases: list[str] = []
    if alias_text := _near(text, ALIAS_LABEL, 60):
        for part in re.split(r"[,，、/／|｜]", alias_text):
            name = part.strip(" :：-－")
            if 1 < len(name) <= 20 and not re.search(r"\d{4}", name):
                aliases.append(name)

    if not fields:
        return None
    return SourceResult(fields=fields, aliases=aliases[:5], source_url=url)
