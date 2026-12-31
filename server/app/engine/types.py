"""Inputs, source anchors, and contracts shared by the review stages."""

import re
from dataclasses import dataclass, field
from typing import Literal, Protocol, cast

from openai.types.responses import ResponseInputContentParam
from pydantic import BaseModel, ConfigDict

from app.models import (
    ApprovedCopy,
    ApprovedTerm,
    Category,
    Channel,
    Evidence,
    JsonObject,
    MarketingClaim,
    OrganizationKind,
    PolicySnapshot,
    Severity,
    Stage,
)

ENGINE_VERSION = "clearpath-review-v10"

type FindingCategory = Literal["product_terms", "disclosure", "misleading_claim", "presentation"]
type SourceKind = Literal["text", "pdf_text", "visual", "supporting_text"]
type Region = Literal["top", "middle", "bottom", "full_page"]


class ReviewError(Exception):
    """An execution failure with a stable code and a reviewer-safe description."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        self.code = code
        self.retryable = retryable
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class AssetSource:
    filename: str
    media_type: str
    content: bytes = field(repr=False)
    drive_link_number: int | None = None


@dataclass(frozen=True)
class Catalog:
    revision_id: str
    category: Category
    name: str
    terms: dict[str, ApprovedTerm]
    claims: dict[str, MarketingClaim]
    disclosures: dict[str, ApprovedCopy]
    policies: dict[str, PolicySnapshot]

    @property
    def product_refs(self) -> set[str]:
        return {
            *(f"term:{key}" for key in self.terms),
            *(f"claim:{key}" for key in self.claims),
            *(f"disclosure:{key}" for key in self.disclosures),
        }


@dataclass(frozen=True)
class Scope:
    channel: Channel
    organization_kind: OrganizationKind


@dataclass(frozen=True)
class Block:
    id: str
    text: str
    locator: str
    source: SourceKind
    page: int | None = None
    file_number: int | None = None

    def evidence(self, start: int = 0, end: int | None = None) -> Evidence:
        evidence = Evidence(quote=self.text[start:end], locator=self.locator)
        if self.page is not None:
            evidence["page"] = self.page
        return evidence

    def match_quote(self, quote: str) -> Evidence | None:
        # Whitespace may differ in the model response. Return the original characters.
        words = quote.split()
        if not words or len(quote) > 500:
            return None
        pattern = r"\s+".join(re.escape(word) for word in words)
        if re.match(r"\w", words[0]):
            pattern = r"(?<!\w)" + pattern
        if re.search(r"\w$", words[-1]):
            pattern += r"(?!\w)"
        if words[0][0].isdecimal():
            pattern = r"(?<!\d[.,])" + pattern
        if words[-1][-1].isdecimal():
            pattern += r"(?![.,]\d)"
        match = re.search(pattern, self.text)
        return self.evidence(*match.span()) if match else None


@dataclass(frozen=True)
class Document:
    blocks: list[Block]
    media: ResponseInputContentParam | tuple[ResponseInputContentParam, ...] | None = field(
        default=None, repr=False,
    )
    page_count: int = 1
    unreadable_pages: tuple[int, ...] = ()

    @property
    def text_blocks(self) -> list[Block]:
        native_by_page: dict[tuple[int | None, int | None], list[str]] = {}
        for block in self.blocks:
            if block.source == "pdf_text":
                native_by_page.setdefault((block.file_number, block.page), []).append(
                    " ".join(block.text.split()),
                )
        native_text = {page: " ".join(lines) for page, lines in native_by_page.items()}
        return [
            block for block in self.blocks
            if block.source != "visual"
            or " ".join(block.text.split()) not in native_text.get(
                (block.file_number, block.page), "",
            )
        ]


class StructuredOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ReviewModel(Protocol):
    name: str

    def parse[T: StructuredOutput](
        self,
        schema: type[T],
        instructions: str,
        content: list[ResponseInputContentParam],
        *,
        max_output_tokens: int,
    ) -> T: ...


@dataclass(frozen=True)
class Issue:
    category: FindingCategory
    severity: Severity
    title: str
    explanation: str
    correction: str
    evidence: list[Evidence]
    policy_code: str | None = None
    product_refs: tuple[str, ...] = ()
    uncertainty: str | None = None


@dataclass(frozen=True)
class StepRecord:
    result: JsonObject
    evidence: list[Evidence] = field(default_factory=list)
    findings: tuple[Issue, ...] = ()


class Journal(Protocol):
    def start(self, stage: Stage, inputs: JsonObject) -> None: ...
    def finish(self, stage: Stage, record: StepRecord) -> None: ...


def json_object(value: dict[str, object]) -> JsonObject:
    """Adapt JSON-compatible records whose TypedDict shapes mypy cannot widen."""
    return cast(JsonObject, value)
