"""Build comments and enforce the client's hard rules."""

from __future__ import annotations

import re
from collections import Counter

from .model import Finding, Proposal, Segment
from .taxonomy import allowed_types, canonical_severity, canonical_type, citations

KANA = re.compile(r"[ぁ-ゖァ-ヺｦ-ﾝ]+")
REPEAT_PREFIX = "Repeated error - "
COMMENT_RE = re.compile(r'^(Repeated error - )?Span: "(.+?)" \| Why: (.+) \| Fix: (.+)$', re.S)
MAX_COMMENT = 1000

_URL = re.compile(r"\]\([^)\s]*\)|https?://[^\s)\]<>\"']+|\[[^\]]*\]:\s*\S+")
_CODE = re.compile(
    r"</?[A-Za-z][^<>]*>|\$?\{\{?[A-Za-z0-9_.]+\}?\}|%(?:\d+\$)?[sd]|&#?\w+;|\]\[[^\]]*\]"
)


def one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def prose(text: str) -> str:
    """Text without URLs and code, for language checks."""
    return _CODE.sub(" ", _URL.sub(" ", text or ""))


def has_kana(text: str) -> bool:
    return bool(KANA.search(prose(text)))


def markup(text: str) -> Counter:
    found = Counter(m.group(0) for m in _URL.finditer(text or ""))
    rest = _URL.sub("]( ", text or "")
    found.update(m.group(0) for m in _CODE.finditer(rest))
    found["**"] += rest.count("**")
    head = re.match(r"\s*(#+)", text or "")
    if head:
        found[head.group(1)] += 1
    return +found


def build_comment(f: Finding) -> str:
    why = one_line(f.why).replace("|", "/")
    why = re.sub(r"^repeated error\s*[-:.,]?\s*", "", why, flags=re.I)
    if f.hallucination and "hallucination" not in why.lower():
        why = f"Hallucination. {why}"
    if f.repeat_of and not re.search(rf"\b{f.repeat_of}\b", why):
        why = f"As in segment {f.repeat_of}: {why}"
    cite = citations().get(f.rule, "")
    if cite and cite.lower() not in why.lower():
        why = f"{why.rstrip()} ({cite})"
    prefix = REPEAT_PREFIX if f.repeat_of else ""
    return f'{prefix}Span: "{one_line(f.span)}" | Why: {why} | Fix: {one_line(f.fix)}'


def _contains(haystack: str, needle: str) -> bool:
    return bool(needle.strip()) and one_line(needle) in one_line(haystack)


def check_finding(f: Finding, seg: Segment, revised: str, profile: str = "FMTPE") -> list[str]:
    out: list[str] = []
    kind = canonical_type(f.issue_type)
    if kind is None:
        out.append(f"unknown issue type '{f.issue_type}'")
    elif kind not in allowed_types(profile):
        out.append(f"{kind} is not allowed for {profile}")
    if canonical_severity(f.severity) is None:
        out.append(f"severity '{f.severity}' must be Minor, Major or Critical")
    if not _contains(seg.source, f.span):
        out.append(f"span '{f.span}' is not exact source text")
    if len(one_line(f.why)) < 15:
        out.append("why is missing or too short")
    if f.rule and f.rule not in citations():
        out.append(f"unknown style-guide rule '{f.rule}'")
    if kind == "Organization style" and not f.rule:
        out.append("Organization style needs a style-guide rule")
    if not _contains(revised, f.fix):
        out.append(f"fix '{f.fix}' does not appear in the revised target")
    if has_kana(f.fix) and kind != "Do not translate" and not f.kana_exception.strip():
        out.append(f"fix '{f.fix}' contains Japanese kana")
    if f.wrong and not _contains(seg.original, f.wrong):
        out.append(f"quoted wrong text '{f.wrong}' is not in the original target")
    if kind == "Inconsistent with termbase":
        if not any(t.priority == "TB*" for t in seg.terms):
            out.append("no primary TB* entry exists for this segment")
        if canonical_severity(f.severity) != "Minor":
            out.append("Inconsistent with termbase must be Minor")
    if kind == "Truncation/text expansion" and not seg.context:
        out.append("no context note sets a length limit")
    if len(build_comment(f)) > MAX_COMMENT:
        out.append(f"comment is longer than {MAX_COMMENT} characters")
    return out


def check_proposal(p: Proposal, seg: Segment, profile: str = "FMTPE") -> list[str]:
    """Hard failures. A proposal with any of these is never written."""
    if seg.locked:
        return ["locked segments cannot carry errors"] if p.findings else []
    if not p.findings:
        return [] if p.revised == seg.original else ["target changed without an error"]
    out: list[str] = []
    if not p.revised.strip():
        out.append("errors need a revised target")
    elif p.revised == seg.original:
        out.append("revised target is identical to the original")
    seen = set()
    for i, f in enumerate(p.findings, 1):
        out += [f"error {i}: {m}" for m in check_finding(f, seg, p.revised, profile)]
        key = (canonical_type(f.issue_type), one_line(f.span), one_line(f.fix))
        if key in seen:
            out.append(f"error {i}: duplicate of another error")
        seen.add(key)
    lost = markup(seg.source) - markup(p.revised)
    lost = Counter({k: v for k, v in lost.items() if markup(seg.original)[k] > markup(p.revised)[k]})
    if lost:
        out.append("revision drops markup or links: " + ", ".join(lost))
    return out


def suspicions(seg: Segment) -> list[str]:
    """Cheap signals that an original target may hide an error."""
    src, tgt = prose(seg.source), prose(seg.original)
    out = []
    if seg.source.strip() and not seg.original.strip():
        out.append("target is empty")
    if has_kana(seg.original):
        out.append("target contains Japanese kana")
    if markup(seg.source) != markup(seg.original):
        out.append("markup or links differ from the source")
    num = lambda s: set(re.findall(r"\d{2,}", s.translate(str.maketrans("０１２３４５６７８９", "0123456789")).replace(",", "")))
    missing = num(src) - num(tgt)
    if missing and tgt.strip():
        out.append("numbers missing from target: " + ", ".join(sorted(missing)))
    return out


def _kana_flags(p: Proposal, seg: Segment) -> list[str]:
    """Leftover Japanese should be its own Untranslated error per element."""
    out = []
    left = set(KANA.findall(prose(p.revised)))
    gone = {k for k in KANA.findall(prose(seg.original)) if k not in left}
    whole = one_line(seg.source) == one_line(seg.original)
    for f in p.findings:
        kind = canonical_type(f.issue_type)
        covered = [k for k in KANA.findall(f.wrong or f.span) if k in gone]
        if kind == "Untranslated" and not whole and len(set(covered)) > 1 \
                and re.search(r"[×&＆、,，/／・]|\s", f.span.strip()):
            out.append(f"one Untranslated error may cover several elements: '{f.span}'")
    if gone and not any(canonical_type(f.issue_type) == "Untranslated" for f in p.findings):
        out.append("Japanese was replaced without an Untranslated error: " + " ".join(sorted(gone))[:60])
    return out


def review_flags(p: Proposal, seg: Segment) -> list[str]:
    """Soft warnings for the reviewer."""
    out = []
    for f in p.findings:
        if f.kana_exception:
            out.append(f"kana kept in fix: {f.kana_exception}")
        if canonical_severity(f.severity) == "Critical":
            out.append("Critical severity proposed")
        if canonical_type(f.issue_type) in ("Do not translate", "Retained factual error", "Ambiguous source content"):
            out.append(f"rare category {f.issue_type}")
    if p.findings:
        out += _kana_flags(p, seg)
    if p.findings and has_kana(p.revised) and not any(f.kana_exception for f in p.findings):
        out.append("revised target still contains kana")
    if p.findings and seg.has_tags:
        out.append("segment has inline tags; apply this one by hand")
    return out


def check_repeats(proposals: list[Proposal]) -> list[str]:
    by_seq = {p.seq: p for p in proposals}
    out = []
    for p in proposals:
        for f in p.findings:
            if not f.repeat_of:
                continue
            first = by_seq.get(f.repeat_of)
            if f.repeat_of >= p.seq or not first:
                out.append(f"segment {p.seq}: repeat_of {f.repeat_of} is not an earlier scored segment")
                continue
            pair = (canonical_type(f.issue_type), canonical_severity(f.severity))
            if pair not in {(canonical_type(g.issue_type), canonical_severity(g.severity)) for g in first.findings}:
                out.append(f"segment {p.seq}: category/severity differ from segment {f.repeat_of}")
    return out
