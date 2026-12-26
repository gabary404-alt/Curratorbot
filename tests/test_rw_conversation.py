import pytest

from currator.kinyarwanda import recognition_disagrees
from currator.rehearsal import LIVE_CAPABILITIES, REPLIES, quick_reply, rehearsal_reply


@pytest.mark.parametrize(
    ("message", "intent"),
    [
        ("Muraho neza!", "hello"),
        ("Mwaramutse neza!", "hello"),
        ("Mwiriwe neza! Witwa nde?", "name"),
        ("Mwaramutse! Witwa nde se?", "name"),
        ("Uri nde?", "name"),
        ("Ukora iki?", "can"),
        ("Murakoze cyane.", "thanks"),
    ],
)
def test_standalone_kinyarwanda_intents_in_both_modes(message, intent):
    rehearsal = REPLIES["rw"][intent]
    live = LIVE_CAPABILITIES["rw"] if intent == "can" else rehearsal
    assert rehearsal_reply(message, "rw") == rehearsal
    assert quick_reply(message, "auto") == (live, "rw")


@pytest.mark.parametrize(
    "message",
    [
        "Muraho! Ese uzi aho Nyabihu iherereye?",
        "Murakoze. Mbwira muri make icyo USB ikora.",
        "Andika interuro irimo amagambo 'witwa nde'.",
    ],
)
def test_rehearsal_does_not_take_embedded_words_as_the_whole_request(message):
    assert rehearsal_reply(message, "rw") == REPLIES["rw"]["fallback"]
    assert quick_reply(message, "rw") is None


def test_english_greeting_with_name_question_still_works():
    assert rehearsal_reply("Hi, what's your name?", "en") == REPLIES["en"]["name"]
    assert quick_reply("Hi, what's your name?", "auto") == (REPLIES["en"]["name"], "en")


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("Dufite imyembe cumi nʼibiri hano.", "Dufite imyembe cumi n'ibiri hano.", False),
        ("Dufite imyembe cumi n’ibiri hano.", "Dufite imyembe cumi n'itatu hano.", True),
        ("Turahura mu gitondo saa 7:30 ejo.", "Turahura mu gitondo saa 7 30 ejo.", True),
        ("Turahura mu gitondo saa 7:30 ejo.", "Turahura mu gitondo saa 7 : 30 ejo.", False),
        ("Ejo ndajya i nyabihu gusura inshuti.", "Ejo ndajya i rutsiro gusura inshuti.", True),
    ],
)
def test_recognition_preserves_meaningful_name_and_quantity_differences(first, second, expected):
    assert recognition_disagrees(first, second) is expected
