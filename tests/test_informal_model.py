"""Avaliação opcional com o Qwen local. Defina LINGUAFORGE_TEST_MODEL_URL para executar."""

import os
import re

import pytest

from linguaforge.llama_cpp import LlamaCppTranslator, LlamaCppTutor
from linguaforge.translation import TranslationRequest
from linguaforge.tutor import TutorRequest


@pytest.fixture(scope="module")
def model_url():
    url = os.environ.get("LINGUAFORGE_TEST_MODEL_URL")
    if not url:
        pytest.skip("Defina LINGUAFORGE_TEST_MODEL_URL para usar o modelo local.")
    return url


@pytest.mark.parametrize(
    "text,corrected,include_reply",
    [
        ("That was fucking awesome!", "That was fucking awesome!", False),
        ("That were fucking awesome!", "That was fucking awesome!", True),
    ],
)
def test_qwen_preserves_the_tutors_informal_register(model_url, text, corrected, include_reply):
    response = LlamaCppTutor(base_url=model_url).respond(TutorRequest(text), include_reply=include_reply)

    assert response.corrected_text == corrected
    assert bool(response.reply_en) == include_reply
    assert re.search(r"intens|ênfase|enfat|reforç|entusias", response.meaning_pt or "", re.IGNORECASE), response.meaning_pt


@pytest.mark.parametrize("include_reply", [False, True])
def test_qwen_repairs_the_whole_walk_sentence_and_asks_about_timing(model_url, include_reply):
    response = LlamaCppTutor(base_url=model_url).respond(
        TutorRequest("I do short walking, I like time it"), include_reply=include_reply
    )

    assert re.search(r"\b(?:take|go for) short walks(?:[.;]|,? and)\s", response.corrected_text, re.IGNORECASE), response
    assert response.explanation_pt.startswith("Uma possibilidade")
    assert "cronometrar" in (response.meaning_pt or "") and (response.meaning_pt or "").endswith("?")
    assert bool(response.reply_en) == include_reply


@pytest.mark.parametrize(
    "source,target,text,expected,excluded",
    [
        ("pt", "en", "Que merda, perdi o ônibus.", r"\bshit\b.*\bmissed\b.*\bbus\b", r"\*|\bfuck\b"),
        ("en", "pt", "That was fucking awesome!", r"\b(?:caralho|porra|fod[ao])\b", r"\*"),
        (
            "en", "pt", "Dude, that was sick!",
            r"irad|maneir|incrível|sensacional|demais|muito bom|\bshow\b", r"doente|caralho|merda|fod[ao]",
        ),
        ("en", "pt", "I feel sick today.", r"doente|mal|enjoad", r"caralho|merda|fod[ao]"),
        ("pt", "en", "Valeu, mano!", r"\b(thanks|thank you|cheers)\b.*\b(bro|dude|man|buddy)\b", r"fuck|shit|damn"),
    ],
)
def test_qwen_translates_the_tone_and_intensity_in_context(model_url, source, target, text, expected, excluded):
    response = LlamaCppTranslator(base_url=model_url).translate(TranslationRequest(text, source, target))

    assert not response.alternatives, response
    assert not response.interpretations, response
    assert re.search(expected, response.translation, re.IGNORECASE), response.translation
    assert not re.search(excluded, response.translation, re.IGNORECASE), response.translation
