"""Prepared answers for rehearsing speech and playback without Gemini."""
from __future__ import annotations

import re
import unicodedata

from .models import Language

REPLIES = {
    "rw": {
        "hello": "Muraho neza! Nishimiye kuganira nawe.",
        "name": "Muraho neza! Nitwa Nshuti.",
        "can": "Ubu ndi mu myitozo. Nshobora kumva no kuvuga mu Kinyarwanda.",
        "thanks": "Urakoze nawe!",
        "fallback": "Ubu ndi mu myitozo. Gerageza kumbaza uti: Witwa nde?",
    },
    "en": {
        "hello": "Hello! I'm glad to meet you.",
        "name": "My name is Nshuti. I'm a robot assistant for Kinyarwanda and English.",
        "can": "I'm in rehearsal mode. You can ask my name, greet me, or ask what I can do.",
        "thanks": "You're welcome!",
        "fallback": "I'm using prepared answers for this rehearsal. Try asking, What's your name?",
    },
}
RW_INTENTS = {
    # Public STT can split "Muraho neza" into the following three words.
    "hello": ("muraho neza", "muri aho neza", "mwaramutse neza", "mwiriwe neza",
              "muraho", "mwaramutse", "mwiriwe"),
    "name": ("witwa nde", "witwa nde se", "uri nde"),
    "thanks": ("urakoze", "murakoze", "urakoze cyane", "murakoze cyane"),
    "can": ("ukora iki", "ushobora gukora iki", "ni iki ushobora gukora"),
    "likes": ("ukunda iki", "ukunda iki se", "ni iki ukunda"),
    "mind": ("uratekereza iki", "utekereza iki"),
}
EN_REHEARSAL_INTENTS = {
    "hello": ("hello", "hi", "hey"), "name": ("your name", "who are you"),
    "can": ("what can you do",), "thanks": ("thank you", "thanks"),
}

LIVE_CAPABILITIES = {
    "rw": ("Twaganira mu Kinyarwanda cyangwa mu Cyongereza. "
           "Nshobora kugusobanurira ibintu no kugushakira amakuru."),
    "en": ("We can talk in English or Kinyarwanda. I can explain things, "
           "work through a question with you, or look up information."),
}

SMALL_TALK = {
    "rw": {
        "likes": "Nkunda ibiganiro nk'ibi! Ni iki wowe ukunda kuganiraho?",
        "mind": "Niteguye kukumva. Ni iki ushaka ko tuganiraho?",
    },
    "en": {
        "likes": "I enjoy helping people figure things out. What do you like talking about?",
        "mind": "I'm curious about what brought you here. What's on your mind today?",
    },
}

VENUE = {
    "rw": {
        "exhibition": "Imurikagurisha ribera mu cyumba cya mbere ibumoso.",
        "help": "Baza umukozi uri aho bakirira abantu. Arakuyobora.",
        "prompt": "Muri uru rugero, wambaza aho imurikagurisha ribera cyangwa uwagufasha.",
        "route": ("Aho bakirira abantu", "Ibumoso", "Icyumba cya mbere"),
    },
    "en": {
        "exhibition": "From reception, turn left. The exhibition is in the first room.",
        "help": "Ask the person at the reception desk. They can show you the way.",
        "prompt": "In this demo, ask me where the exhibition is or who can help you.",
        "route": ("Reception", "Turn left", "First room"),
    },
}


def venue_reply(text: str, language: str) -> tuple[str, Language, list[str]]:
    """A fictional visitor exercise. Never infer directions outside this mode."""
    words = set(re.findall(r"\w+", text.casefold()))
    english = words & {"the", "where", "exhibition", "who", "help", "staff", "directions"}
    selected: Language = "en" if language == "en" or (language == "auto" and english) else "rw"
    venue = VENUE[selected]
    if words & {"help", "staff", "wamfasha", "uwamfasha", "umukozi", "ubufasha", "nyobora"}:
        return venue["help"], selected, []
    if words & {"exhibition", "imurikagurisha", "ribera", "directions"}:
        return venue["exhibition"], selected, list(venue["route"])
    return venue["prompt"], selected, []


FIXED_VOICE_REPLIES = set(LIVE_CAPABILITIES.values()) | {
    line for venue in VENUE.values() for line in venue.values() if isinstance(line, str)
} | {
    replies[intent] for replies in REPLIES.values() for intent in ("hello", "name", "thanks")
} | {line for replies in SMALL_TALK.values() for line in replies.values()}


def _standalone_intent(message: str, phrases: dict[str, tuple[str, ...]]) -> str | None:
    remainder = message
    for greeting in phrases["hello"]:
        if message.startswith(greeting + " "):
            remainder = message[len(greeting) + 1:]
            break
    for intent, variants in phrases.items():
        if message in variants or remainder in variants:
            return intent
    return None


QUICK_PHRASES = {
    "rw": RW_INTENTS,
    "en": {
        "hello": ("hello", "hi", "hey"),
        "name": ("what s your name", "what is your name", "who are you"),
        "thanks": ("thanks", "thank you", "thank you very much"),
        "can": ("what can you do", "what can you help me with"),
        "likes": ("what do you like", "what do you enjoy"),
        "mind": ("what s on your mind", "whats on your mind", "what is on your mind"),
    },
}


def quick_reply(text: str, language: str) -> tuple[str, Language] | None:
    """Answer standalone greetings, thanks, and introductions without a network call."""
    normalized = " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold()))
    for selected in ("rw", "en"):
        if language not in ("auto", selected):
            continue
        intent = _standalone_intent(normalized, QUICK_PHRASES[selected])
        if intent in SMALL_TALK[selected]:
            return SMALL_TALK[selected][intent], selected
        if intent == "can":
            return LIVE_CAPABILITIES[selected], selected
        if intent:
            return REPLIES[selected][intent], selected
    return None


def short_answers() -> dict:
    """Only whole, standalone questions are eligible for a browser-local answer."""
    result = {}
    for lang, groups in QUICK_PHRASES.items():
        for variants in groups.values():
            for phrase in variants:
                answer = quick_reply(phrase, lang)
                if answer:
                    result[phrase] = {"reply": answer[0], "language": lang}
    for greeting in ("muraho neza", "muri aho neza"):
        result[greeting + " witwa nde"] = result["witwa nde"]
    return result


def rehearsal_reply(text: str, language: Language) -> str:
    normalized = " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold()))
    if language == "rw":
        intent = _standalone_intent(normalized, RW_INTENTS)
        return REPLIES["rw"].get(intent, REPLIES["rw"]["fallback"])
    for intent in ("name", "can", "thanks", "hello"):
        if any(f" {phrase} " in f" {normalized} " for phrase in EN_REHEARSAL_INTENTS[intent]):
            return REPLIES["en"][intent]
    return REPLIES["en"]["fallback"]
