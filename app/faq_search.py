"""Keyword search over FAQs, tuned to refuse weak matches rather than guess.

Each meaningful query word (stop words removed, light stemming, a few synonyms)
scores 1.0 if it appears in the question and 0.5 if only in the answer. The score is
the average over query words; entries below MIN_SCORE are dropped, and a query of
three or more words must hit the question text, not just the answer. An empty result
is an honest "the FAQs do not cover this", not an error.
"""
import re

MIN_SCORE = 0.5

STOP_WORDS = set(
    """a an the is are was were be been am do does did doing i me my we our you your he she it
    its they them their of to in on at for from by with about as and or but if so than then this that
    these those there here what which who whom when where why how can could would should will shall
    may might must have has had any some much many get got tell know please want need just also us
    alcovia programme program after before during s t ll re ve d
    monday tuesday wednesday thursday friday saturday sunday today tomorrow next""".split()
)

# Each group is a set of interchangeable words or phrases. They are stemmed below.
_SYNONYM_WORDS = [
    {"reschedule", "move", "shift", "postpone", "rebook", "change time"},
    {"refund", "money back"},
    {"long", "duration", "length", "minutes"},
    {"fee", "price", "cost", "pay", "payment", "instalment"},
    {"break", "holiday", "vacation", "christmas", "new year"},
    {"contact", "reach", "message", "talk"},
    {"discount", "offer", "concession"},
    {"miss", "skip", "absent", "no show"},
    {"mentor", "tutor"},
    {"data", "privacy", "private", "protect", "secure", "safe"},
    {"student", "child", "kid", "son", "daughter", "teen"},
    {"method", "option", "mode", "way"},
    {"university", "college", "application"},
    {"pause", "freeze"},
    {"app", "download", "install"},
]


def _stem(word: str) -> str:
    """Strip common English endings until nothing changes ('holidays' -> 'holida')."""
    while True:
        for suffix in ("ing", "ed", "es", "s", "e", "y"):
            if word.endswith(suffix) and len(word) - len(suffix) >= 3:
                word = word[: -len(suffix)]
                break
        else:
            return word


def _tokens(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP_WORDS]


SYNONYMS = [{" ".join(_stem(w) for w in phrase.split()) for phrase in group} for group in _SYNONYM_WORDS]


def _alternatives(token: str) -> set[str]:
    for group in SYNONYMS:
        if token in group:
            return group
    return {token}


def _contains(text_tokens: list[str], alternative: str) -> bool:
    parts = alternative.split()
    if len(parts) == 1:
        return alternative in text_tokens
    n = len(parts)
    return any(text_tokens[i : i + n] == parts for i in range(len(text_tokens) - n + 1))


def _query_units(query: str) -> list[set[str]]:
    """Query words as sets of alternatives; a multi-word synonym ('money back') becomes one unit."""
    tokens = list(dict.fromkeys(_tokens(query)))
    units = []
    for group in SYNONYMS:
        for phrase in (p for p in group if " " in p):
            parts = phrase.split()
            if _contains(tokens, phrase):
                units.append(group)
                tokens = [t for t in tokens if t not in parts]
    return units + [_alternatives(t) for t in tokens]


def search(faqs: list[dict], query: str) -> list[dict]:
    units = _query_units(query)
    if not units:
        return []
    scored = []
    for faq in faqs:
        q_tokens, a_tokens = _tokens(faq["question"]), _tokens(faq["answer"])
        score, question_hits = 0.0, 0
        for alts in units:
            if any(_contains(q_tokens, a) for a in alts):
                score += 1.0
                question_hits += 1
            elif any(_contains(a_tokens, a) for a in alts):
                score += 0.5
        score /= len(units)
        # Long queries must hit the question itself; short keyword queries ("UPI") may hit only the answer.
        if score >= MIN_SCORE and (question_hits or len(units) <= 2):
            scored.append((score, faq["updated_at"], faq))
    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return [faq for _, _, faq in scored]
