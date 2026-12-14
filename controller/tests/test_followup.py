"""When a reply is asking something (em_followup), the widening of HA's own rule."""
import em_followup as F


def test_a_question_near_the_end_counts_even_without_a_final_question_mark():
    assert F.asks_question("Was soll ich abspielen? Nennen Sie mir einen Künstler, ein Album oder einen Titel, "
                           "dann starte ich es auf dem Küchenlautsprecher.")
    assert F.asks_question("Which room? Say the name.")
    assert F.asks_question("Wie heißt das Lied?")
    assert F.asks_question("Welches Zimmer？")                    # full-width
    assert F.asks_question("ما اسم الأغنية؟")                      # Arabic


def test_statements_and_empty_text_do_not_count():
    for text in ("", "It is noon.", "Timer für 20 Sekunden gestartet", None):
        assert not F.asks_question(text), text


def test_a_question_raised_long_before_the_end_has_been_answered():
    assert not F.asks_question("Is it raining? " + "It is dry today. " * 40)


def test_a_question_mark_in_a_web_address_is_not_a_question():
    assert not F.asks_question("See https://example.com/a?b=1 for details.")
