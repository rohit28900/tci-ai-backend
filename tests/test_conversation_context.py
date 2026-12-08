from app.services.conversation_context import SUMMARY_CHARS, build_context


def test_summary_uses_older_questions_only_and_deduplicates():
    recent, summary = build_context([
        "Latest", "Earlier", "Repeated", "Older benefits question",
        "Older  benefits question", "REPEATED", "Oldest leave question",
    ])
    assert recent == ["Repeated", "Earlier", "Latest"]
    assert summary == "Oldest leave question\nOlder benefits question"


def test_summary_is_bounded_and_short_chat_has_none():
    assert build_context(["First turn"]) == (["First turn"], "")
    _, summary = build_context(["latest"] * 3 + [str(i) + "x" * 1000 for i in range(10)])
    assert 0 < len(summary) <= SUMMARY_CHARS
    assert all(len(line) <= 160 for line in summary.splitlines())
