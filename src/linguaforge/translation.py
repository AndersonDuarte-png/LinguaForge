"""Contrato de domínio para tradução e interpretação sem histórico."""

from dataclasses import dataclass
from difflib import SequenceMatcher
import re
from typing import Literal
from unicodedata import combining, normalize


Language = Literal["en", "pt"]


@dataclass(frozen=True)
class TranslationRequest:
    """Texto isolado e direção escolhida para a tradução."""

    text: str
    source_language: Language
    target_language: Language

    def __post_init__(self) -> None:
        if self.source_language not in ("en", "pt") or self.target_language not in ("en", "pt"):
            raise ValueError("Supported languages are English and Portuguese.")
        if self.source_language == self.target_language:
            raise ValueError("Source and target languages must be different.")


@dataclass(frozen=True)
class SourceInterpretation:
    """Trecho original interpretado, com offsets em pontos de código Unicode."""

    start: int
    end: int
    original: str
    interpreted_as: str
    kind: Literal["typo", "context"]
    reason_pt: str


@dataclass(frozen=True)
class TranslationAlternative:
    """Uma leitura possível e sua tradução completa."""

    reading_pt: str
    translation: str


@dataclass(frozen=True)
class TranslationResponse:
    """Tradução direta ou leituras a escolher, com notas sobre o texto original."""

    translation: str
    interpretation_pt: str
    interpretations: tuple[SourceInterpretation, ...] = ()
    alternatives: tuple[TranslationAlternative, ...] = ()


@dataclass(frozen=True)
class SourceReading:
    """Texto no idioma original, com a ambiguidade resolvida quando necessário."""

    label_pt: str
    text: str


def parse_source_review(
    text: str, fields: dict[str, object]
) -> tuple[tuple[SourceInterpretation, ...], tuple[SourceReading, ...]]:
    """Valida as leituras e aplica apenas correções ancoradas no texto original."""
    raw_interpretations = fields["interpretations"]
    raw_readings = fields["readings"]
    ambiguous = fields["ambiguous"]
    if not isinstance(ambiguous, bool) or not isinstance(raw_interpretations, list) or not isinstance(raw_readings, list):
        raise ValueError("Invalid source review.")

    interpretations = []
    for entry in raw_interpretations:
        if (interpretation := _locate_interpretation(text, entry)) is not None:
            interpretations.append(interpretation)
    interpretations.sort(key=lambda item: (item.start, item.end))
    non_overlapping = []
    for item in interpretations:
        if not non_overlapping or item.start >= non_overlapping[-1].end:
            non_overlapping.append(item)

    revised = text
    for item in reversed(non_overlapping):
        revised = revised[:item.start] + item.interpreted_as + revised[item.end:]
    if not ambiguous:
        return tuple(non_overlapping), (SourceReading("", revised),)

    shared_spellings = [
        re.compile(_word_pattern(item.interpreted_as), re.IGNORECASE) for item in non_overlapping
    ]
    readings = []
    for entry in raw_readings:
        if not isinstance(entry, dict):
            raise ValueError("Each reading must have a label and source text.")
        label = entry.get("reading_pt")
        source = entry.get("source_text")
        if not (isinstance(label, str) and label.strip() and isinstance(source, str) and source.strip()):
            raise ValueError("Each reading must have a label and source text.")
        if all(pattern.search(source) for pattern in shared_spellings):
            readings.append(SourceReading(label.strip(), source))
    distinct_sources = {item.text.strip().casefold() for item in readings}
    if distinct_sources == {revised.strip().casefold()}:
        return tuple(non_overlapping), (SourceReading("", revised),)
    if (
        not 2 <= len(readings) <= 3
        or len({item.label_pt.casefold() for item in readings}) != len(readings)
        or len(distinct_sources) != len(readings)
    ):
        raise ValueError("An ambiguous sentence needs distinct readings.")
    return tuple(non_overlapping), tuple(readings)


def _locate_interpretation(text: str, entry: object) -> SourceInterpretation | None:
    if not isinstance(entry, dict):
        return None
    original = entry.get("original")
    interpreted_as = entry.get("interpreted_as")
    kind = entry.get("kind")
    reason_pt = entry.get("reason_pt")
    source_quote = entry.get("source_quote")
    if (
        not isinstance(original, str)
        or not re.fullmatch(r"\w+(?:[’' -]\w+)*", original)
        or len(original.split()) > 2
    ):
        return None
    if not isinstance(interpreted_as, str) or not interpreted_as.strip() or original == interpreted_as.strip():
        return None
    if kind not in ("typo", "context") or not isinstance(reason_pt, str) or not isinstance(source_quote, str):
        return None
    if kind == "context" and not reason_pt.strip():
        return None
    spellings = tuple(
        "".join(char for char in normalize("NFD", word.casefold()) if not combining(char))
        for word in (original, interpreted_as.strip())
    )
    if SequenceMatcher(None, *spellings, autojunk=False).ratio() < 0.5:
        return None

    matches = list(re.finditer(_word_pattern(original), text))
    if len(matches) != 1 and source_quote:
        quote_start = text.find(source_quote)
        if quote_start < 0 or text.find(source_quote, quote_start + 1) >= 0:
            return None
        quote_end = quote_start + len(source_quote)
        matches = [match for match in matches if quote_start <= match.start() and match.end() <= quote_end]
    if len(matches) != 1:
        return None
    match = matches[0]
    return SourceInterpretation(match.start(), match.end(), original, interpreted_as.strip(), kind, reason_pt.strip())


def _word_pattern(term: str) -> str:
    return rf"(?<!\w){re.escape(term)}(?!\w)"
