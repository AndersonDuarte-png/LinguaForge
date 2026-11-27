import io
import json

import pytest

from linguaforge.chats import AssistantMessage, Chat, UserMessage
from linguaforge.llama_cpp import (
    LlamaCppTranslationError,
    LlamaCppTranslator,
    LlamaCppTutor,
    LlamaCppTutorError,
    TutorResponseRejected,
    TranslationResponseRejected,
)
from linguaforge.tutor import TutorRequest, TutorResponse
from linguaforge.translation import TranslationRequest


class FakeHttpResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()


def server_response(**fields):
    return FakeHttpResponse(
        json.dumps({"choices": [{"message": {"content": json.dumps(fields)}}]}).encode()
    )


@pytest.fixture
def tutor_request():
    return TutorRequest(message="Yesterday I go to school.")


@pytest.fixture
def valid_fields():
    return {
        "corrected_text": "Yesterday I went to school.",
        "explanation_pt": "Use 'went' para falar de ontem.",
        "meaning_pt": "Você conta que foi à escola no dia anterior.",
        "reply_en": "What did you learn at school?",
    }


def test_sends_the_tutor_contract_to_the_local_server(monkeypatch, tutor_request, valid_fields):
    calls = []

    def fake_urlopen(http_request, timeout):
        calls.append((http_request, timeout))
        return server_response(**valid_fields)

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)

    response = LlamaCppTutor(base_url="http://127.0.0.1:18080/").respond(tutor_request)

    http_request, timeout = calls[0]
    payload = json.loads(http_request.data)
    assert response.corrected_text == valid_fields["corrected_text"]
    assert response.meaning_pt == valid_fields["meaning_pt"]
    assert http_request.full_url == "http://127.0.0.1:18080/v1/chat/completions"
    assert timeout == 180
    assert payload["messages"][1]["content"] == tutor_request.message
    assert payload["response_format"]["schema"]["required"] == [
        "corrected_text",
        "explanation_pt",
        "meaning_pt",
        "reply_en",
    ]


def test_preserves_unicode_in_tutor_input_and_portuguese_feedback(monkeypatch):
    original = "I’m go for a walk with João in São Paulo. 🙂"
    fields = {
        "corrected_text": "I’m going for a walk with João in São Paulo. 🙂",
        "explanation_pt": "Use ‘going’ após ‘I’m’ para indicar uma ação em andamento.",
        "meaning_pt": "Você vai caminhar com João em São Paulo — ótimo! 🙂",
        "reply_en": "",
    }

    def fake_urlopen(request, timeout):
        assert json.loads(request.data)["messages"][-1]["content"] == original
        envelope = {"choices": [{"message": {"content": json.dumps(fields, ensure_ascii=False)}}]}
        return FakeHttpResponse(json.dumps(envelope, ensure_ascii=False).encode("utf-8"))

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)

    response = LlamaCppTutor().respond(TutorRequest(original), include_reply=False)

    assert response == TutorResponse(**fields)


@pytest.mark.parametrize(
    "earlier,review",
    [
        (None, None),
        ("I go for a walk most mornings.", None),
        ("I use a timer to cook dinner.", {"reading": "duration", "evidence": "I use a stopwatch."}),
        ("I have a good time on my walks.", {"reading": "activity", "evidence": "I have a good time on my walks."}),
    ],
)
def test_flags_an_uncertain_timing_repair_even_with_reply_off(monkeypatch, earlier, review):
    history = ()
    replies = []
    if earlier is not None:
        history = (UserMessage(chat_id=Chat().id, text=earlier),)
    if review is not None:
        replies.append(server_response(**review))
    replies.append(server_response(
        corrected_text="I take short walks, I like to time them.",
        explanation_pt="‘To’ é um artigo que acompanha ‘time’.",
        meaning_pt="Você gosta de cronometrar suas caminhadas.",
        reply_en="",
    ))
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(json.loads(request.data))
        return replies.pop(0)

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)

    response = LlamaCppTutor().respond(
        TutorRequest("I do short walking, I like time it"), history=history, include_reply=False
    )

    assert response.corrected_text == "I take short walks. I like to time them."
    assert response.meaning_pt == "Você gosta da atividade em si ou de cronometrar quanto tempo ela dura?"
    assert response.explanation_pt.startswith("Uma possibilidade")
    assert "‘like to time’" in response.explanation_pt and "artigo" not in response.explanation_pt
    assert response.reply_en == ""
    assert len(calls) == (1 if review is None else 2)


@pytest.mark.parametrize(
    "reading,earlier,clarified_clause,correction,meaning",
    [
        ("activity", "I enjoy the walks and never time them.", "I like it",
         "I take short walks, and I like them.", "Você gosta de fazer caminhadas curtas."),
        ("duration", "I use a stopwatch on each walk.", "I like to time it",
         "I take short walks, and I like to time them.", "Você gosta de cronometrar suas caminhadas curtas."),
    ],
)
def test_keeps_a_timing_reading_supported_by_the_learners_history(
    monkeypatch, reading, earlier, clarified_clause, correction, meaning
):
    history = (UserMessage(chat_id=Chat().id, text=earlier),)
    replies = [
        server_response(reading=reading, evidence=earlier),
        server_response(corrected_text=correction, explanation_pt="O contexto esclarece o sentido.",
                        meaning_pt=meaning, reply_en=""),
    ]
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(json.loads(request.data))
        return replies.pop(0)

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)

    response = LlamaCppTutor().respond(
        TutorRequest("I do short walking, I like time it"), history=history, include_reply=False
    )

    assert response.corrected_text == correction
    assert response.meaning_pt == meaning
    assert calls[-1]["messages"][-1]["content"] == f"I do short walking, {clarified_clause}"
    assert not replies


def test_does_not_treat_time_it_takes_as_the_timing_ambiguity(monkeypatch):
    original = "I like time it takes to make tea."
    history = (UserMessage(chat_id=Chat().id, text="I like making tea."),)
    replies = [server_response(
        corrected_text="I like the time it takes to make tea.",
        explanation_pt="Use ‘the time’ para indicar o tempo específico.",
        meaning_pt="Você gosta do tempo que leva para preparar chá.",
        reply_en="",
    )]
    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", lambda *_args, **_kwargs: replies.pop(0))

    response = LlamaCppTutor().respond(TutorRequest(original), history=history, include_reply=False)

    assert response.corrected_text == "I like the time it takes to make tea."
    assert response.meaning_pt == "Você gosta do tempo que leva para preparar chá."


def test_retries_once_after_a_response_fails_validation(monkeypatch, tutor_request, valid_fields):
    responses = [
        server_response(
            corrected_text="BANANA",
            explanation_pt="A frase está correta.",
            meaning_pt="Uma fruta é mencionada.",
            reply_en="What would you like to learn?",
        ),
        server_response(**valid_fields),
    ]
    calls = []

    def fake_urlopen(http_request, timeout):
        calls.append(json.loads(http_request.data))
        return responses.pop(0)

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)

    response = LlamaCppTutor().respond(tutor_request)

    assert response.corrected_text == valid_fields["corrected_text"]
    assert len(calls) == 2
    assert "previous answer was invalid" in calls[1]["messages"][0]["content"]


def test_rejects_the_turn_after_two_invalid_responses(monkeypatch, tutor_request):
    invalid = {
        "corrected_text": "BANANA",
        "explanation_pt": "A frase está correta.",
        "meaning_pt": "Uma fruta é mencionada.",
        "reply_en": "What would you like to learn?",
    }

    monkeypatch.setattr(
        "linguaforge.llama_cpp.urlopen", lambda http_request, timeout: server_response(**invalid)
    )

    with pytest.raises(TutorResponseRejected, match="unrelated"):
        LlamaCppTutor().respond(tutor_request)


def test_rejects_a_malformed_server_response(monkeypatch, tutor_request):
    monkeypatch.setattr(
        "linguaforge.llama_cpp.urlopen",
        lambda http_request, timeout: FakeHttpResponse(b"not json"),
    )

    with pytest.raises(LlamaCppTutorError, match="Could not obtain"):
        LlamaCppTutor().respond(tutor_request)


def test_reports_when_the_local_server_is_available(monkeypatch):
    response = FakeHttpResponse(b'{"status":"ok"}')
    response.status = 200
    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", lambda http_request, timeout: response)

    assert LlamaCppTutor().is_available()


def test_sends_recent_chat_history_with_the_new_tutor_request(monkeypatch, valid_fields):
    chat = Chat()
    history = (
        UserMessage(chat_id=chat.id, text="I goed to work."),
        AssistantMessage(
            chat_id=chat.id,
            response=TutorResponse(
                corrected_text="I went to work.",
                explanation_pt="O passado de 'go' é 'went'.",
                reply_en="How was your day at work?",
            ),
        ),
    )
    calls = []

    def fake_urlopen(http_request, timeout):
        calls.append(json.loads(http_request.data))
        return server_response(**valid_fields)

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)

    LlamaCppTutor().respond(TutorRequest(message="Yesterday I go to school."), history=history)

    assert calls[0]["messages"][1]["content"] == "I goed to work."
    historical_response = json.loads(calls[0]["messages"][2]["content"])
    assert historical_response["reply_en"] == "How was your day at work?"
    assert "meaning_pt" not in historical_response
    assert calls[0]["messages"][3]["content"] == "Yesterday I go to school."


def test_disables_reply_generation_when_requested(monkeypatch, tutor_request, valid_fields):
    fields_without_reply = {**valid_fields, "reply_en": ""}
    calls = []

    def fake_urlopen(http_request, timeout):
        calls.append(json.loads(http_request.data))
        return server_response(**fields_without_reply)

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)

    response = LlamaCppTutor().respond(tutor_request, include_reply=False)

    assert response.reply_en == ""
    assert response.meaning_pt == valid_fields["meaning_pt"]
    assert "Do not continue the conversation" in calls[0]["messages"][0]["content"]
    assert calls[0]["response_format"]["schema"]["properties"]["reply_en"] == {"type": "string", "const": ""}


def test_retries_when_the_model_omits_meaning_with_reply_disabled(monkeypatch, tutor_request, valid_fields):
    complete = {**valid_fields, "reply_en": ""}
    missing_meaning = {key: value for key, value in complete.items() if key != "meaning_pt"}
    responses = iter((missing_meaning, complete))
    monkeypatch.setattr(
        "linguaforge.llama_cpp.urlopen",
        lambda http_request, timeout: server_response(**next(responses)),
    )

    response = LlamaCppTutor().respond(tutor_request, include_reply=False)

    assert response.meaning_pt == complete["meaning_pt"]
    assert response.reply_en == ""


def test_reports_no_edit_without_repeating_a_misleading_grammar_explanation(monkeypatch):
    original = "I saw her duck."
    meaning = "Você viu o pato dela ou a viu se abaixar?"
    monkeypatch.setattr(
        "linguaforge.llama_cpp.urlopen",
        lambda http_request, timeout: server_response(
            corrected_text=original,
            explanation_pt="Troquei um substantivo por um verbo.",
            meaning_pt=meaning,
            reply_en="",
        ),
    )

    response = LlamaCppTutor().respond(TutorRequest(original), include_reply=False)

    assert response.corrected_text == original
    assert response.explanation_pt == "A frase foi mantida."
    assert response.meaning_pt == meaning


def test_keeps_a_swear_word_in_the_correction_and_its_explanation_of_meaning(monkeypatch):
    original = "That were fucking awesome!"
    corrected = "That was fucking awesome!"
    meaning = "Você demonstra muito entusiasmo; 'fucking' intensifica o elogio em um tom informal."

    def fake_urlopen(http_request, timeout):
        payload = json.loads(http_request.data)
        assert payload["messages"][-1]["content"] == original
        return server_response(
            corrected_text=corrected, explanation_pt="Com 'that', use 'was'.", meaning_pt=meaning, reply_en="",
        )

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)

    response = LlamaCppTutor().respond(TutorRequest(original), include_reply=False)

    assert response.corrected_text == corrected
    assert response.meaning_pt == meaning
    assert response.reply_en == ""


def test_translates_a_text_without_sending_chat_history(monkeypatch):
    calls = []

    def fake_urlopen(http_request, timeout):
        calls.append(json.loads(http_request.data))
        if len(calls) == 1:
            return server_response(ambiguous=False, interpretations=[], readings=[])
        return server_response(translations=["Como você está?"], interpretation_pt="Saudação informal.")

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)

    response = LlamaCppTranslator().translate(
        TranslationRequest(text="How are you?", source_language="en", target_language="pt")
    )

    assert response.translation == "Como você está?"
    assert len(calls) == 2
    for call in calls:
        assert len(call["messages"]) == 2
        assert "Source language: en." in call["messages"][1]["content"]
    assert "interpretations" in calls[0]["response_format"]["schema"]["required"]
    assert "translations" in calls[1]["response_format"]["schema"]["required"]


def test_translates_the_anchored_source_reading_instead_of_the_typo(monkeypatch):
    translations = []

    def fake_urlopen(http_request, timeout):
        payload = json.loads(http_request.data)
        if "readings" in payload["response_format"]["schema"]["required"]:
            return server_response(ambiguous=False, readings=[], interpretations=[
                {"original": "walet", "interpreted_as": "wallet", "kind": "typo", "reason_pt": "", "source_quote": ""},
            ])
        translations.append(json.loads(payload["messages"][1]["content"].split("\n\n", 1)[1]))
        return server_response(translations=["Esqueci minha carteira em casa."], interpretation_pt="")

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)

    response = LlamaCppTranslator().translate(TranslationRequest("I forgot my walet at home.", "en", "pt"))

    assert translations == [["I forgot my wallet at home."]]
    assert response.interpretations[0].original == "walet"
    assert response.translation == "Esqueci minha carteira em casa."


@pytest.mark.parametrize(
    "source,target,text,translated",
    [
        ("pt", "en", "Que merda, perdi o ônibus.", "Shit, I missed the bus."),
        ("en", "pt", "That was fucking awesome!", "Isso foi bom pra caralho!"),
    ],
)
def test_keeps_profanity_when_passing_the_source_review_to_translation(monkeypatch, source, target, text, translated):
    def fake_urlopen(http_request, timeout):
        payload = json.loads(http_request.data)
        content = payload["messages"][1]["content"].split("\n\n", 1)[1]
        if "readings" in payload["response_format"]["schema"]["required"]:
            assert content == text
            return server_response(ambiguous=False, interpretations=[], readings=[])
        assert json.loads(content) == [text]
        return server_response(translations=[translated], interpretation_pt="")

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)

    response = LlamaCppTranslator().translate(TranslationRequest(text, source, target))

    assert response.translation == translated
    assert response.interpretations == ()


def test_rejects_a_malformed_translation_response(monkeypatch):
    monkeypatch.setattr(
        "linguaforge.llama_cpp.urlopen",
        lambda http_request, timeout: server_response(translation="Olá"),
    )

    with pytest.raises(LlamaCppTranslationError, match="Could not obtain"):
        LlamaCppTranslator().translate(
            TranslationRequest(text="Hello", source_language="en", target_language="pt")
        )


def test_retries_an_incomplete_set_of_translation_choices(monkeypatch):
    animal = {"reading_pt": "O animal", "source_text": "I saw her pet duck."}
    movement = {"reading_pt": "O movimento", "source_text": "I saw her bend down."}
    responses = iter(([animal], [animal, movement]))
    calls = []

    def fake_urlopen(http_request, timeout):
        calls.append(json.loads(http_request.data))
        if len(calls) < 3:
            return server_response(ambiguous=True, interpretations=[], readings=next(responses))
        return server_response(translations=["Eu vi o pato dela.", "Eu a vi se abaixar."], interpretation_pt="")

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)

    response = LlamaCppTranslator().translate(TranslationRequest("I saw her duck.", "en", "pt"))

    assert [item.translation for item in response.alternatives] == ["Eu vi o pato dela.", "Eu a vi se abaixar."]
    assert response.translation == ""
    assert "complete valid JSON" in calls[1]["messages"][0]["content"]


@pytest.mark.parametrize("adapter", ["tutor", "translator"])
@pytest.mark.parametrize("body", [
    [],
    {"choices": []},
    {"choices": None},
    {"choices": [None]},
    {"choices": [{"message": {"content": None}}]},
    {"choices": [{"message": {"content": "[]"}}]},
    {"choices": [{"message": {"content": "null"}}]},
])
def test_rejects_malformed_envelopes_without_uncaught_errors(monkeypatch, adapter, body):
    monkeypatch.setattr(
        "linguaforge.llama_cpp.urlopen",
        lambda request, timeout: FakeHttpResponse(json.dumps(body).encode()),
    )
    if adapter == "tutor":
        with pytest.raises(TutorResponseRejected):
            LlamaCppTutor().respond(TutorRequest("Hello!"))
    else:
        with pytest.raises(TranslationResponseRejected):
            LlamaCppTranslator().translate(TranslationRequest("Hello!", "en", "pt"))


def test_retries_malformed_json_once_then_accepts_valid_response(monkeypatch, tutor_request, valid_fields):
    responses = [FakeHttpResponse(b"not json"), server_response(**valid_fields)]
    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", lambda request, timeout: responses.pop(0))

    assert LlamaCppTutor().respond(tutor_request).corrected_text == valid_fields["corrected_text"]
    assert not responses


@pytest.mark.parametrize("adapter", ["tutor", "translator"])
def test_rejects_truncated_output_even_when_json_is_valid(monkeypatch, adapter, valid_fields):
    fields = valid_fields if adapter == "tutor" else {"ambiguous": False, "interpretations": [], "readings": []}
    body = {"choices": [{"finish_reason": "length", "message": {"content": json.dumps(fields)}}]}
    monkeypatch.setattr(
        "linguaforge.llama_cpp.urlopen", lambda request, timeout: FakeHttpResponse(json.dumps(body).encode())
    )
    if adapter == "tutor":
        with pytest.raises(TutorResponseRejected):
            LlamaCppTutor().respond(TutorRequest("Yesterday I go to school."))
    else:
        with pytest.raises(TranslationResponseRejected):
            LlamaCppTranslator().translate(TranslationRequest("Hello", "en", "pt"))


def test_rejects_empty_translation_but_allows_empty_interpretation(monkeypatch):
    translated = "  "

    def fake_urlopen(http_request, timeout):
        payload = json.loads(http_request.data)
        if "readings" in payload["response_format"]["schema"]["required"]:
            return server_response(ambiguous=False, interpretations=[], readings=[])
        return server_response(translations=[translated], interpretation_pt="")

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)
    with pytest.raises(TranslationResponseRejected):
        LlamaCppTranslator().translate(TranslationRequest("Hello", "en", "pt"))

    translated = "Olá"
    assert LlamaCppTranslator().translate(TranslationRequest("Hello", "en", "pt")).translation == "Olá"


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"status":"loading"}'])
def test_health_check_requires_ready_model_with_short_timeout(monkeypatch, body):
    def fake_urlopen(request, timeout):
        assert timeout == 3
        response = FakeHttpResponse(body)
        response.status = 200
        return response

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)
    assert not LlamaCppTutor().is_available()


def test_does_not_retry_connection_failure(monkeypatch, tutor_request):
    calls = []

    def fail(request, timeout):
        calls.append(request)
        raise ConnectionResetError("connection closed")

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fail)
    with pytest.raises(LlamaCppTutorError) as captured:
        LlamaCppTutor().respond(tutor_request)
    assert not isinstance(captured.value, TutorResponseRejected)
    assert len(calls) == 1
    assert not LlamaCppTutor().is_available()


def test_keeps_only_last_twelve_history_messages(monkeypatch, valid_fields, tutor_request):
    chat = Chat()
    history = tuple(UserMessage(chat_id=chat.id, text=f"Message {i}") for i in range(20))
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(json.loads(request.data))
        return server_response(**valid_fields)

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)
    LlamaCppTutor().respond(tutor_request, history=history)
    assert len(calls[0]["messages"]) == 14
    assert calls[0]["messages"][1]["content"] == "Message 8"
    assert calls[0]["messages"][-1]["content"] == tutor_request.message


def test_rejects_reply_when_disabled_even_if_server_ignores_schema(monkeypatch, tutor_request, valid_fields):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(json.loads(request.data))
        return server_response(**valid_fields)

    monkeypatch.setattr("linguaforge.llama_cpp.urlopen", fake_urlopen)
    with pytest.raises(TutorResponseRejected, match="must be empty"):
        LlamaCppTutor().respond(tutor_request, include_reply=False)
    assert len(calls) == 2
