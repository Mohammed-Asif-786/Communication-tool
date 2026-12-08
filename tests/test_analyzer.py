import pytest

from analyzer import analyze


def test_short_transcript_is_rejected():
    for text in ("", "Only three words.", "?!"):
        with pytest.raises(ValueError, match="at least 5 words"):
            analyze(text, 10, "interview")


def test_spoken_pace_and_filler_phrases():
    report = analyze("Um, you know, I like tea and coffee.", 4, "interview")
    assert report["word_count"] == 8
    assert report["wpm"] == 120
    assert report["ideal_wpm"] == [120, 160]
    assert report["filler_count"] == 2
    assert {item["word"] for item in report["fillers"]} == {"um", "you know"}
    assert len(set(report["tips"])) == 3


def test_writing_score_is_independent_of_duration():
    text = "I sent the draft this morning. Please share your feedback by Friday."
    fast = analyze(text, 5, "writing")
    slow = analyze(text, 120, "writing")
    assert fast["wpm"] > slow["wpm"]
    assert fast["score"] == slow["score"]
    parts = fast["score_breakdown"]
    assert "pace" not in parts
    weighted = sum(p["score"] * p["weight"] for p in parts.values())
    assert fast["score"] == round(weighted / sum(p["weight"] for p in parts.values()))
