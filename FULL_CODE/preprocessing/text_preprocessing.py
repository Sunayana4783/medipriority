"""
text_preprocessing.py
=====================
Multilingual complaint text processing for HC-01.

Design rationale (from EDA):
  - 92% of complaints are Latin/Romanised (Hindi, Bengali, Telugu in Latin script)
  - 6% Devanagari, 1.6% mixed
  - Avg complaint length: 60 characters
  - Spelling errors, abbreviations, numbers mixed with text
  - Character n-gram TF-IDF (n=2..5) handles all of the above without
    requiring a multilingual tokeniser — it captures subword patterns
    across any script.

We build TWO vectorisers:
  1. word_tfidf  — word unigrams on lowercased, lightly normalised text
                   good for exact phrase matching (e.g. "chest pain")
  2. char_tfidf  — character n-grams (2–5)
                   robust to transliteration and spelling variants

Both are fitted on training data only and serialised with joblib.

Public API
----------
normalize_text(text: str) -> str
    Lowercase, collapse whitespace, light punctuation removal.
    Preserves non-ASCII (Devanagari, Bengali, etc.) intact.

build_tfidf_pipeline(texts, max_word=5000, max_char=10000)
    -> (word_vec, char_vec, X_word, X_char)
    Fits both vectorisers on `texts` and returns them + transformed matrices.

transform_text(texts, word_vec, char_vec) -> scipy.sparse matrix
    Applies fitted vectorisers to new texts and returns stacked features.

fit_and_save(train_texts, out_dir)
    Fits both vectorisers and saves to out_dir/word_tfidf.joblib and
    out_dir/char_tfidf.joblib.

load_vectorisers(model_dir) -> (word_vec, char_vec)
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Union

import joblib
import numpy as np
import scipy.sparse as sp
from sklearn.feature_extraction.text import TfidfVectorizer

# ── Constants ─────────────────────────────────────────────────────────────────
# How many text features to keep (balances expressiveness vs. memory)
MAX_WORD_FEATURES = 5_000
MAX_CHAR_FEATURES = 10_000
CHAR_NGRAM_RANGE  = (2, 5)
WORD_NGRAM_RANGE  = (1, 2)   # unigrams + bigrams

# Strings that signal an uninformative complaint
UNINFORMATIVE_EXACT = {
    "", "-", "--", ".", "..", "...", "?", "??", "???", "na", "nan",
    "opd", "same", "check", "xx", "....", "nil", "none", "no", "n/a",
}


# ── Text normalisation ────────────────────────────────────────────────────────
def normalize_text(text: str) -> str:
    """
    Light normalisation that preserves multilingual content.
    - Lowercase ASCII (non-ASCII preserved as-is for Devanagari etc.)
    - Collapse multiple whitespace to single space
    - Remove most punctuation but keep hyphens and slashes (clinical notation)
    - Strip leading/trailing whitespace
    """
    if not isinstance(text, str):
        return ""
    # Lowercase only ASCII characters (avoids corrupting non-ASCII scripts)
    result = "".join(c.lower() if c.isascii() else c for c in text)
    # Remove only ASCII punctuation/controls; every non-ASCII character is
    # KEPT so Indic scripts (including combining matras, which are not \w)
    # survive normalisation intact.
    keep_extra = " -/+%.,;:"
    result = "".join(
        c for c in result
        if (not c.isascii()) or c.isalnum() or c in keep_extra
    )
    # Collapse multiple spaces
    result = re.sub(r"\s+", " ", result).strip()
    return result


def is_uninformative(text: str) -> bool:
    """True when complaint carries no clinically usable information."""
    if not isinstance(text, str):
        return True
    return normalize_text(text).strip().lower() in UNINFORMATIVE_EXACT


# ── Vectoriser fitting ────────────────────────────────────────────────────────
def _make_word_vectoriser(max_features: int = MAX_WORD_FEATURES) -> TfidfVectorizer:
    return TfidfVectorizer(
        analyzer="word",
        ngram_range=WORD_NGRAM_RANGE,
        max_features=max_features,
        min_df=2,
        sublinear_tf=True,
        strip_accents=None,          # keep non-ASCII
        lowercase=False,             # we already lowercased ASCII above
        token_pattern=r"(?u)\b\S+\b",  # any non-space sequence (handles mixed scripts)
    )


def _make_char_vectoriser(max_features: int = MAX_CHAR_FEATURES) -> TfidfVectorizer:
    return TfidfVectorizer(
        analyzer="char_wb",          # character n-grams padded at word boundaries
        ngram_range=CHAR_NGRAM_RANGE,
        max_features=max_features,
        min_df=2,
        sublinear_tf=True,
        strip_accents=None,
        lowercase=False,
    )


def build_tfidf_pipeline(
    texts: list[str],
    max_word: int = MAX_WORD_FEATURES,
    max_char: int = MAX_CHAR_FEATURES,
) -> tuple[TfidfVectorizer, TfidfVectorizer, sp.csr_matrix]:
    """
    Fit both vectorisers on `texts` (already normalised).
    Returns (word_vec, char_vec, X_stacked).
    X_stacked is a sparse matrix: [word_features | char_features].
    """
    normed = [normalize_text(t) for t in texts]
    word_vec = _make_word_vectoriser(max_word)
    char_vec = _make_char_vectoriser(max_char)
    X_word = word_vec.fit_transform(normed)
    X_char = char_vec.fit_transform(normed)
    X = sp.hstack([X_word, X_char], format="csr")
    return word_vec, char_vec, X


def transform_text(
    texts: list[str],
    word_vec: TfidfVectorizer,
    char_vec: TfidfVectorizer,
) -> sp.csr_matrix:
    """Apply fitted vectorisers to new texts. Returns stacked sparse matrix."""
    normed = [normalize_text(t) for t in texts]
    X_word = word_vec.transform(normed)
    X_char = char_vec.transform(normed)
    return sp.hstack([X_word, X_char], format="csr")


# ── Save / load ───────────────────────────────────────────────────────────────
def fit_and_save(
    train_texts: list[str],
    out_dir: Union[str, Path],
    max_word: int = MAX_WORD_FEATURES,
    max_char: int = MAX_CHAR_FEATURES,
) -> tuple[TfidfVectorizer, TfidfVectorizer]:
    """Fit and serialise both vectorisers. Returns (word_vec, char_vec)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    word_vec, char_vec, _ = build_tfidf_pipeline(train_texts, max_word, max_char)
    joblib.dump(word_vec, out_dir / "word_tfidf.joblib")
    joblib.dump(char_vec, out_dir / "char_tfidf.joblib")
    print(f"  Saved word_tfidf.joblib ({word_vec.max_features} features)")
    print(f"  Saved char_tfidf.joblib ({char_vec.max_features} features)")
    return word_vec, char_vec


def load_vectorisers(model_dir: Union[str, Path]) -> tuple[TfidfVectorizer, TfidfVectorizer]:
    """Load previously saved vectorisers."""
    model_dir = Path(model_dir)
    word_vec = joblib.load(model_dir / "word_tfidf.joblib")
    char_vec = joblib.load(model_dir / "char_tfidf.joblib")
    return word_vec, char_vec


# ── Self-test ─────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    from pathlib import Path
    import pandas as pd

    root  = Path(__file__).resolve().parents[2]
    train = pd.read_csv(root / "data" / "intake_train.csv",
                        dtype=str, keep_default_na=False, encoding="utf-8")

    texts = train["chief_complaint"].tolist()
    print(f"Sample complaints:")
    for t in texts[:5]:
        print(f"  raw : {repr(t)}")
        print(f"  norm: {repr(normalize_text(t))}")
        print()

    print("Uninformative check on first 10:")
    for t in texts[:10]:
        print(f"  {is_uninformative(t):>5}  {repr(t[:60])}")

    print()
    print("Building TF-IDF pipeline on first 1000 rows...")
    word_vec, char_vec, X = build_tfidf_pipeline(texts[:1000], max_word=500, max_char=1000)
    print(f"  word features: {X.shape[1] - 1000} of 500 max")
    print(f"  char features (from stacked): {char_vec.vocabulary_.__len__()}")
    print(f"  X shape: {X.shape}")

    out_dir = root / "FULL_CODE" / "models"
    word_vec2, char_vec2 = fit_and_save(texts, out_dir)
    word_vec3, char_vec3 = load_vectorisers(out_dir)
    assert len(word_vec2.vocabulary_) == len(word_vec3.vocabulary_)
    print()
    print("All text_preprocessing tests passed.")
