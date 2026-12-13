import csv
import io
import json
import re
from pathlib import Path
from typing import Any, Callable, Literal, Sequence
from pydantic import BaseModel, Field, ValidationError

from app.pipeline.llm import chat_json
from app.pipeline.step01_schemas import Criterion, McqKey, Question

LlmJsonFn = Callable[..., dict[str, Any]]
VALID_MCQ_OPTIONS: tuple[str, ...] = ("A", "B", "C", "D", "E")

# Keyword-to-topic rules used when a professor omits an explicit topic tag.
TOPIC_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Osmosis", ("osmosis", "hypertonic", "hypotonic", "isotonic", "plasmolysis", "water potential", "solute")),
    ("Cell wall", ("cell wall", "bursting", "lysis", "turgor", "cellulose", "peptidoglycan")),
    ("Protein synthesis", ("ribosome", "mrna", "trna", "polypeptide", "amino acid", "translation", "codon")),
    ("Organelles", ("organelle", "mitochondria", "atp", "golgi", "lysosome", "nucleus", "chloroplast")),
    ("Cell membrane", ("plasma membrane", "cell membrane", "phospholipid", "bilayer", "enters and leaves", "selective permeability")),
    ("Cellular respiration", ("respiration", "glycolysis", "krebs", "electron transport", "pyruvate")),
    ("Photosynthesis", ("photosynthesis", "chlorophyll", "thylakoid", "calvin cycle", "stroma")),
    ("Cell division", ("mitosis", "meiosis", "chromosome", "cytokinesis", "spindle")),
)

_QUESTION_HEADER_RE = re.compile(
    r"^\s*(?P<qid>Q\s*\d+|\d+(?!\.\d)(?!\s*(?:pts?|points?|marks?)\b))(?:\s*\((?P<meta>[^)]*)\))?\s*(?::|-|\.)\s*(?P<body>.*)$",
    re.IGNORECASE,
)
_POINTS_TOKEN_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:pts?|points?|marks?)\b", re.IGNORECASE)
_LEAD_CRITERION_RE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?P<pts>\d+(?:\.\d+)?)\s*(?:pts?|points?|marks?)\s*(?:[:\-–]|for\b)?\s*(?P<label>.+?)\s*$",
    re.IGNORECASE,
)
_TRAIL_CRITERION_RE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?P<label>.+?)\s*(?:\(\s*(?P<pts>\d+(?:\.\d+)?)\s*(?:pts?|points?|marks?)\s*\)|[:\-–]\s*(?P<pts2>\d+(?:\.\d+)?)\s*(?:pts?|points?|marks?))\s*$",
    re.IGNORECASE,
)
_MCQ_MARKERS_RE = re.compile(r"\([A-E]\)", re.IGNORECASE)


# Structured AI-suggested answer key awaiting mandatory professor confirmation.
class McqSuggestion(BaseModel):
    question_id: str
    suggested_key: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    rationale: str
    confirmed: bool = False


class _LlmCriterionOut(BaseModel):
    label: str
    points: float


class _LlmQuestionOut(BaseModel):
    question_id: str
    kind: Literal["written", "mcq"] = "written"
    text: str = ""
    topic: str = ""
    criteria: list[_LlmCriterionOut] = Field(default_factory=list)


class _LlmRubricOut(BaseModel):
    questions: list[_LlmQuestionOut]


class _LlmMcqSuggestionOut(BaseModel):
    key: str
    confidence: float = Field(default=0.7)
    rationale: str = ""


# Normalize question identifiers into uppercase Q-prefixed form (e.g. "3" -> "Q3").
def normalize_question_id(raw_id: str) -> str:
    cleaned = raw_id.strip().upper()
    if cleaned.isdigit():
        return f"Q{cleaned}"
    match = re.fullmatch(r"Q\s*(\d+)", cleaned)
    if match:
        return f"Q{match.group(1)}"
    return cleaned


# Normalize and validate a multiple-choice option letter against allowed options.
def normalize_mcq_option(raw_key: str, valid_options: Sequence[str] = VALID_MCQ_OPTIONS) -> str:
    cleaned = raw_key.strip().upper()
    match = re.fullmatch(r"(?:OPTION\s*)?\(?([A-Z])\)?", cleaned)
    letter = match.group(1) if match else cleaned
    allowed = {opt.upper() for opt in valid_options}
    if letter not in allowed:
        raise ValueError(f"Invalid MCQ option '{raw_key}'; expected one of {sorted(allowed)}")
    return letter


# Infer a concise topic tag from question text and criterion labels when omitted.
def infer_topic_tag(text: str, criteria_labels: Sequence[str] = ()) -> str:
    combined = " ".join([text, *criteria_labels]).lower()
    for topic, keywords in TOPIC_KEYWORDS:
        if any(kw in combined for kw in keywords):
            return topic
    # Fall back to meaningful capitalized noun-like words if no domain keyword matched.
    stop = {"the", "and", "for", "with", "what", "how", "explain", "describe", "which", "role", "function", "correct", "option", "pts", "points"}
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", " ".join([text, *criteria_labels])) if w.lower() not in stop]
    if words:
        return " ".join(words[:2]).capitalize()
    return "General"


# Ensure every Question and Criterion carries a non-empty synchronized topic tag.
def assign_missing_topics(questions: Sequence[Question]) -> list[Question]:
    updated: list[Question] = []
    for q in questions:
        topic = q.topic.strip()
        if not topic or topic.lower() in {"general", "unknown", "n/a", "none"}:
            inferred = infer_topic_tag(q.text, [c.label for c in q.criteria])
            topic = inferred if inferred else (topic or "General")
        criteria = [c.model_copy(update={"topic": topic}) for c in q.criteria]
        updated.append(q.model_copy(update={"topic": topic, "criteria": criteria}))
    return updated


# Parse header metadata "(5 pts, Osmosis, MCQ)" into total points, topic, and optional kind.
def _parse_header_meta(meta: str | None) -> tuple[float | None, str, Literal["written", "mcq"] | None]:
    if not meta:
        return None, "", None
    parts = [p.strip() for p in meta.split(",") if p.strip()]
    total_pts: float | None = None
    topic_parts: list[str] = []
    kind: Literal["written", "mcq"] | None = None
    for part in parts:
        pts_match = _POINTS_TOKEN_RE.search(part)
        if pts_match and len(part) <= pts_match.end() + 2:
            total_pts = float(pts_match.group(1))
            continue
        low = part.lower()
        if low in {"mcq", "multiple choice", "multiple-choice", "mc"}:
            kind = "mcq"
            continue
        if low in {"written", "short answer", "essay"}:
            kind = "written"
            continue
        cleaned_part = _POINTS_TOKEN_RE.sub("", part).strip(" -:")
        if cleaned_part:
            topic_parts.append(cleaned_part)
    return total_pts, " ".join(topic_parts).strip(), kind


# Split a single-line criteria clause on commas/semicolons while respecting parentheses.
def _split_top_level_clauses(text: str) -> list[str]:
    clauses: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
        if ch in {",", ";"} and depth == 0:
            item = "".join(buf).strip()
            if item:
                clauses.append(item)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        clauses.append(tail)
    return clauses


# Parse one criterion clause ("2 pts for naming osmosis" or "naming osmosis (2 pts)").
def _parse_criterion_clause(clause: str) -> tuple[str, float] | None:
    cleaned = clause.strip().rstrip(".")
    if not cleaned:
        return None
    lead = _LEAD_CRITERION_RE.match(cleaned)
    if lead:
        pts = float(lead.group("pts"))
        label = lead.group("label").strip(" .:-")
        if pts > 0 and label:
            return label[0].upper() + label[1:], pts
    trail = _TRAIL_CRITERION_RE.match(cleaned)
    if trail:
        pts_raw = trail.group("pts") or trail.group("pts2")
        pts = float(pts_raw)
        label = trail.group("label").strip(" .:-")
        if pts > 0 and label:
            return label[0].upper() + label[1:], pts
    return None


# Parse structured professor criteria deterministically into Question and Criterion models.
def parse_rubric_deterministic(
    raw_criteria: str,
    existing_questions: Sequence[Question] | None = None,
) -> tuple[list[Question], list[str]]:
    existing_by_id = {q.question_id.upper(): q for q in (existing_questions or ())}
    lines = [ln.rstrip() for ln in raw_criteria.splitlines() if ln.strip()]
    blocks: list[tuple[re.Match[str], list[str]]] = []
    unparsed_lines: list[str] = []

    for line in lines:
        match = _QUESTION_HEADER_RE.match(line)
        if match:
            blocks.append((match, []))
        elif blocks:
            blocks[-1][1].append(line.strip())
        else:
            unparsed_lines.append(line.strip())

    questions: list[Question] = []
    for match, sublines in blocks:
        qid = normalize_question_id(match.group("qid"))
        existing = existing_by_id.get(qid)
        header_pts, topic, meta_kind = _parse_header_meta(match.group("meta"))
        body = match.group("body").strip()

        is_mcq = (
            meta_kind == "mcq"
            or (existing is not None and existing.kind == "mcq")
            or len(_MCQ_MARKERS_RE.findall(body)) >= 2
        )
        kind: Literal["written", "mcq"] = "mcq" if is_mcq else "written"

        parsed_items: list[tuple[str, float]] = []
        prompt_text = existing.text if existing else ""

        if sublines:
            if body and not _POINTS_TOKEN_RE.search(body):
                prompt_text = body
            elif body:
                for clause in _split_top_level_clauses(body):
                    item = _parse_criterion_clause(clause)
                    if item:
                        parsed_items.append(item)
            for sub in sublines:
                item = _parse_criterion_clause(sub)
                if item:
                    parsed_items.append(item)
                else:
                    unparsed_lines.append(sub)
        elif body:
            if is_mcq:
                prompt_text = body
            else:
                clauses = _split_top_level_clauses(body)
                clause_items = [_parse_criterion_clause(c) for c in clauses]
                if all(item is not None for item in clause_items) and clause_items:
                    parsed_items = [item for item in clause_items if item is not None]
                else:
                    # Support "Question text. 2 pts for X, 1 pt for Y" or prose.
                    first_pts_pos = _POINTS_TOKEN_RE.search(body)
                    if first_pts_pos and "." in body[: first_pts_pos.start()]:
                        split_idx = body.rfind(".", 0, first_pts_pos.start())
                        prompt_text = body[: split_idx + 1].strip()
                        rest = body[split_idx + 1 :].strip()
                        for c in _split_top_level_clauses(rest):
                            item = _parse_criterion_clause(c)
                            if item:
                                parsed_items.append(item)
                    elif not _POINTS_TOKEN_RE.search(body):
                        prompt_text = body
                    else:
                        for c in clauses:
                            item = _parse_criterion_clause(c)
                            if item:
                                parsed_items.append(item)

        if not topic and existing is not None:
            topic = existing.topic
        if not topic:
            topic = infer_topic_tag(prompt_text or body, [lbl for lbl, _ in parsed_items])

        if kind == "mcq" and not parsed_items:
            pts = header_pts if (header_pts and header_pts > 0) else (existing.criteria[0].points if existing and existing.criteria else 2.0)
            key_hint = f" ({existing.mc_key.key})" if existing and existing.mc_key else ""
            parsed_items = [(f"Correct option{key_hint}", pts)]

        if not parsed_items:
            unparsed_lines.append(match.group(0))
            continue

        criteria = [
            Criterion(
                criterion_id=f"{qid.lower()}_c{idx}",
                question_id=qid,
                label=label,
                points=round(pts, 2),
                topic=topic,
            )
            for idx, (label, pts) in enumerate(parsed_items, start=1)
        ]
        questions.append(
            Question(
                question_id=qid,
                kind=kind,
                text=prompt_text or f"{qid} ({topic})",
                topic=topic,
                criteria=criteria,
                mc_key=existing.mc_key if existing else None,
            )
        )

    return assign_missing_topics(questions), unparsed_lines


# Build flat inline JSON schema for Ollama structured rubric extraction (no $defs).
def _build_rubric_ollama_schema() -> dict[str, Any]:
    criterion_schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "label": {"type": "string"},
            "points": {"type": "number"},
        },
        "required": ["label", "points"],
    }
    question_schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "question_id": {"type": "string"},
            "kind": {"type": "string", "enum": ["written", "mcq"]},
            "text": {"type": "string"},
            "topic": {"type": "string"},
            "criteria": {"type": "array", "items": criterion_schema},
        },
        "required": ["question_id", "kind", "text", "topic", "criteria"],
    }
    return {
        "type": "object",
        "properties": {"questions": {"type": "array", "items": question_schema}},
        "required": ["questions"],
    }


# Parse unstructured free-text grading criteria into Question objects using local Ollama.
def parse_rubric_with_llm(
    raw_criteria: str,
    existing_questions: Sequence[Question] | None = None,
    llm_fn: LlmJsonFn = chat_json,
    model: str | None = None,
    temperature: float = 0.0,
    max_retries: int = 1,
) -> list[Question]:
    if not raw_criteria.strip():
        return []
    existing_by_id = {q.question_id.upper(): q for q in (existing_questions or ())}
    schema = _build_rubric_ollama_schema()
    system_prompt = (
        "You convert a professor's grading criteria into structured exam questions, criteria, "
        "point values, and concise topic tags. Preserve exact point numbers. Return valid JSON only."
    )
    user_prompt = (
        "Extract ONLY the questions explicitly mentioned below into structured JSON.\n"
        "Rules:\n"
        "- Keep the exact question number from the text (for example: 'question three' -> 'Q3', 'question four' -> 'Q4'). Do NOT renumber or split criteria into separate questions.\n"
        "- Put all rubric items belonging to the same question inside that question's 'criteria' array with exact point values.\n"
        "- Assign a short topic tag (e.g., 'Osmosis', 'Cell wall', 'Protein synthesis') to every question.\n"
        "- Use kind='mcq' only if options like (A)(B)(C)(D) are given; otherwise kind='written'.\n\n"
        f"Professor criteria:\n{raw_criteria.strip()}"
    )

    last_error: Exception | None = None
    parsed: _LlmRubricOut | None = None
    for attempt in range(max_retries + 1):
        hint = "" if attempt == 0 else "\n\nPrevious response was invalid JSON; strictly match the schema."
        try:
            raw = llm_fn(
                prompt=user_prompt + hint,
                schema=schema,
                system_prompt=system_prompt,
                model=model,
                temperature=temperature,
            )
            parsed = _LlmRubricOut.model_validate(raw)
            break
        except (ValueError, ValidationError) as exc:
            last_error = exc
    if parsed is None:
        raise ValueError(f"LLM rubric parser failed after retries: {last_error}")

    questions: list[Question] = []
    for item in parsed.questions:
        qid = normalize_question_id(item.question_id)
        existing = existing_by_id.get(qid)
        topic = item.topic.strip() or (existing.topic if existing else "")
        valid_criteria = [c for c in item.criteria if c.label.strip() and c.points > 0]
        if item.kind == "mcq" and not valid_criteria:
            valid_criteria = [_LlmCriterionOut(label="Correct option", points=2.0)]
        if not valid_criteria:
            continue
        if not topic:
            topic = infer_topic_tag(item.text, [c.label for c in valid_criteria])
        criteria = [
            Criterion(
                criterion_id=f"{qid.lower()}_c{idx}",
                question_id=qid,
                label=c.label.strip(),
                points=round(float(c.points), 2),
                topic=topic,
            )
            for idx, c in enumerate(valid_criteria, start=1)
        ]
        questions.append(
            Question(
                question_id=qid,
                kind=item.kind,
                text=item.text.strip() or (existing.text if existing else f"{qid} ({topic})"),
                topic=topic,
                criteria=criteria,
                mc_key=existing.mc_key if existing else None,
            )
        )
    return assign_missing_topics(questions)


# Parse professor free-text criteria via deterministic rules, Ollama LLM, or auto escalation.
def parse_rubric(
    raw_criteria: str,
    existing_questions: Sequence[Question] | None = None,
    mode: Literal["auto", "deterministic", "llm"] = "auto",
    llm_fn: LlmJsonFn = chat_json,
    model: str | None = None,
    fallback_to_deterministic: bool = True,
) -> list[Question]:
    if not raw_criteria.strip():
        return []
    if mode == "deterministic":
        questions, _ = parse_rubric_deterministic(raw_criteria, existing_questions=existing_questions)
        return questions
    if mode == "llm":
        try:
            return parse_rubric_with_llm(
                raw_criteria, existing_questions=existing_questions, llm_fn=llm_fn, model=model
            )
        except Exception:
            if not fallback_to_deterministic:
                raise
            questions, _ = parse_rubric_deterministic(raw_criteria, existing_questions=existing_questions)
            return questions

    # Auto mode: use deterministic parser when clean; escalate to Ollama for unstructured prose.
    det_questions, unparsed = parse_rubric_deterministic(raw_criteria, existing_questions=existing_questions)
    if det_questions and not unparsed:
        return det_questions
    try:
        llm_questions = parse_rubric_with_llm(
            raw_criteria, existing_questions=existing_questions, llm_fn=llm_fn, model=model
        )
        return llm_questions or det_questions
    except Exception:
        if not fallback_to_deterministic:
            raise
        return det_questions


# Parse an uploaded MCQ answer key from JSON, CSV, or plain-text lines.
def parse_uploaded_answer_key(
    content: str | bytes | Path,
    file_format: Literal["auto", "json", "csv", "text"] = "auto",
    confirmed: bool = True,
    valid_options: Sequence[str] = VALID_MCQ_OPTIONS,
) -> list[McqKey]:
    if isinstance(content, Path):
        if not content.exists():
            raise FileNotFoundError(f"Answer key file not found: {content}")
        raw_text = content.read_text(encoding="utf-8")
        if file_format == "auto":
            suffix = content.suffix.lower()
            if suffix == ".json":
                file_format = "json"
            elif suffix == ".csv":
                file_format = "csv"
    elif isinstance(content, bytes):
        raw_text = content.decode("utf-8")
    else:
        raw_text = content

    stripped = raw_text.strip()
    if not stripped:
        raise ValueError("Uploaded answer key is empty")

    fmt = file_format
    if fmt == "auto":
        if stripped.startswith("{") or stripped.startswith("["):
            fmt = "json"
        elif "," in stripped.splitlines()[0] and ":" not in stripped.splitlines()[0]:
            fmt = "csv"
        else:
            fmt = "text"

    keys: list[McqKey] = []
    if fmt == "json":
        payload = json.loads(stripped)
        if isinstance(payload, dict) and "mcKeys" in payload:
            payload = payload["mcKeys"]
        if isinstance(payload, dict):
            for q_raw, opt_raw in payload.items():
                keys.append(
                    McqKey(
                        question_id=normalize_question_id(str(q_raw)),
                        key=normalize_mcq_option(str(opt_raw), valid_options=valid_options),
                        confirmed=confirmed,
                    )
                )
        elif isinstance(payload, list):
            for row in payload:
                if not isinstance(row, dict):
                    raise ValueError("JSON answer key list items must be objects")
                q_raw = row.get("question_id") or row.get("q") or row.get("question")
                opt_raw = row.get("key") or row.get("answer")
                if not q_raw or not opt_raw:
                    raise ValueError(f"Missing question/key field in JSON entry: {row}")
                row_confirmed = bool(row["confirmed"]) if "confirmed" in row else confirmed
                keys.append(
                    McqKey(
                        question_id=normalize_question_id(str(q_raw)),
                        key=normalize_mcq_option(str(opt_raw), valid_options=valid_options),
                        confirmed=row_confirmed,
                    )
                )
        else:
            raise ValueError("Unsupported JSON structure for answer key")
    elif fmt == "csv":
        reader = csv.reader(io.StringIO(stripped))
        for idx, row in enumerate(reader):
            cells = [c.strip() for c in row if c.strip()]
            if len(cells) < 2:
                continue
            if idx == 0 and cells[0].lower() in {"q", "question", "question_id"}:
                continue
            keys.append(
                McqKey(
                    question_id=normalize_question_id(cells[0]),
                    key=normalize_mcq_option(cells[1], valid_options=valid_options),
                    confirmed=confirmed,
                )
            )
    else:
        for line in stripped.splitlines():
            clean_ln = line.strip()
            if not clean_ln or clean_ln.startswith("#"):
                continue
            m = re.match(r"^(Q?\d+)\s*(?:[:=\-–.\s]|->)+\s*\(?([A-Za-z])\)?\s*$", clean_ln)
            if not m:
                raise ValueError(f"Could not parse answer key line: '{line}'")
            keys.append(
                McqKey(
                    question_id=normalize_question_id(m.group(1)),
                    key=normalize_mcq_option(m.group(2), valid_options=valid_options),
                    confirmed=confirmed,
                )
            )

    if not keys:
        raise ValueError("No valid answer key entries found")
    return keys


# Attach McqKey entries to matching Questions while preserving immutability.
def attach_answer_keys(
    questions: Sequence[Question],
    keys: Sequence[McqKey],
    default_mcq_points: float = 2.0,
) -> list[Question]:
    by_qid = {k.question_id.upper(): k for k in keys}
    updated: list[Question] = []
    for q in questions:
        key_obj = by_qid.get(q.question_id.upper())
        if key_obj is None:
            updated.append(q)
            continue
        criteria = list(q.criteria)
        if not criteria:
            criteria = [
                Criterion(
                    criterion_id=f"{q.question_id.lower()}_c1",
                    question_id=q.question_id,
                    label=f"Correct option ({key_obj.key})",
                    points=default_mcq_points,
                    topic=q.topic or "General",
                )
            ]
        updated.append(q.model_copy(update={"kind": "mcq", "mc_key": key_obj, "criteria": criteria}))
    return updated


# Use local Ollama to suggest MCQ answer keys; always leaves confirmed=False for professor review.
def suggest_mcq_answer_keys(
    questions: Sequence[Question],
    llm_fn: LlmJsonFn = chat_json,
    model: str | None = None,
    temperature: float = 0.0,
    valid_options: Sequence[str] = ("A", "B", "C", "D"),
) -> tuple[list[Question], list[McqSuggestion]]:
    opts = [opt.upper() for opt in valid_options]
    schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "key": {"type": "string", "enum": opts},
            "confidence": {"type": "number"},
            "rationale": {"type": "string"},
        },
        "required": ["key", "confidence", "rationale"],
    }
    system_prompt = (
        "You suggest the most likely correct option for multiple-choice exam questions. "
        "Your suggestions are drafts that a professor will review. Return JSON only."
    )

    updated: list[Question] = []
    suggestions: list[McqSuggestion] = []
    for q in questions:
        if q.kind != "mcq":
            updated.append(q)
            continue
        prompt = (
            f"Question {q.question_id} (Topic: {q.topic}):\n"
            f"{q.text}\n\n"
            f"Return JSON with 'key' (one of {opts}), 'confidence' (0.0-1.0), and a concise 1-sentence 'rationale'."
        )
        raw = llm_fn(prompt=prompt, schema=schema, system_prompt=system_prompt, model=model, temperature=temperature)
        parsed = _LlmMcqSuggestionOut.model_validate(raw)
        letter = normalize_mcq_option(parsed.key, valid_options=opts)
        conf = round(max(0.0, min(1.0, float(parsed.confidence))), 4)

        # Safety invariant: AI-suggested keys are NEVER auto-confirmed.
        draft_key = McqKey(question_id=q.question_id, key=letter, confirmed=False)
        suggestions.append(
            McqSuggestion(
                question_id=q.question_id,
                suggested_key=letter,
                confidence=conf,
                rationale=parsed.rationale.strip() or "Suggested by local model.",
                confirmed=False,
            )
        )
        updated.append(q.model_copy(update={"mc_key": draft_key}))

    return updated, suggestions


# Apply explicit professor confirmation or key correction to suggested MCQ keys.
def confirm_mcq_keys(
    questions: Sequence[Question],
    decisions: dict[str, bool | str],
    valid_options: Sequence[str] = VALID_MCQ_OPTIONS,
) -> list[Question]:
    norm_decisions = {normalize_question_id(k): v for k, v in decisions.items()}
    updated: list[Question] = []
    for q in questions:
        if q.kind != "mcq" or q.question_id.upper() not in norm_decisions:
            updated.append(q)
            continue
        decision = norm_decisions[q.question_id.upper()]
        if isinstance(decision, bool):
            if q.mc_key is None:
                raise ValueError(f"Cannot confirm {q.question_id}: no MCQ key present")
            new_key = q.mc_key.model_copy(update={"confirmed": decision})
        else:
            letter = normalize_mcq_option(decision, valid_options=valid_options)
            new_key = McqKey(question_id=q.question_id, key=letter, confirmed=True)
        updated.append(q.model_copy(update={"mc_key": new_key}))
    return updated


# Return MCQ question IDs whose answer keys are missing or not yet confirmed by the professor.
def find_unconfirmed_mcq_questions(questions: Sequence[Question]) -> list[str]:
    return [
        q.question_id
        for q in questions
        if q.kind == "mcq" and (q.mc_key is None or not q.mc_key.confirmed)
    ]


# Convert structured Question criteria to the frontend RubricParsedRow format in docs/API_CONTRACT.md.
def to_frontend_parsed_rows(questions: Sequence[Question], include_mcq: bool = False) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for q in questions:
        if not include_mcq and q.kind == "mcq":
            continue
        rows.append(
            {
                "q": q.question_id,
                "topic": q.topic,
                "items": [[c.label, c.points] for c in q.criteria],
            }
        )
    return rows


# Convert MCQ answer keys to the frontend MultipleChoiceKey format in docs/API_CONTRACT.md.
def to_frontend_mc_keys(questions: Sequence[Question]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for q in questions:
        if q.kind == "mcq" and q.mc_key is not None:
            out.append({"q": q.question_id, "key": q.mc_key.key, "confirmed": q.mc_key.confirmed})
    return out
