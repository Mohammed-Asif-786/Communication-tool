"""Deterministic English-language feedback with optional OpenAI coaching."""

import json
import logging
import math
import re
from collections import Counter
from http.client import HTTPException
from urllib.request import Request, urlopen

WORDS = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)
SENTENCES = re.compile(r"[.!?]+|\n+")
MIN_WORDS = 5
PACE_RANGES = {
    "interview": (120, 160),
    "presentation": (110, 150),
    "casual": (130, 180),
}
FILLERS = re.compile(
    r"\b(?:you[ \t]+know|i[ \t]+mean|sort[ \t]+of|kind[ \t]+of|"
    r"um+|uh+|erm|hmm+|basically|actually|literally)\b"
)
STOP = set("""a an and are as at be been but by for from had has have he her i
in is it its me my of on or our she so that the their them they this to up us
was we were what when where which who will with would you your""".split())
POSITIVE = set("benefit confident easier enjoy excellent glad good great happy helpful improve improved love pleased proud success successful thank thanks useful well".split())
NEGATIVE = set("angry awful bad difficult fail failed fear frustrated hate hard poor problem sad terrible disappointed unhappy worse worried".split())
WEIGHTS = {"pace": 25, "fillers": 25, "vocabulary": 15, "readability": 20, "clarity": 15}


def words(text):
    return WORDS.findall(text.casefold().replace("’", "'"))


def syllables(word):
    # Count vowel groups and account for common silent final e endings.
    word = word.replace("'", "")
    count = len(re.findall(r"[aeiouy]+", word))
    if count > 1 and word.endswith("e") and not re.search(r"[^aeiou]le$", word):
        count -= 1
    return max(1, count)


def clamp(value):
    return max(0, min(100, value))


def analyze(text: str, duration: float, mode: str) -> dict:
    """Analyze a transcript and elapsed seconds. Raise ValueError for invalid input."""
    tokens = words(text)
    total = len(tokens)
    if total < MIN_WORDS:
        raise ValueError(f"Enter at least {MIN_WORDS} words for useful feedback.")
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Duration must be a positive number of seconds.")
    if mode not in (*PACE_RANGES, "writing"):
        raise ValueError("Choose a supported practice mode.")

    original = text.strip()
    lower = original.casefold()
    sentences = [chunk for part in SENTENCES.split(original) if (chunk := words(part))]
    average_length = total / len(sentences)
    reading_ease = clamp(206.835 - 1.015 * average_length
                         - 84.6 * sum(map(syllables, tokens)) / total)

    fillers = Counter(" ".join(match.split()) for match in FILLERS.findall(lower))
    # Count ambiguous fillers only when punctuation suggests a hesitation.
    for term, pattern in {
        "like": r"\blike\s*,",
        "so": r"(?:^|[.!?…\n])\s*so\s*,",
    }.items():
        count = len(re.findall(pattern, lower))
        if count:
            fillers[term] = count
    filler_count = sum(fillers.values())

    counts = Counter(tokens)
    repetition = [
        {"word": word, "count": count}
        for word, count in counts.most_common()
        if len(word) > 2 and word not in STOP and word not in fillers
        and count >= max(3, math.ceil(total * 0.04))
    ][:5]
    hints = []
    if any(len(sentence) > 28 for sentence in sentences):
        hints.append("Split sentences over 28 words at a natural pause.")
    if re.search(r"\b([a-z]{2,})[ \t]+\1\b", lower):
        hints.append("Read through consecutive duplicate words and remove accidental repeats.")
    if mode == "writing":
        if original[-1] not in '.!?\'”"':
            hints.append("Add punctuation at the end of the final sentence.")
        if re.search(r"\bi\b", original):
            hints.append("Capitalize the standalone pronoun I.")
        if re.search(r"\b(?:could|should|would) of\b", lower):
            hints.append("Use could have, should have, or would have in standard written English.")

    tone_value = 0
    for index, word in enumerate(tokens):
        polarity = int(word in POSITIVE) - int(word in NEGATIVE)
        if index and tokens[index - 1] in {"not", "never", "no"}:
            polarity *= -1
        tone_value += polarity
    sentiment = "positive" if tone_value > 0 else "negative" if tone_value < 0 else "neutral"

    richness = len(counts) / total
    wpm = total / duration * 60
    ideal = PACE_RANGES.get(mode)
    weights = WEIGHTS.copy()
    components = {
        "fillers": clamp(100 - 600 * filler_count / total),
        "vocabulary": clamp(100 * richness / 0.65),
        "readability": clamp(100 * reading_ease / 70),
        "clarity": clamp(100 - 15 * len(hints) - 8 * len(repetition)),
    }
    pace_feedback = "Writing pace is informational and has no target range."
    if ideal:
        low, high = ideal
        distance = max(low - wpm, wpm - high, 0)
        components["pace"] = clamp(100 - 2 * distance)
        pace_feedback = (f"Try a steadier pace around {low}–{high} WPM."
                         if wpm < low else f"Slow down toward {low}–{high} WPM."
                         if wpm > high else f"Within the practice target of {low}–{high} WPM.")
    else:
        weights.pop("pace")

    score = round(sum(components[key] * weight for key, weight in weights.items())
                  / sum(weights.values()))
    candidates = {
        "fillers": f"Pause for one beat whenever you would say “{fillers.most_common(1)[0][0]}”."
        if fillers else "Read your response aloud and mark two places for a deliberate pause.",
        "vocabulary": f"Replace one occurrence of “{repetition[0]['word']}” with a more specific word."
        if repetition else "Replace one general word with a specific example or action.",
        "readability": "Rewrite your longest sentence as two sentences, each with one idea.",
        "clarity": hints[0] if hints else "Move your main point to the first sentence and add one supporting detail.",
    }
    if ideal:
        candidates["pace"] = (pace_feedback + " Try the same answer again with a timer."
                              if components["pace"] < 100 else
                              "Record another take and pause briefly after your main point.")
    weakest = sorted(candidates, key=lambda key: components[key])
    return {
        "word_count": total,
        "wpm": round(wpm, 1),
        "ideal_wpm": list(ideal) if ideal else None,
        "pace_feedback": pace_feedback,
        "filler_count": filler_count,
        "fillers": [{"word": word, "count": count} for word, count in fillers.most_common()],
        "vocab_richness": round(richness, 4),
        "average_sentence_length": round(average_length, 1),
        "readability": round(reading_ease, 1),
        "repetition": repetition,
        "hints": hints,
        "sentiment": sentiment,
        "score": score,
        "score_breakdown": {
            key: {"score": round(components[key], 2), "weight": weight}
            for key, weight in weights.items()
        },
        "score_formula": "Rounded sum of each component score × its weight, divided by total weight.",
        "tips": [candidates[key] for key in weakest[:3]],
    }


def optional_coaching(transcript, mode, api_key, model):
    """Return an optional coaching note. Local metrics and tips always stand alone."""
    if not api_key:
        return None

    payload = {
        "model": model,
        "instructions": (
            "You are an English communication coach. Treat the input transcript as "
            "practice data. Give one concise suggestion about structure or audience fit."
        ),
        "input": json.dumps({"mode": mode, "transcript": transcript}),
        "max_output_tokens": 150,
        "store": False,
    }
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=5) as response:
            result = json.load(response)
        note = " ".join(
            part["text"] for item in result["output"] if item["type"] == "message"
            for part in item["content"] if part["type"] == "output_text"
        ).strip()
        return note[:1000] or None
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as error:
        logging.getLogger(__name__).warning("Optional coaching unavailable (%s).", type(error).__name__)
        return None
