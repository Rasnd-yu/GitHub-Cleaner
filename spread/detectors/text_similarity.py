"""README similarity for typo squatting: normalized Levenshtein ratio (rapidfuzz) after removing code, URLs, HTML,
images and special characters."""

import re

from rapidfuzz import fuzz


def preprocess(text: str) -> str:
    if not text:
        return ''
    text = re.sub(r'```[\s\S]*?```', '', text)
    text = re.sub(r'`[^`]*`', '', text)
    text = re.sub(r'https?://\S+', '', text)
    text = re.sub(r'<[^>]+>', '', text)
    text = re.sub(r'!\[.*?\]\(.*?\)', '', text)
    text = re.sub(r'[^\w\s\u4e00-\u9fff\.\,\!\?\-]', ' ', text)
    return re.sub(r'\s+', ' ', text.lower()).strip()


def similarity(text1: str, text2: str) -> float:
    a, b = preprocess(text1), preprocess(text2)
    if not a or not b:
        return 0.0
    return fuzz.ratio(a, b) / 100.0
