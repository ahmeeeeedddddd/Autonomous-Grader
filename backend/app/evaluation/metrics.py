from collections import defaultdict
from typing import Any, Sequence

try:
    import jiwer
except ImportError:
    jiwer = None


# Compute Levenshtein edit distance between two sequences of tokens or characters.
def _levenshtein(ref: Sequence[Any], hyp: Sequence[Any]) -> int:
    if len(ref) < len(hyp):
        return _levenshtein(hyp, ref)
    prev = list(range(len(hyp) + 1))
    for i, r_item in enumerate(ref, start=1):
        curr = [i]
        for j, h_item in enumerate(hyp, start=1):
            cost = 0 if r_item == h_item else 1
            curr.append(min(curr[-1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


# Normalize whitespace for consistent CER and WER comparisons.
def _normalize_text(text: str) -> str:
    return " ".join(text.strip().split())


# Compute character error rate (edit distance / reference character count).
def cer(reference: str, hypothesis: str) -> float:
    ref = _normalize_text(reference)
    hyp = _normalize_text(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    if jiwer is not None:
        return float(jiwer.cer(ref, hyp))
    return _levenshtein(ref, hyp) / len(ref)


# Compute word error rate (word edit distance / reference word count).
def wer(reference: str, hypothesis: str) -> float:
    ref = _normalize_text(reference)
    hyp = _normalize_text(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    if jiwer is not None:
        return float(jiwer.wer(ref, hyp))
    ref_words = ref.split()
    hyp_words = hyp.split()
    return _levenshtein(ref_words, hyp_words) / len(ref_words)


# Aggregate corpus-level CER and WER across pairs of reference and predicted transcripts.
def corpus_htr_metrics(references: Sequence[str], hypotheses: Sequence[str]) -> dict[str, float]:
    if len(references) != len(hypotheses):
        raise ValueError("references and hypotheses must have the same length")
    if not references:
        return {"cer": 0.0, "wer": 0.0, "samples": 0}
    total_char_edits = 0
    total_chars = 0
    total_word_edits = 0
    total_words = 0
    for ref, hyp in zip(references, hypotheses):
        r_norm, h_norm = _normalize_text(ref), _normalize_text(hyp)
        total_char_edits += _levenshtein(r_norm, h_norm)
        total_chars += len(r_norm)
        r_words, h_words = r_norm.split(), h_norm.split()
        total_word_edits += _levenshtein(r_words, h_words)
        total_words += len(r_words)
    return {
        "cer": round(total_char_edits / total_chars, 4) if total_chars else 0.0,
        "wer": round(total_word_edits / total_words, 4) if total_words else 0.0,
        "samples": len(references),
    }


# Compute overall MCQ mark-detection accuracy plus breakdown by hard-case label.
def mcq_accuracy(
    ground_truth: Sequence[dict[str, Any]],
    predictions: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    if len(ground_truth) != len(predictions):
        raise ValueError("ground_truth and predictions must have the same length")
    if not ground_truth:
        return {"accuracy": 0.0, "total": 0, "by_case": {}}
    correct = 0
    case_totals: dict[str, int] = defaultdict(int)
    case_correct: dict[str, int] = defaultdict(int)
    for gt, pred in zip(ground_truth, predictions):
        case = str(gt.get("mcq_case", "ok"))
        case_totals[case] += 1
        if gt.get("selected") == pred.get("selected"):
            correct += 1
            case_correct[case] += 1
    by_case = {
        case: round(case_correct[case] / count, 4)
        for case, count in sorted(case_totals.items())
    }
    return {
        "accuracy": round(correct / len(ground_truth), 4),
        "total": len(ground_truth),
        "by_case": by_case,
    }


# Compute quadratic weighted kappa on discretized integer score bins.
def _quadratic_weighted_kappa(human: Sequence[int], model: Sequence[int], max_bin: int) -> float:
    n = len(human)
    if n == 0 or max_bin <= 0:
        return 1.0
    size = max_bin + 1
    observed = [[0] * size for _ in range(size)]
    hist_h = [0] * size
    hist_m = [0] * size
    for h, m in zip(human, model):
        hc = max(0, min(max_bin, h))
        mc = max(0, min(max_bin, m))
        observed[hc][mc] += 1
        hist_h[hc] += 1
        hist_m[mc] += 1
    num = 0.0
    den = 0.0
    for i in range(size):
        for j in range(size):
            w = ((i - j) ** 2) / (max_bin ** 2)
            num += w * (observed[i][j] / n)
            den += w * ((hist_h[i] / n) * (hist_m[j] / n))
    return 1.0 if den == 0.0 else round(1.0 - (num / den), 4)


# Measure human-model grading agreement via exact match rate, MAE, and QWK.
def grade_agreement(
    human_scores: Sequence[float],
    model_scores: Sequence[float],
    max_score: float,
    tolerance: float = 1e-6,
) -> dict[str, float]:
    if len(human_scores) != len(model_scores):
        raise ValueError("human_scores and model_scores must have the same length")
    if not human_scores:
        return {"exact_match": 0.0, "mae": 0.0, "qwk": 1.0, "samples": 0}
    n = len(human_scores)
    exact = sum(1 for h, m in zip(human_scores, model_scores) if abs(h - m) <= tolerance)
    mae = sum(abs(h - m) for h, m in zip(human_scores, model_scores)) / n
    # Scale by 2 so half-point partial credit fits clean integer bins for QWK.
    scale = 2
    max_bin = max(1, int(round(max_score * scale)))
    h_bins = [int(round(h * scale)) for h in human_scores]
    m_bins = [int(round(m * scale)) for m in model_scores]
    return {
        "exact_match": round(exact / n, 4),
        "mae": round(mae, 4),
        "qwk": _quadratic_weighted_kappa(h_bins, m_bins, max_bin),
        "samples": n,
    }


# Calculate fraction of professor grading time saved by reviewing only flagged answers.
def review_time_saved(
    total_answers: int,
    flagged_answers: int,
    manual_sec_per_answer: float = 45.0,
    review_sec_per_flagged: float = 20.0,
) -> dict[str, float]:
    if total_answers <= 0:
        return {"manual_seconds": 0.0, "assisted_seconds": 0.0, "time_saved_ratio": 0.0}
    manual = total_answers * manual_sec_per_answer
    assisted = max(0, flagged_answers) * review_sec_per_flagged
    ratio = (manual - assisted) / manual if manual > 0 else 0.0
    return {
        "manual_seconds": round(manual, 2),
        "assisted_seconds": round(assisted, 2),
        "time_saved_ratio": round(ratio, 4),
    }
