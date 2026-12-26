import unicodedata
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, SecretStr, StringConstraints

from evidencerag.core.language import Language


def has_control_chars(value: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" for ch in value)


# Embeddings/overrides/isolates (U+202A-E, U+2066-9) and the implicit marks LRM, RLM, ALM.
_BIDI = {chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A), 0x200E, 0x200F, 0x061C)}


def sanitize_filename(raw: str) -> str:
    """Basename only (split on / and \\), bidi controls stripped, NFC. Empty when nothing is left.

    Callers reject control characters and over-long names before this.
    """
    name = unicodedata.normalize("NFC", "".join(ch for ch in raw if ch not in _BIDI))
    parts = [p for p in name.replace("\\", "/").split("/") if p.strip()]
    base = parts[-1].strip() if parts else ""
    return "" if base in (".", "..") else base


def no_control_chars(value: str) -> str:
    if has_control_chars(value):
        raise ValueError("must not contain control characters")
    return value


CollectionName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(no_control_chars),
]


class CreateCollectionRequest(BaseModel):
    name: CollectionName


class RenameCollectionRequest(BaseModel):
    name: CollectionName


class CollectionOut(BaseModel):
    id: UUID
    name: str
    created_at: datetime


class CollectionSummaryOut(CollectionOut):
    document_count: int
    active_build_id: UUID | None
    test_data: bool  # documents of a test set; not offered in the app (ADR-0058)
    sample: bool  # shared and read only; always false outside demo mode (ADR-0069)


class CollectionListOut(BaseModel):
    items: list[CollectionSummaryOut]
    next_cursor: str | None


class UploadedDocumentOut(BaseModel):
    id: UUID
    filename: str = Field(
        description="Filename as stored; for a duplicate this is the stored document's filename."
    )
    content_hash: str
    parser_version: str
    status: Literal["created", "duplicate"]


class UploadOut(BaseModel):
    documents: list[UploadedDocumentOut]


class StartIndexBuildRequest(BaseModel):
    """Chunker settings; omitted fields default from settings (chunker defaults to fixed)."""

    chunker: Literal["fixed", "structure"] = "fixed"
    chunk_tokens: int | None = Field(default=None, ge=32, le=500)  # 1 would mean ~400k chunks/doc
    overlap_tokens: int | None = Field(default=None, ge=0)


class IndexBuildOut(BaseModel):
    id: UUID
    collection_id: UUID
    status: Literal["building", "ready", "failed"]
    chunker_config: dict[str, object]
    embed_model: str
    embed_revision: str
    active: bool = Field(description="True when this is the collection's active build.")
    created_at: datetime
    finished_at: datetime | None
    error: str | None = Field(default=None, description="Why a failed build failed, for people.")
    error_code: Literal["daily_limit", "failed"] | None = Field(
        default=None, description="daily_limit: retrying now is useless."
    )


class IndexBuildListOut(BaseModel):
    items: list[IndexBuildOut]


class DocumentOut(BaseModel):
    id: UUID
    filename: str
    content_hash: str
    created_at: datetime
    char_count: int
    language: str | None


class DocumentListOut(BaseModel):
    items: list[DocumentOut]


ConversationTitle = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(no_control_chars),
]


class CreateConversationRequest(BaseModel):
    collection_id: UUID
    pipeline_config_id: UUID | None = None
    title: ConversationTitle | None = None


class RenameConversationRequest(BaseModel):
    title: ConversationTitle


class ConversationOut(BaseModel):
    id: UUID
    collection_id: UUID
    pipeline_config_id: UUID
    title: str | None
    created_at: datetime
    last_activity_at: datetime


class ConversationListOut(BaseModel):
    items: list[ConversationOut]
    next_cursor: str | None


class SendMessageRequest(BaseModel):
    content: str


class CitationOut(BaseModel):
    sentence_idx: int
    sentence_start: int
    sentence_end: int
    marker: str
    chunk_id: UUID | None
    document_id: UUID | None
    filename: str | None
    start_char: int | None
    end_char: int | None
    verdict: str | None
    location: str | None  # pages and chapter of a PDF, else the heading


class GenerationOut(BaseModel):
    id: UUID
    status: str
    text: str
    finish_reason: str | None
    error: str | None
    trace_id: UUID | None
    started_at: datetime
    finished_at: datetime | None
    citations: list[CitationOut]
    # Computed at read time from `text` (core.language.text_language); not stored.
    language: Language = "other"


class MessageOut(BaseModel):
    id: UUID
    seq: int
    role: str
    content: str | None
    created_at: datetime
    generation: GenerationOut | None
    generation_count: int = 0
    # Computed at read time from the shown text (core.language.text_language); not stored.
    language: Language = "other"


class GenerationListOut(BaseModel):
    items: list[GenerationOut]


class MessageListOut(BaseModel):
    items: list[MessageOut]
    next_before_seq: int | None


class SendMessageOut(BaseModel):
    user_message: MessageOut
    assistant_message_id: UUID
    generation_id: UUID
    events_url: str


class CancelOut(BaseModel):
    generation_id: UUID
    status: str


class PassageOut(BaseModel):
    document_id: UUID
    filename: str
    start: int
    end: int
    text: str
    before: str
    after: str


# --- Workbench (ADR-0036) ---------------------------------------------------------------


class MetricOut(BaseModel):
    name: str
    params: dict[str, Any]
    mean: float | None
    n: int


class RunCollectionOut(BaseModel):
    id: UUID
    name: str


class RunCountsOut(BaseModel):
    total: int
    done: int
    failed: int
    pending: int


class RunListConfigOut(BaseModel):
    hash: str
    name: str | None
    retriever: str | None


class RunDetailConfigOut(BaseModel):
    hash: str
    name: str | None
    body: dict[str, Any] | None


class _RunBase(BaseModel):
    id: UUID
    mode: Literal["retrieval", "answer"]
    status: str
    created_at: datetime
    finished_at: datetime | None
    collection: RunCollectionOut
    build_id: UUID
    dataset: str
    dataset_version: str
    split: str
    git_commit: str
    counts: RunCountsOut
    metrics: list[MetricOut]


class RunSummaryOut(_RunBase):
    config: RunListConfigOut


class RunListOut(BaseModel):
    items: list[RunSummaryOut]
    next_cursor: str | None


class TypeBreakdownOut(BaseModel):
    type: str
    n_questions: int
    metrics: list[MetricOut]


class SensitivityOut(BaseModel):
    theta: float
    recall_at_budget: MetricOut
    hit_at_budget: MetricOut


class PairCellOut(BaseModel):
    query_language: str
    document_language: str
    n_questions: int
    metrics: list[MetricOut]


class RegisterCellOut(BaseModel):
    # "register" shadows a BaseModel attribute, so the field is renamed and aliased.
    register_: str = Field(alias="register")
    n_questions: int
    metrics: list[MetricOut]


class QueryLanguageCellOut(BaseModel):
    language: str
    n_questions: int
    metrics: list[MetricOut]


class RunSplitsOut(BaseModel):
    document_language_basis: str
    by_language_pair: list[PairCellOut]
    by_register: list[RegisterCellOut]
    by_query_language: list[QueryLanguageCellOut]


class AbstentionOut(BaseModel):
    n_unanswerable: int
    n_answerable: int
    tp: int
    fp: int
    fn: int
    n_abstained: int  # tp + fp
    precision: float | None
    recall: float | None


class MeanOut(BaseModel):
    mean: float | None
    n: int


class VerdictsOut(BaseModel):
    n_questions: int
    claims_total: int
    supported: int
    misattributed: int
    unsupported: int
    uncited: int
    micro: dict[str, float | None]
    macro_supported_share: MeanOut


class ParseErrorOut(BaseModel):
    rate: float | None
    n: int


class CitationsOut(BaseModel):
    total: int
    unresolved: int


class _AnswerCellOut(BaseModel):
    n_questions: int  # run items in the cell, any status
    n_items: int  # done items
    abstention: AbstentionOut
    verdicts: VerdictsOut
    verify_parse_error: ParseErrorOut


class AnswerLanguageCellOut(_AnswerCellOut):
    language: str


class AnswerRegisterCellOut(_AnswerCellOut):
    # "register" shadows a BaseModel attribute, so the field is renamed and aliased.
    register_: str = Field(alias="register")


class AnswerSplitsOut(BaseModel):
    by_query_language: list[AnswerLanguageCellOut]
    by_register: list[AnswerRegisterCellOut]
    unlabelled_query_language: int
    unlabelled_register: int


class AnswerReportOut(BaseModel):
    metric_version: int
    n_items: int
    abstention: AbstentionOut
    verdicts: VerdictsOut
    verify_parse_error: ParseErrorOut
    length_count: int
    citations: CitationsOut
    splits: AnswerSplitsOut | None  # None when the run has no strata


class RunDetailOut(_RunBase):
    answer: AnswerReportOut | None  # only answer runs
    config: RunDetailConfigOut
    environment: dict[str, Any]
    metric_version: int
    by_type: list[TypeBreakdownOut]
    sensitivity: list[SensitivityOut]
    splits: RunSplitsOut | None


class RunItemOut(BaseModel):
    question_id: str
    question_type: str
    answerable: bool | None
    status: str
    error: str | None
    trace_id: UUID | None
    query: str | None
    values: dict[str, float | None]


class RunItemListOut(BaseModel):
    items: list[RunItemOut]
    next_cursor: str | None


class RunRefOut(BaseModel):
    id: UUID
    created_at: datetime
    build_id: UUID
    config: RunListConfigOut


class ComparisonMetricOut(BaseModel):
    name: str
    params: dict[str, Any]


class IntervalOut(BaseModel):
    low: float
    high: float
    confidence: float
    resamples: int
    seed: int


class McNemarOut(BaseModel):
    metric: str
    n: int
    a_only: int
    b_only: int
    p_value: float


class ExcludedOut(BaseModel):
    missing_a: int
    missing_b: int


class ComparedQuestionOut(BaseModel):
    question_id: str
    question_type: str
    value_a: float
    value_b: float
    diff: float
    hit_a: bool | None
    hit_b: bool | None
    trace_a: UUID
    trace_b: UUID


class CellComparisonOut(BaseModel):
    mean_diff: float
    interval: IntervalOut
    verdict: Literal["b_better", "a_better", "no_detectable_difference"]
    wins: int
    losses: int
    ties: int
    mcnemar: McNemarOut | None  # null for non-binary (answer) metrics


class _CompareCell(BaseModel):
    n: int  # paired questions with a value in both runs
    status: Literal["ok", "skipped"]
    reason: Literal["too_few_questions"] | None  # set when skipped
    mean_a: float | None  # null when n is 0; shown for skipped cells too
    mean_b: float | None
    comparison: CellComparisonOut | None  # null when skipped


class PairCompareCellOut(_CompareCell):
    query_language: str
    document_language: str


class RegisterCompareCellOut(_CompareCell):
    register_: str = Field(alias="register")


class QueryLanguageCompareCellOut(_CompareCell):
    language: str


class CompareSplitsOut(BaseModel):
    document_language_basis: str
    inference: Literal["exploratory"]  # per-cell verdicts: no multiplicity correction (ADR-0044)
    min_n: int
    strata_mismatch: int  # paired questions whose labels differ between run A and run B
    by_language_pair: list[PairCompareCellOut]
    by_register: list[RegisterCompareCellOut]
    by_query_language: list[QueryLanguageCompareCellOut]


class ComparisonOut(BaseModel):
    a: RunRefOut
    b: RunRefOut
    metric: ComparisonMetricOut
    n: int
    mean_a: float
    mean_b: float
    mean_diff: float
    interval: IntervalOut
    verdict: Literal["b_better", "a_better", "no_detectable_difference"]
    wins: int
    losses: int
    ties: int
    higher_is_better: bool  # False: values were negated for the stats; diff and interval are
    # on the "improvement" scale, so a positive diff always means B is better
    mcnemar: McNemarOut | None  # only for binary metrics, where "value > 0" is meaningful
    excluded: ExcludedOut
    stats_version: int
    questions: list[ComparedQuestionOut]
    splits: CompareSplitsOut | None


class TraceChunkOut(BaseModel):
    document_id: UUID
    filename: str
    heading_path: list[Any]
    start: int
    end: int
    token_count: int
    preview: str


class LlmCallOut(BaseModel):
    stage: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    ms: float
    cost_usd: float | None
    cache_hit: bool


class TraceRunLinkOut(BaseModel):
    run_id: UUID
    question_id: str


class TraceChatLinkOut(BaseModel):
    conversation_id: UUID
    message_id: UUID
    generation_id: UUID


class TraceLinksOut(BaseModel):
    run: TraceRunLinkOut | None
    chat: TraceChatLinkOut | None


class TraceViewOut(BaseModel):
    id: UUID
    origin: Literal["chat", "eval"]
    created_at: datetime
    build_id: UUID
    config_hash: str
    query: str
    rewritten_query: str | None
    schema_version: int
    stages: dict[str, Any]
    chunks: dict[str, TraceChunkOut]
    llm_calls: list[LlmCallOut]
    links: TraceLinksOut
    draft_id: UUID | None


class GoldenDraftOut(BaseModel):
    id: UUID
    source_trace_id: UUID
    question: str
    original_query: str
    answer: str | None
    status: str
    created_at: datetime


class PipelineConfigOut(BaseModel):
    id: UUID
    name: str
    config_hash: str
    body: dict[str, Any]
    created_at: datetime


class PipelineConfigListOut(BaseModel):
    items: list[PipelineConfigOut]


class CreatePipelineConfigRequest(BaseModel):
    name: CollectionName
    body: dict[str, Any]


class SimilaritiesRequest(BaseModel):
    query: str = Field(min_length=1, max_length=8000)


class MapDocumentOut(BaseModel):
    id: UUID
    filename: str


class SimilaritiesOut(BaseModel):
    """Passages nearest first; the three lists run in parallel (ADR-0057)."""

    total: int  # passages in the build; more than are listed when the rest is sampled
    documents: list[MapDocumentOut]
    chunk_ids: list[UUID]
    document_index: list[int]
    scores: list[float]


class VersusOut(BaseModel):
    baseline_run_id: UUID
    verdict: Literal["better", "worse", "unclear"]
    mean_diff: float
    low: float
    high: float
    n: int


class SetupOut(BaseModel):
    run_id: UUID
    created_at: datetime
    retriever: str
    reranked: bool
    chunker: str
    baseline: bool
    mean: float
    n: int
    versus: VersusOut | None


class AnswerCountsOut(BaseModel):
    judge_model: str
    answerable: int
    right: int
    partly: int
    wrong: int
    refused: int
    ungraded: int
    unanswerable: int
    correctly_refused: int


class StepTimesOut(BaseModel):
    n: int
    search_ms: float | None
    first_word_ms: float | None
    writing_ms: float | None
    check_ms: float | None


class SummaryAnswersOut(BaseModel):
    run_id: UUID
    model: str | None
    counts: AnswerCountsOut | None  # None until refusals and grades are computed
    times: StepTimesOut | None


class TestSetOut(BaseModel):
    dataset: str
    dataset_version: str
    split: str
    setups: list[SetupOut]
    answers: SummaryAnswersOut | None


class EvaluationSummaryOut(BaseModel):
    budget: int
    theta: float
    test_sets: list[TestSetOut]


class LoginIn(BaseModel):
    # The ID token Google's button gave the page. SecretStr: never printed.
    credential: SecretStr = Field(min_length=1, max_length=8192)


class LoginOut(BaseModel):
    account: bool
