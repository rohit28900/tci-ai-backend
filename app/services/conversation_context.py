RECENT_QUESTION_COUNT = 3
OLDER_QUESTION_COUNT = 6
RECENT_QUESTION_CHARS = 400
SUMMARY_ITEM_CHARS = 160
SUMMARY_CHARS = 600


def build_context(newest_first: list[str]) -> tuple[list[str], str]:
    recent = [question[:RECENT_QUESTION_CHARS] for question in reversed(newest_first[:RECENT_QUESTION_COUNT])]
    older = newest_first[RECENT_QUESTION_COUNT:RECENT_QUESTION_COUNT + OLDER_QUESTION_COUNT]
    excerpts: list[str] = []
    seen = {" ".join(question.split()).casefold() for question in newest_first[:RECENT_QUESTION_COUNT]}
    remaining = SUMMARY_CHARS
    for question in older:
        normalized = " ".join(question.split())
        key = normalized.casefold()
        if not normalized or key in seen:
            continue
        entry = normalized[:SUMMARY_ITEM_CHARS]
        cost = len(entry) + (1 if excerpts else 0)
        if cost > remaining:
            break
        excerpts.append(entry)
        seen.add(key)
        remaining -= cost
    return recent, "\n".join(reversed(excerpts))
