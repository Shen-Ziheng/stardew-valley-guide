"""Shared query preprocessing and domain expansion rules."""
import hashlib
import json
import os
import re
from pathlib import Path

from backend.app.config import EXPANSION_WEIGHT, ORIGINAL_WEIGHT

LEXICON = Path(os.environ.get("STARDEW_LEXICON_PATH", str(Path(__file__).resolve().parents[2] / "data" / "expansions.json")))

# Shared by both methods: grammatical question words should not retrieve villager
# dialogue just because it contains "I", "where", or "does". Entity and game terms stay.
QUESTION_STOPWORDS = frozenset("where what when which who whom whose why how can could would should do does did i me my you your we our please tell find need get take takes long".split())


def load_lexicon():
    raw = LEXICON.read_bytes()
    data = json.loads(raw)
    return data, hashlib.sha256(raw).hexdigest()


def expand_query(query: str, enabled: bool = True, *, lexicon=None) -> dict:
    normalized = " ".join(query.strip().split())
    raw_words = re.findall(r"[A-Za-z0-9]+(?:'[A-Za-z]+)?", normalized)
    retrieval_text = " ".join(word for word in raw_words if word.lower() not in QUESTION_STOPWORDS)
    tokens = set(re.findall(r"[a-z0-9]+", normalized.lower()))
    data, fingerprint = load_lexicon() if lexicon is None else lexicon
    added = []
    seen = set(tokens)
    if enabled:
        for rule in data["rules"]:
            if any(re.search(r"\b" + re.escape(term) + r"\b", normalized, re.I)
                   for term in rule["triggers"]):
                for term in rule["terms"]:
                    if term.lower() not in seen:
                        added.append({"term": term, "rule": rule["id"], "source": rule["source"]})
                        seen.add(term.lower())
                    if len(added) >= data["max_added_terms"]:
                        break
            if len(added) >= data["max_added_terms"]:
                break
    return {
        "original": query, "normalized": normalized, "retrieval_text": retrieval_text,
        "removed_question_terms": sorted({word.lower() for word in raw_words if word.lower() in QUESTION_STOPWORDS}),
        "preprocessing": "shared-question-stopwords-v1", "expanded_terms": added,
        "lexicon_version": data["version"],
        "lexicon_sha256": fingerprint,
        "original_weight": ORIGINAL_WEIGHT, "expansion_weight": EXPANSION_WEIGHT,
    }
