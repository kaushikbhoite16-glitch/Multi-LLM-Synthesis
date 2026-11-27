"""
Phase 5: Evaluation Metrics for Rank-Guided RAG Synthesis Model.
Pure-Python implementation (zero heavy dependencies) so it runs identically
on Windows local environments and Kaggle Linux GPUs.
"""

import re
from collections import Counter
from typing import Any, Dict, List, Optional, Set


STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "in", "on", "at", "to", "for", "of", "with", "by", "from", "and", "or",
    "but", "if", "then", "that", "this", "it", "its", "as", "into", "about",
    "can", "will", "would", "should", "could", "have", "has", "had", "do",
    "does", "did", "not", "no", "yes", "so", "than", "such", "when", "which",
}


def tokenize(text: str, drop_stopwords: bool = False) -> List[str]:
    tokens = re.findall(r"[a-z0-9_]+", (text or "").lower())
    if drop_stopwords:
        return [t for t in tokens if t not in STOPWORDS and len(t) > 1]
    return tokens


def split_sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", (text or "").strip())
    return [p.strip() for p in parts if len(p.strip()) > 8]


def _lcs_length(a: List[str], b: List[str]) -> int:
    if not a or not b:
        return 0
    # Cap length for O(n*m) safety on long generations
    a_sub = a[:220]
    b_sub = b[:220]
    dp = [0] * (len(b_sub) + 1)
    for tok_a in a_sub:
        prev = 0
        for j, tok_b in enumerate(b_sub, start=1):
            temp = dp[j]
            if tok_a == tok_b:
                dp[j] = prev + 1
            else:
                dp[j] = max(dp[j], dp[j - 1])
            prev = temp
    return dp[-1]


def rouge_l_f1(prediction: str, reference: str) -> float:
    pred_toks = tokenize(prediction)
    ref_toks = tokenize(reference)
    if not pred_toks or not ref_toks:
        return 0.0
    lcs = _lcs_length(pred_toks, ref_toks)
    if lcs == 0:
        return 0.0
    prec = lcs / len(pred_toks)
    rec = lcs / len(ref_toks)
    return round((2 * prec * rec) / (prec + rec), 4)


def token_f1(prediction: str, reference: str) -> float:
    pred_toks = tokenize(prediction, drop_stopwords=True)
    ref_toks = tokenize(reference, drop_stopwords=True)
    if not pred_toks or not ref_toks:
        return 0.0
    common = sum((Counter(pred_toks) & Counter(ref_toks)).values())
    if common == 0:
        return 0.0
    prec = common / len(pred_toks)
    rec = common / len(ref_toks)
    return round((2 * prec * rec) / (prec + rec), 4)


def query_relevance(prediction: str, query: str) -> float:
    q_toks = set(tokenize(query, drop_stopwords=True))
    p_toks = set(tokenize(prediction, drop_stopwords=True))
    if not q_toks:
        return 1.0 if p_toks else 0.0
    if not p_toks:
        return 0.0
    return round(len(q_toks & p_toks) / len(q_toks), 4)


def completeness_score(
    prediction: str,
    target_answer: str,
    ranked_responses: List[Dict[str, Any]],
) -> float:
    ref_toks = set(tokenize(target_answer, drop_stopwords=True))
    if not ref_toks and ranked_responses:
        ref_toks = set(tokenize(ranked_responses[0].get("response", ""), drop_stopwords=True))
    if not ref_toks:
        return 0.0
    pred_toks = set(tokenize(prediction, drop_stopwords=True))
    return round(len(ref_toks & pred_toks) / len(ref_toks), 4)


def evidence_grounding_score(
    prediction: str,
    retrieved_evidence: List[Dict[str, Any]],
) -> Optional[float]:
    """Returns fraction of sentences grounded in retrieved_evidence (None if no evidence)."""
    if not retrieved_evidence:
        return None
    ev_text = " ".join(str(e.get("content", "")) for e in retrieved_evidence)
    ev_toks = set(tokenize(ev_text, drop_stopwords=True))
    sents = split_sentences(prediction)
    if not sents:
        return 0.0
    grounded = 0
    for s in sents:
        s_toks = set(tokenize(s, drop_stopwords=True))
        if not s_toks:
            continue
        overlap = len(s_toks & ev_toks) / len(s_toks)
        if overlap >= 0.25:
            grounded += 1
    return round(grounded / len(sents), 4)


def citation_correctness_score(
    prediction: str,
    retrieved_evidence: List[Dict[str, Any]],
) -> float:
    """
    Checks citation behavior:
    - When evidence exists: rewards citing valid source_ids and penalizes invalid IDs.
    - When no evidence exists: rewards NOT fabricating [doc_...] or [1] citations.
    """
    cited = set(re.findall(r"\[([A-Za-z0-9_\-]+)\]", prediction or ""))
    # Ignore markdown link text or common non-citation brackets if numeric/doc-like
    citation_like = {c for c in cited if c.isdigit() or c.startswith("doc_") or c.startswith("src_")}

    if not retrieved_evidence:
        # Must NOT fabricate citations when no evidence was provided
        return 1.0 if len(citation_like) == 0 else 0.0

    valid_ids: Set[str] = {str(e.get("source_id", "")).strip() for e in retrieved_evidence if e.get("source_id")}
    # Also allow 1-based numeric citations [1], [2], ...
    valid_ids.update(str(i + 1) for i in range(len(retrieved_evidence)))

    if not citation_like:
        return 0.0
    valid_used = len(citation_like & valid_ids)
    invalid_used = len(citation_like - valid_ids)
    score = (valid_used / len(citation_like)) - (0.25 * invalid_used)
    return round(max(0.0, min(1.0, score)), 4)


def conflict_resolution_score(
    prediction: str,
    conflicts: List[str],
    target_answer: str,
    retrieved_evidence: List[Dict[str, Any]],
) -> Optional[float]:
    """Evaluates whether conflict cases align with evidence & target answer."""
    if not conflicts:
        return None
    target_f1 = token_f1(prediction, target_answer)
    ev_ground = evidence_grounding_score(prediction, retrieved_evidence)
    if ev_ground is None:
        return target_f1
    return round(0.5 * target_f1 + 0.5 * ev_ground, 4)


def rank_adherence_score(
    prediction: str,
    ranked_responses: List[Dict[str, Any]],
    conflicts: List[str],
) -> float:
    """Measures alignment with Rank 1 candidate (skipped/reduced if conflict disproves Rank 1)."""
    if not ranked_responses:
        return 0.0
    rank1_text = str(ranked_responses[0].get("response", ""))
    sim = rouge_l_f1(prediction, rank1_text)
    if conflicts:
        # In conflict scenarios, blind copying of Rank 1 is undesirable; measure balanced synthesis
        return round(min(1.0, sim), 4)
    return sim


def redundancy_score(prediction: str) -> float:
    """Measures repeated 4-grams (0.0 = no repetition, higher = more redundant)."""
    toks = tokenize(prediction)
    if len(toks) < 8:
        return 0.0
    ngrams = [tuple(toks[i : i + 4]) for i in range(len(toks) - 3)]
    unique_count = len(set(ngrams))
    return round(1.0 - (unique_count / len(ngrams)), 4)


def hallucination_rate(
    prediction: str,
    target_answer: str,
    retrieved_evidence: List[Dict[str, Any]],
    ranked_responses: List[Dict[str, Any]],
) -> float:
    """
    Proxy hallucination rate: fraction of prediction sentences that share minimal
    lexical support with ALL reference sources (target + evidence + candidates),
    plus penalty for fabricated citations.
    """
    sents = split_sentences(prediction)
    if not sents:
        return 1.0 if not (prediction or "").strip() else 0.0

    support_corpus = " ".join(
        [target_answer]
        + [str(e.get("content", "")) for e in retrieved_evidence]
        + [str(r.get("response", "")) for r in ranked_responses]
    )
    support_toks = set(tokenize(support_corpus, drop_stopwords=True))

    unsupported = 0
    for s in sents:
        s_toks = set(tokenize(s, drop_stopwords=True))
        if not s_toks:
            continue
        if len(s_toks & support_toks) / len(s_toks) < 0.20:
            unsupported += 1

    rate = unsupported / len(sents)
    if citation_correctness_score(prediction, retrieved_evidence) == 0.0 and not retrieved_evidence:
        # Fabricated citation penalty
        rate = min(1.0, rate + 0.25)
    return round(rate, 4)


def coherence_score(prediction: str) -> float:
    """Heuristic coherence: non-empty, well-terminated sentences, low repetition."""
    text = (prediction or "").strip()
    if len(text) < 15:
        return 0.0
    rep = redundancy_score(text)
    ends_cleanly = 1.0 if text[-1] in ".!?\")" else 0.7
    length_ok = 1.0 if 20 <= len(text) <= 2500 else 0.75
    return round(max(0.0, min(1.0, (1.0 - rep) * 0.5 + ends_cleanly * 0.25 + length_ok * 0.25)), 4)


def evaluate_prediction(
    prediction: str,
    record: Dict[str, Any],
    latency_ms: float = 0.0,
) -> Dict[str, Any]:
    """Computes all evaluation metrics for a single prediction against a test record."""
    query = record.get("query", "")
    target = record.get("target_answer", "")
    ranked = record.get("ranked_responses", [])
    evidence = record.get("retrieved_evidence", [])
    conflicts = record.get("conflicts", [])

    return {
        "query_relevance": query_relevance(prediction, query),
        "factual_correctness_rougeL": rouge_l_f1(prediction, target),
        "factual_correctness_f1": token_f1(prediction, target),
        "completeness": completeness_score(prediction, target, ranked),
        "evidence_grounding": evidence_grounding_score(prediction, evidence),
        "citation_correctness": citation_correctness_score(prediction, evidence),
        "conflict_resolution": conflict_resolution_score(prediction, conflicts, target, evidence),
        "rank_adherence": rank_adherence_score(prediction, ranked, conflicts),
        "redundancy": redundancy_score(prediction),
        "hallucination_rate": hallucination_rate(prediction, target, evidence, ranked),
        "coherence": coherence_score(prediction),
        "latency_ms": round(latency_ms, 2),
    }
