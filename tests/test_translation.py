import pytest

from linguaforge.translation import SourceReading, TranslationRequest, TranslationResponse, parse_source_review


def test_represents_a_translation_without_chat_history():
    request = TranslationRequest(text="How are you?", source_language="en", target_language="pt")
    response = TranslationResponse(translation="Como você está?", interpretation_pt="Saudação informal.")

    assert request.text == "How are you?"
    assert response.translation == "Como você está?"


def test_rejects_equal_source_and_target_languages():
    with pytest.raises(ValueError, match="different"):
        TranslationRequest(text="Hello", source_language="en", target_language="en")


@pytest.mark.parametrize("source,target", [("es", "en"), ("en", "fr")])
def test_rejects_unsupported_languages(source, target):
    with pytest.raises(ValueError, match="Supported languages"):
        TranslationRequest(text="Hello", source_language=source, target_language=target)


def note(original, interpreted_as, *, kind="typo", reason_pt="", source_quote=""):
    return {
        "original": original, "interpreted_as": interpreted_as, "kind": kind,
        "reason_pt": reason_pt, "source_quote": source_quote,
    }


@pytest.mark.parametrize(
    "text,interpretations,revised",
    [
        ("I need to meat my manager before the meting.", [
            note("meting", "meeting"),
            note("meat", "meet", kind="context", reason_pt="A frase fala de encontrar o gerente."),
        ], "I need to meet my manager before the meeting."),
        ("🙂 Presciso renovar o contato antes que ele vença.", [
            note("Presciso", "preciso"),
            note("contato", "contrato", kind="context", reason_pt="O texto fala de algo a vencer."),
        ], "🙂 preciso renovar o contrato antes que ele vença."),
    ],
)
def test_marks_the_exact_original_spans_for_typos_and_context(text, interpretations, revised):
    marks, readings = parse_source_review(text, {"ambiguous": False, "readings": [], "interpretations": interpretations})

    assert len(marks) == 2
    assert {item.kind for item in marks} == {"context", "typo"}
    starts = [item.start for item in marks]
    assert starts == sorted(starts)
    for item in marks:
        assert text[item.start:item.end] == item.original
    assert readings == (SourceReading("", revised),)


def test_grounds_repeated_words_in_source_quotes_and_drops_unverifiable_notes():
    text = "Renove o contato que venceu. O contato do gerente mudou."
    marks, readings = parse_source_review(text, {
        "ambiguous": False,
        "readings": [],
        "interpretations": [
            note("contato", "contrato", kind="context", reason_pt="Algo venceu.", source_quote="contato que venceu"),
            note("contato", "contrato", kind="context", reason_pt="Não está localizado."),
            note("contato", "contrato", kind="context", reason_pt="A citação é falsa.", source_quote="contato do cliente"),
            note("tato", "teste"),
            note("contrato", "contato"),
            note("mudou", "mudança", kind="context"),
            note("gerente", "gerente"),
            note("gerente", "mesa", kind="context", reason_pt="Troca sem relação ortográfica."),
            note("Renove o contato", "Renove o contrato", kind="context", reason_pt="Grifo amplo demais."),
        ],
    })

    assert [(item.start, item.original) for item in marks] == [(text.index("contato"), "contato")]
    assert readings[0].text == "Renove o contrato que venceu. O contato do gerente mudou."


def test_keeps_distinct_readings_in_the_source_language():
    _, readings = parse_source_review("I saw her duck.", {
        "ambiguous": True,
        "interpretations": [], "readings": [
            {"reading_pt": "O animal", "source_text": "I saw the duck that belongs to her."},
            {"reading_pt": "O movimento", "source_text": "I saw her bend down."},
        ],
    })

    assert readings == (
        SourceReading("O animal", "I saw the duck that belongs to her."),
        SourceReading("O movimento", "I saw her bend down."),
    )


def test_ignores_extra_readings_when_the_source_has_one_meaning():
    text = "She found her keys."
    _, readings = parse_source_review(text, {
        "ambiguous": False, "interpretations": [],
        "readings": [{"reading_pt": "Encontrou as chaves", "source_text": text}],
    })

    assert readings == (SourceReading("", text),)


def test_drops_readings_that_discard_a_repair_marked_as_shared():
    _, readings = parse_source_review("I need to meat my manger.", {
        "ambiguous": True,
        "interpretations": [note("meat", "meet"), note("manger", "manager")],
        "readings": [
            {"reading_pt": "Encontro", "source_text": "I need to meet my manager."},
            {"reading_pt": "Movimento", "source_text": "I need to bend down."},
        ],
    })

    assert readings == (SourceReading("", "I need to meet my manager."),)


@pytest.mark.parametrize("choices", [
    [{"reading_pt": "O animal", "source_text": "I saw the duck."}],
    [
        {"reading_pt": "O animal", "source_text": "I saw the duck."},
        {"reading_pt": "O movimento", "source_text": "I saw the duck."},
    ],
    [{"reading_pt": "O animal", "source_text": " "}],
])
def test_rejects_a_partial_or_indistinguishable_choice(choices):
    with pytest.raises(ValueError):
        parse_source_review("I saw her duck.", {"ambiguous": True, "interpretations": [], "readings": choices})
