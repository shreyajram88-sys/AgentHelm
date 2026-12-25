"""Deterministic checks of what a text says against the abstracts it relies on.

They compare numbers and a few clear words, not meaning. Each rule prefers to miss a doubtful
sentence, because sending back a correct one costs another model request.
"""

import html
import re
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Any
from urllib.parse import unquote

DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>\[\]]+", re.IGNORECASE)
MAX_FREE_COUNT = 10  # Small counts, such as "3 papers", usually describe the text itself.


def plain(text: str) -> str:
    """Undo encodings and typographic hyphens that would hide a real DOI or number."""
    return re.sub("[\u2010-\u2015\u2212]", "-", html.unescape(unquote(text)))


def paper_text(paper: dict[str, Any]) -> str:
    return f"{paper.get('title') or ''}. {paper.get('abstract') or ''}"


# Numbers

_UNITS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_VALUES = {word: value for value, word in enumerate(_UNITS)}
_VALUES |= {word: value for value, word in zip(range(20, 100, 10), _TENS, strict=True)}
_SCALES = {"hundred": 100, "thousand": 1000, "million": 10**6, "billion": 10**9}
_WORD = "|".join([*_VALUES, *_SCALES])
_SPELLED = re.compile(
    rf"\b(?:{'|'.join(_VALUES)}|a(?= (?:hundred|thousand|million|billion)\b))"
    rf"(?:(?:[ -]|(?<=hundred) and )(?:{_WORD})\b)*(?: point(?: (?:{'|'.join(_UNITS[:10])})\b)+)?"
    r"(?![\w-])",
    re.IGNORECASE,
)
_SCALED = re.compile(r"(?<![\w.,-])(\d+(?:\.\d+)?)[ -](thousand|million|billion)\b", re.IGNORECASE)
_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
# Numbers that name or order something, rather than report a result.
_LABELS = [
    re.compile(pattern, flags)
    for pattern, flags in (
        (r"https?://\S+", re.IGNORECASE),
        (r"^[\s#*>|-]*\d+(?:\.\d+)+\b", re.MULTILINE),
        (r"^[\s#*>|-]*\d+[.):](?=\s)", re.MULTILINE),
        (r"\bword (?:count|limit)\W*\d+", re.IGNORECASE),
        (r"\b\d+(?:\s*-\s*\d+)?[ -]words?\b", re.IGNORECASE),
        (r"\[\d+(?:\s*[,-]\s*\d+)*\]", 0),
        (
            r"\b(?:sections?|tables?|fig(?:ure|s|\.)?s?|chapters?|appendix|equations?|steps?"
            r"|phases?|versions?|part|page|pages|no\.)\s+\d+(?:\.\d+)*\b",
            re.IGNORECASE,
        ),
        (r"\b\d{4}-\d{2}-\d{2}\b", 0),
        (rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?={_MONTH}\b)", 0),
        (rf"(?<=\b){_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?\b", 0),
    )
]
_NUMBER = re.compile(r"(?<![\w.,])(?<![^\W\d_]-)(\d+(?:[.,]\d+)*)(?=(\s*%)?)(?!\w)(?!-[^\W\d_])")
_P_VALUE = re.compile(r"\bp\s*[<=>]\s*0?\.\d+", re.IGNORECASE)
_WORKING = re.compile(
    r"(?<![\w.,])(\d[\d.,]*)\s*%?[^\d().\n]{0,60}\(\s*(?:from\s+)?(\d[\d.,]*)\s*%?\s*(->|\u2192|to\b|[-+*/x\u00d7\u00f7])\s*(\d[\d.,]*)\s*%?"
    r"\s*(?:=\s*(\d[\d.,]*)\s*%?\s*)?\)"
)


@dataclass(frozen=True)
class _Number:
    shown: str
    value: Decimal
    percent: bool

    @property
    def decimals(self) -> int:
        return max(0, -int(self.value.as_tuple().exponent))


def _value(shown: str) -> Decimal | None:
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", shown):
        shown = shown.replace(",", "")
    return Decimal(shown) if re.fullmatch(r"\d+(?:\.\d+)?", shown) else None


def _spelled_value(match: re.Match[str]) -> str:
    whole, _, fraction = match[0].lower().replace("-", " ").partition(" point ")
    total = current = 0
    for word in whole.split():
        if word == "a":
            current = 1
        elif word == "hundred":
            current = max(current, 1) * 100
        elif word in _SCALES:
            total, current = total + max(current, 1) * _SCALES[word], 0
        elif word != "and":
            current += _VALUES[word]
    digits = "".join(str(_VALUES[word]) for word in fraction.split())
    return f"{total + current}" + (f".{digits}" if digits else "")


def _with_digits(text: str) -> str:
    """Write every number the same way: 'ninety percent' and '1.2 million' become digits."""
    text = _SPELLED.sub(_spelled_value, plain(text))
    text = re.sub(r"\s*\bper ?cent(?:age points?)?\b", "%", text, flags=re.IGNORECASE)
    return _SCALED.sub(lambda m: f"{(Decimal(m[1]) * _SCALES[m[2].lower()]).normalize():f}", text)


def _numbers(text: str) -> Iterator[_Number]:
    for match in _NUMBER.finditer(text):
        value = _value(match[1])
        if value is not None:
            yield _Number(match[1], value, bool(match[2]))
        else:  # Not one number, such as "2.5.1" or "3,4"; compared as written.
            yield _Number(match[1], Decimal(-1), bool(match[2]))


def _is_rounded(number: _Number, exact: Decimal) -> bool:
    if -int(exact.as_tuple().exponent) <= number.decimals:
        return number.value == exact
    step = Decimal(1).scaleb(-number.decimals)
    return number.value in {exact.quantize(step, mode) for mode in (ROUND_HALF_UP, ROUND_HALF_EVEN)}


def _without_calculations(text: str, known: set[Decimal]) -> str:
    """Remove each result whose working is shown, uses known numbers and is right."""
    for match in _WORKING.finditer(text):
        shown, first, second, stated = (
            _value(match[i].rstrip(".,")) if match[i] else None for i in (1, 2, 4, 5)
        )
        if shown is None or first is None or second is None:
            continue
        if not {first, second} <= known | {Decimal(100)}:
            continue
        operator = match[3]
        if operator in "/\u00f7" and not second:
            continue
        exact = (
            first - second
            if operator == "-"
            else first + second
            if operator == "+"
            else first / second
            if operator in "/\u00f7"
            else abs(second - first)
            if operator in {"->", "\u2192", "to"}
            else first * second
        )
        result = _Number(match[1], shown, False)
        if _is_rounded(result, exact) and (stated is None or stated == shown):
            text = text.replace(match[0], " ", 1)
    return text


def unsupported_numbers(text: str, papers: list[dict[str, Any]], user_request: str) -> list[str]:
    """Return numbers in ``text`` that no abstract, title or the user gave.

    Correct rounding, a fraction given as a percentage, and calculations that show their working
    are accepted. A number that passes may still be misdescribed.
    """
    source = _with_digits(" ".join([user_request, *(paper_text(paper) for paper in papers)]))
    given = list(_numbers(source))
    known = {number.value for number in given}
    fractions = {number.value for number in _numbers(_P_VALUE.sub(" ", source))}
    known |= {(value * 100).normalize() for value in fractions if 0 < value < 1}
    as_written = {number.shown for number in given}

    prose = _without_calculations(_with_digits(DOI.sub(" ", plain(text))), known)
    for label in _LABELS:
        prose = label.sub(" ", prose)
    found = []
    for number in _numbers(prose):
        whole = not number.percent and number.decimals == 0 and number.value >= 0
        if whole and (number.value <= MAX_FREE_COUNT or 1900 <= number.value <= 2100):
            continue
        if number.percent and number.value == 100:
            continue
        if number.shown in as_written:
            continue
        if number.value >= 0 and any(_is_rounded(number, exact) for exact in known):
            continue
        found.append(number.shown)
    return list(dict.fromkeys(found))


def numbers_message(numbers: list[str]) -> str:
    return (
        f"These numbers are not in any abstract; remove or correct them: {', '.join(numbers)}. "
        "If one is calculated, show the working right after it, as in 58.5% (100 - 41.5)."
    )


# Direction: a finding reported with the paper's number but the opposite effect

_AXES = {
    "amount": (
        r"increas\w*|rais\w+|rose|ris(?:e|es|en|ing)|gr(?:ow|ows|ew|own|owing|owth)|higher|more"
        r"|gain\w*|climb\w*|grew",
        r"reduc\w*|decreas\w*|cuts?|cutting|f[ae]ll(?:s|en|ing)?|drop\w*|lower\w*|fewer|less"
        r"|declin\w*|shr[aiu]nk\w*",
    ),
    "quality": (r"improv\w*|better", r"worse\w*|harm\w*|degrad\w*|impair\w*"),
}
_DIRECTION = {
    axis: re.compile(rf"\b(?:(?P<up>{up})|(?P<down>{down}))\b", re.IGNORECASE)
    for axis, (up, down) in _AXES.items()
}
_NEGATED = re.compile(
    r"\b(?:not|never|no longer|cannot|failed to|fails to|\w+n't)(?! (?:only|just|merely))"
    r"(?:\s+\w+){0,2}\s*$",
    re.IGNORECASE,
)
_CLAUSE = re.compile(r"[;:,](?=\s)|\b(?:and|while|whereas|but|although|as)\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def _clauses(text: str) -> Iterator[tuple[str, str]]:
    """Yield each clause with the sentence it belongs to."""
    for sentence in _SENTENCE.split(_with_digits(DOI.sub(" ", plain(text)))):
        for clause in _CLAUSE.split(sentence):
            yield clause, sentence.lstrip(" #*>|-").casefold()


def _direction(clause: str, axis: str) -> int:
    """Return 1 for up, -1 for down, or 0 if the clause is not clearly one of them."""
    signs = set()
    for match in _DIRECTION[axis].finditer(clause):
        sign = 1 if match["up"] else -1
        signs.add(-sign if _NEGATED.search(clause[: match.start()]) else sign)
    return signs.pop() if len(signs) == 1 else 0


def reversed_findings(text: str, papers: list[dict[str, Any]]) -> list[str]:
    """Return clauses that give a paper's number with the opposite direction."""
    source = [item for paper in papers for item in _clauses(paper_text(paper))]
    found = []
    for clause, sentence in _clauses(text):
        if sentence.startswith("our assessment"):
            continue
        for number in _numbers(clause):
            if not number.percent and number.decimals == 0:
                continue  # Whole counts repeat too easily to tie two sentences together.
            same = [
                other
                for other, whole in source
                if any(item.value == number.value for item in _numbers(other))
                # "Lower with checks" and "higher without checks" agree.
                and ("without" in whole) == ("without" in sentence)
            ]
            for axis in _AXES:
                said = _direction(clause, axis)
                if said and same and all(_direction(other, axis) == -said for other in same):
                    found.append(clause.strip(" -*>|\t."))
    return list(dict.fromkeys(found))


# Exaggeration: absolute claims that no abstract makes

_ABSOLUTE = {
    "every": r"\b(?:eliminat|remov|prevent|stop|fix|catch|solv|eradicat|avoid|detect|correct)\w*"
    r" (?:all|every|any)\b",
    "always": r"\b(?:always|never) (?:works?|fails?|succeeds?|outperforms?|improves?|reduces?"
    r"|produces?|gives?|makes?|helps?|prevents?|correct|right|accurate|reliable|wrong)\b",
    "guarantee": r"\bguarantee[sd]? (?:that|the|an?|every|all|full|complete|correct\w*"
    r"|accura\w+|reliab\w+|safe\w*|success)\b",
    "completely": r"\b(?:completely|entirely|totally|fully|perfectly) (?:\w+-free|eliminat\w+"
    r"|remov\w+|prevent\w+|solv\w+|accurate|reliable|correct|safe)\b",
    "perfect": r"\bperfect(?:ly)?\b",
    "error-free": r"\b(?:error|mistake|hallucination)-free\b",
}
_ABSOLUTES = {kind: re.compile(pattern, re.IGNORECASE) for kind, pattern in _ABSOLUTE.items()}
# A sentence that doubts, denies or asks is not making the claim.
_CAREFUL = re.compile(
    r"\b(?:not|no|nor|none|never claims?|cannot|\w+n't|without|whether|if|may|might|could|unclear"
    r"|unknown|unlikely|rarely|hardly|nothing|should|must|aims?|goal)\b|\?",
    re.IGNORECASE,
)


def exaggerations(text: str, papers: list[dict[str, Any]]) -> list[str]:
    """Return sentences with an absolute claim of a kind that no abstract makes."""
    known = plain(" ".join(paper_text(paper) for paper in papers))
    found = []
    for sentence in _SENTENCE.split(DOI.sub("", plain(text))):
        sentence = sentence.strip(" -*>|\t")
        if sentence.startswith("#") or sentence.casefold().startswith("our assessment"):
            continue
        kinds = [kind for kind, pattern in _ABSOLUTES.items() if pattern.search(sentence)]
        if kinds and not _CAREFUL.search(sentence):
            if not all(_ABSOLUTES[kind].search(known) for kind in kinds):
                found.append(sentence)
    return found


def _quoted(sentences: list[str]) -> str:
    return "; ".join(f'"{text if len(text) <= 160 else text[:160] + "..."}"' for text in sentences)


def wording_problem(text: str, papers: list[dict[str, Any]]) -> str | None:
    """Describe reversed findings and exaggerations, or return None."""
    problems = []
    if reversed_text := reversed_findings(text, papers):
        problems.append(
            f"An abstract gives this number with the opposite effect: {_quoted(reversed_text)}. "
            "State the finding as the abstract does."
        )
    if absolute := exaggerations(text, papers):
        problems.append(
            f"No abstract makes such an absolute claim: {_quoted(absolute)}. Say only what the "
            "abstract says, or start the sentence with 'Our assessment:'."
        )
    return " ".join(problems) or None
