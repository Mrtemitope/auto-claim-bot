"""Two-pass scoring of a snapshot into reviewable proposals."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from pathlib import Path

from loguru import logger

from .. import config
from .model import Finding, Proposal, Segment, Snapshot, to_dict
from .llm import ModelError, ModelUnavailable
from .store import JobStore, read_json, write_json
from .taxonomy import GUIDES, allowed_types, canonical_severity, canonical_type, citations, guide_text
from .validate import KANA, check_proposal, has_kana, one_line, prose, review_flags, suspicions

_SHAPE = """Reply with one JSON object:
{"errors": [{"issue_type": "...", "severity": "Minor|Major|Critical",
  "span": "exact substring of the Japanese source",
  "wrong": "exact offending substring of the original target, or empty for omissions",
  "why": "1-2 English sentences: what is wrong, quoting the wrong text, and its impact or the principle",
  "fix": "the corrected fragment, copied exactly from revised_target",
  "rule": "citation id such as ZH-4.3, or empty",
  "hallucination": false,
  "kana_exception": ""}],
 "revised_target": "full corrected target, or empty when there are no errors",
 "uncertain": "question for the human reviewer, or empty"}"""

_RULES = """Output rules:
- One object per distinct mistake. No limit on the count, but never penalize one mistake twice.
- span: the shortest source fragment that locates the error, copied character for character. For added content, quote the source fragment it was attached to.
- fix: only the corrected fragment. For a pure deletion, give the surrounding corrected words.
- revised_target: change only what the errors require. Keep every tag, link, URL, code and Markdown marker.
- rule: cite an id only when that section really supports the error. Required for Organization style. Do not write the citation inside "why".
- hallucination: true for invented facts or unrelated output, whatever the category.
- Do not mention repeated errors; code handles that.
- Fixes must be Chinese. Leave kana only when a proper noun genuinely has to stay, and explain in kana_exception.
- uncertain: use it when you cannot decide. Do not guess silently.
- why: explain only this one mistake. For Inconsistent with termbase, say which TB* term was required and what was used; do not add an Addition argument and do not log a second error for the same term.
- Major needs a real change in meaning that misleads the reader. Wording, style and spelling choices are Minor at most.
- Do not invent a rationale. If the only problem is leftover Japanese, say that.
- Never write citation ids such as CORE-4.4 inside "why".
- Currency: an amount written with the Chinese currency word (1,000 日元) is acceptable. Do not convert it to ¥.
- Characters that are valid Simplified Chinese words (for example 女子) are not Untranslated just because Japanese uses them too.
- client_feedback is binding. When it confirms an error, record that error with the category it names, even if a termbase entry seems to support the wrong text.
- confirmed_corrections lists errors the client confirmed elsewhere in this job. If this target has the same wrong text for the same source, record it with the same category, severity, span, wrong text and fix.
- Locked segments are reference context. When a locked segment (nearby or in similar_locked_segments) renders the same source wording the same way, treat that rendering as accepted and do not flag it, unless a fitting TB* term or a context note requires otherwise.

Japanese names and leftover kana:
- Personal names: if kana in a person's name stays in the target, log Untranslated, Minor, rule ZH-6.1. Render the kana with Chinese characters matching the sound, or use the TB entry. Log one error per separate name. Reuse the rendering from surrounding segments when the same name appears there.
- If the whole segment is untranslated, log a single Untranslated error covering it.
- An existing Chinese rendering of a name is acceptable when it plausibly matches the sound (for example 伊东 for イトー). Do not swap it for another plausible spelling unless a TB entry or a well-established official form requires it.
- Titles of books, films and dramas: use the established Chinese title. Never leave the title in kana when correcting it.
- Brands, shops and companies in kana: use the TB entry or an official mainland China name you are sure of. If neither exists, do not invent Chinese characters and do not log an error; mention the brand in "uncertain"."""


def system_prompt(profile: str, role: str) -> str:
    spacing = (
        "Apply zh-CN Appendix 4.5 strictly, reporting at most one Whitespace error per segment."
        if config.SCORING_STRICT_SPACING else
        "Spacing: write your own fixes per zh-CN Appendix 4.5, but do not open a Whitespace error "
        "only for a missing space around Latin letters or digits."
    )
    ids = "\n".join(f"{k} = {v}" for k, v in citations().items())
    return (
        f"{role}\nYou validate Japanese to Simplified Chinese LLM translations ({profile}).\n"
        f"Allowed issue types: {'; '.join(allowed_types(profile))}.\n\n"
        f"{guide_text()}\n\n# Citation ids\n{ids}\n\n{_RULES}\n- {spacing}\n\n{_SHAPE}"
    )


FIRST = ("You are a careful MQM reviewer. Read the source and target fully before deciding. "
         "Record every genuine error and nothing else.")
SECOND = ("You are an independent second reviewer auditing a colleague's proposal. Remove invented, "
          "preferential or duplicated errors. Add a missed error only when it is clearly wrong under the "
          "guidelines; otherwise raise it in uncertain. Correct category, "
          "severity, reasoning and the fix. Return the final answer in the same shape.")


def _terms(seg: Segment) -> list[dict]:
    return [{"priority": t.priority, "source": t.source, "target": t.target,
             "forbidden": t.forbidden, "details": t.details[:500]} for t in seg.terms[:12]]


def _bigrams(s: str) -> set[str]:
    s = _norm(prose(s))
    return {s[i:i + 2] for i in range(len(s) - 1)}


def locked_examples(seg: Segment, locked: list[Segment], limit: int = 3) -> list[dict]:
    """Locked segments elsewhere in the job that share wording with this one."""
    mine = _bigrams(seg.source)
    scored = []
    for n in locked:
        common = len(mine & _bigrams(n.source))
        if common >= 3:
            scored.append((common, n))
    scored.sort(key=lambda x: (-x[0], abs(x[1].seq - seg.seq)))
    return [{"source": n.source[:200], "target": n.current[:200]} for _, n in scored[:limit]]


def confirmed_corrections(seg: Segment, feedback: dict) -> list[dict]:
    """Client-confirmed corrections from other segments that also apply here."""
    out = []
    for key, fb in feedback.items():
        for e in (fb.get("prepared") or {}).get("errors", []):
            if int(key) != seg.seq and e["span"] in seg.source and e["wrong"] in seg.original and e not in out:
                out.append(e)
    return out


def segment_prompt(seg: Segment, neighbors: list[Segment], fb: dict | None, examples=None, known=None) -> str:
    data = {
        "segment": seg.seq,
        "source": seg.source,
        "original_target": seg.original,
        "context_note": seg.context,
        "termbase": _terms(seg),
        "surrounding_segments": [
            {"segment": n.seq, "source": n.source[:300], "target": (n.original or n.current)[:300],
             **({"locked": True} if n.locked else {})}
            for n in neighbors
        ],
        "automatic_hints": suspicions(seg),
    }
    if examples:
        data["similar_locked_segments"] = examples
    if known:
        data["confirmed_corrections"] = known
    if fb:
        data["client_feedback"] = fb["note"]
        if fb.get("type"):
            data["client_issue_type"] = fb["type"]
    return json.dumps(data, ensure_ascii=False, indent=1)


def _s(v) -> str:
    return v.strip() if isinstance(v, str) else ""


def to_proposal(seq: int, seg: Segment, data: dict) -> Proposal:
    raw = data.get("errors")
    if not isinstance(raw, list):
        raise ModelError("'errors' is not a list")
    findings = []
    for e in raw:
        if not isinstance(e, dict):
            raise ModelError("error entry is not an object")
        kind = canonical_type(_s(e.get("issue_type"))) or _s(e.get("issue_type"))
        rule = _s(e.get("rule")).upper()
        if kind == "Inconsistent with termbase" and not rule:
            rule = "LV-6.1"
        why = _s(e.get("why"))
        for cid in re.findall(r"\b(?:CORE|ZH|LV)-\d+(?:\.\d+)?", why):
            if cid in citations():
                rule = rule or cid
                why = why.replace(cid, citations()[cid])
        findings.append(Finding(
            issue_type=kind,
            severity=canonical_severity(_s(e.get("severity"))) or _s(e.get("severity")),
            span=_s(e.get("span")), why=why, fix=_s(e.get("fix")),
            wrong=_s(e.get("wrong")), rule=rule,
            hallucination=e.get("hallucination") is True or kind == "MT hallucination",
            kana_exception=_s(e.get("kana_exception")),
        ))
    revised = data.get("revised_target") if isinstance(data.get("revised_target"), str) else ""
    if findings:
        # Keep the original's outer whitespace, which models tend to drop.
        lead = seg.original[:len(seg.original) - len(seg.original.lstrip())]
        trail = seg.original[len(seg.original.rstrip()):]
        revised = lead + revised.strip() + trail if revised.strip() else ""
    else:
        revised = seg.original
    p = Proposal(seq=seq, findings=findings, revised=revised)
    if _s(data.get("uncertain")):
        p.flags.append("model unsure: " + _s(data["uncertain"]))
    return p


def unmet(p: Proposal, seg: Segment, fb: dict | None) -> list[str]:
    """Ways a proposal ignores an error the client confirmed."""
    if not fb or fb.get("expect") not in ("error", "hallucination"):
        return []
    if fb.get("evidence") and fb["evidence"] not in seg.original:
        return []
    if not p.findings:
        return ["client_feedback confirms an error in this segment; record it"]
    out = []
    if fb["expect"] == "hallucination" and not any(f.hallucination for f in p.findings):
        out.append("client_feedback requires hallucination: true on the confirmed error")
    if fb.get("type") and fb["type"] not in {f.issue_type for f in p.findings}:
        out.append(f"client_feedback requires issue_type {fb['type']}")
    return out


async def _ask_valid(model, system: str, user: str, seg: Segment, profile: str, fb: dict | None = None) -> Proposal:
    prompt, last, fallback = user, "no reply", None
    for _ in range(3):
        try:
            p = to_proposal(seg.seq, seg, await model.ask(system, prompt))
            problems = check_proposal(p, seg, profile)
            if not problems:
                fallback = p
                problems = unmet(p, seg, fb)
                if not problems:
                    return p
            last = "; ".join(problems)
        except ModelError as exc:
            last = str(exc)
        prompt = f"{user}\n\nYour previous answer was rejected: {last}. Answer again and fix this."
    if fallback is not None:
        return fallback  # check_feedback flags it for the reviewer
    raise ModelError(last)


def _trivial(seg: Segment) -> bool:
    """Nothing translatable: codes, links, Latin-only names copied unchanged."""
    return seg.source == seg.original and not re.search(r"[ぁ-ヿ一-鿿ｦ-ﾝ]", prose(seg.source))


def _signature(p: Proposal):
    return sorted((f.issue_type, f.severity) for f in p.findings)


async def score_one(model, checker, seg: Segment, neighbors, fb, profile: str, examples=None, known=None) -> Proposal:
    user = segment_prompt(seg, neighbors, fb, examples, known)
    try:
        first = await _ask_valid(model, system_prompt(profile, FIRST), user, seg, profile, fb)
    except ModelError as exc:
        return Proposal(seg.seq, revised=seg.original, flags=[f"NOT SCORED: {exc}"])
    if not (first.findings or first.flags or fb or suspicions(seg) or seg.errors):
        return first
    proposal = json.dumps({"errors": [to_dict(f) for f in first.findings],
                           "revised_target": first.revised if first.findings else ""}, ensure_ascii=False)
    try:
        final = await _ask_valid(checker, system_prompt(profile, SECOND),
                                 f"{user}\n\nColleague's proposal:\n{proposal}", seg, profile, fb)
    except ModelError as exc:
        first.flags.append(f"second review failed: {exc}")
        return first
    if _signature(first) != _signature(final):
        before = ", ".join(f"{a} {b}" for a, b in _signature(first)) or "no error"
        final.flags.append(f"reviewers disagreed (first pass: {before})")
    return final


# ---------- repeated errors ----------

def _norm(s: str) -> str:
    return re.sub(r"[\s「」『』“”\"'・、。，]", "", s or "")


def _overlap(a: str, b: str) -> bool:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    short, long_ = sorted((a, b), key=len)
    return short == long_ or (len(short) >= 2 and short in long_)


def link(f: Finding, first_seq: int, first: Finding) -> None:
    f.repeat_of = first.repeat_of or first_seq
    f.issue_type, f.severity = first.issue_type, first.severity
    f.hallucination = f.hallucination or first.hallucination
    f.rule = first.rule


def align_fix(p: Proposal, f: Finding, first_seq: int, first: Finding) -> None:
    """Give a repeat of the same mistake the same correction."""
    if not (_norm(f.span) == _norm(first.span) and _norm(f.wrong) and _norm(f.wrong) == _norm(first.wrong)):
        return
    if _norm(f.fix) == _norm(first.fix):
        return
    others = [g for g in p.findings if g is not f]
    if f.fix and p.revised.count(f.fix) == 1 and not any(f.fix in g.fix or g.fix in f.fix for g in others):
        p.revised = p.revised.replace(f.fix, first.fix)
        f.fix, f.why, f.kana_exception = first.fix, first.why, first.kana_exception
    else:
        p.flags.append(f"fix differs from segment {first_seq} ('{first.fix}')")


LINK_SYSTEM = """You group repeated translation errors. Two errors are repeats only when the same source
expression was mishandled in the same way. Sharing a category is not enough.
Reply {"links": [{"id": "<later id>", "same_as": "<earlier id>"}]} listing only true repeats."""


async def link_repeats(model, proposals: list[Proposal], feedback: dict) -> None:
    items = [(p.seq, i, f) for p in sorted(proposals, key=lambda p: p.seq) for i, f in enumerate(p.findings)]
    ids = {f"{s}.{i}": (s, f) for s, i, f in items}
    by_seq = {p.seq: p for p in proposals}
    pending: list[str] = []
    fixed = {int(k) for k, fb in feedback.items() if fb.get("prepared")}
    for n, (seq, i, f) in enumerate(items):
        f.repeat_of = None
        if seq in fixed:
            continue
        for s0, i0, g in items[:n]:
            if s0 == seq or not _overlap(f.span, g.span):
                continue
            exact = _norm(f.span) == _norm(g.span) and _norm(f.wrong) == _norm(g.wrong) \
                and (f.issue_type == g.issue_type or s0 in fixed)
            if exact:
                link(f, s0, g)
                align_fix(by_seq[seq], f, s0, g)
                break
            if f"{seq}.{i}" not in pending:
                pending += [x for x in (f"{s0}.{i0}", f"{seq}.{i}") if x not in pending]
    # Client-confirmed repeats.
    for key, fb in feedback.items():
        later, earlier = by_seq.get(int(key)), by_seq.get(fb.get("repeat_of") or 0)
        if not (later and earlier and later.findings and earlier.findings):
            continue
        pairs = [(g, f) for g in earlier.findings for f in later.findings]
        pairs.sort(key=lambda gf: (not _overlap(gf[0].span, gf[1].span), gf[0].issue_type != fb.get("type", gf[1].issue_type)))
        g, f = pairs[0]
        link(f, earlier.seq, g)
        f.repeat_of = earlier.seq
        align_fix(later, f, earlier.seq, g)

    if not any(ids[k][1].repeat_of is None for k in pending):
        return
    for start in range(0, len(pending), 120):
        chunk = pending[start:start + 120]
        listing = [{"id": k, "segment": ids[k][0], "type": ids[k][1].issue_type, "span": ids[k][1].span,
                    "wrong": ids[k][1].wrong, "fix": ids[k][1].fix} for k in chunk]
        try:
            data = await model.ask(LINK_SYSTEM, json.dumps(listing, ensure_ascii=False))
        except ModelError as exc:
            for k in chunk:
                by_seq[ids[k][0]].flags.append(f"repeat check failed: {exc}")
            continue
        links = [l for l in data.get("links") or [] if isinstance(l, dict)]
        links = [l for l in links if l.get("id") in ids and l.get("same_as") in ids]
        for l in sorted(links, key=lambda l: ids[l["id"]][0]):
            (seq, f), (s0, g) = ids[l["id"]], ids[l["same_as"]]
            if s0 < seq and f.repeat_of is None and seq not in fixed:
                if f.severity != g.severity or f.issue_type != g.issue_type:
                    by_seq[seq].flags.append(
                        f"aligned from {f.issue_type} {f.severity} to match segment {s0}")
                link(f, s0, g)
                align_fix(by_seq[seq], f, s0, g)
                if _norm(f.span) == _norm(g.span) and _norm(f.fix) != _norm(g.fix):
                    by_seq[seq].flags.append(f"fix differs from segment {s0} ('{g.fix}')")


def check_name_consistency(proposals: list[Proposal]) -> None:
    """Flag the same leftover Japanese being rendered in different ways."""
    seen: dict[str, tuple[int, str]] = {}
    for p in sorted(proposals, key=lambda p: p.seq):
        for f in p.findings:
            if f.issue_type != "Untranslated" or not has_kana(f.span):
                continue
            first = seen.setdefault(_norm(f.span), (p.seq, f.fix))
            if first[0] != p.seq and _norm(first[1]) != _norm(f.fix):
                p.flags.append(f"fix differs from segment {first[0]} ('{first[1]}')")


def check_feedback(p: Proposal, seg: Segment, fb: dict) -> None:
    p.client_note = fb["note"]
    expect = fb.get("expect")
    if fb.get("evidence") and fb["evidence"] not in seg.original:
        p.flags.append(f"original target lacks '{fb['evidence']}' named by the client; the true original may be missing")
    if expect in ("error", "hallucination") and not p.findings:
        p.flags.append("client expects an error here but none was proposed")
    if expect == "hallucination" and p.findings and not any(f.hallucination for f in p.findings):
        p.flags.append("client expects 'hallucination' here")
    if fb.get("type") and p.findings and fb["type"] not in {f.issue_type for f in p.findings}:
        p.flags.append(f"client called this {fb['type']}")
    if fb.get("repeat_of") and p.findings and fb["repeat_of"] not in {f.repeat_of for f in p.findings}:
        p.flags.append(f"could not link to segment {fb['repeat_of']}")


def load_feedback(job_id: str) -> dict:
    return read_json(Path(GUIDES) / "client_feedback.json", {}).get(job_id, {})


async def draft(store: JobStore, snap: Snapshot, model, checker=None, only: set[int] | None = None) -> list[Proposal]:
    checker = checker or model
    feedback = load_feedback(snap.job_id)
    cache = read_json(store.cache_path, {})
    segs = sorted(snap.segments, key=lambda s: s.seq)
    locked = [s for s in segs if s.locked and s.current.strip()]
    done = streak = 0

    async def work(i: int, seg: Segment) -> Proposal:
        nonlocal done, streak
        fb = feedback.get(str(seg.seq))
        if seg.locked:
            return Proposal(seg.seq, revised=seg.current)
        if seg.problem:
            return Proposal(seg.seq, revised=seg.original, flags=[f"NOT SCORED: {seg.problem}"])
        if fb and fb.get("expect") == "none":
            # The client asked for the original target back.
            p = Proposal(seg.seq, revised=seg.original)
            if has_kana(seg.original):
                p.flags.append("kept as the client asked, although the target contains kana")
        elif fb and (fb.get("prepared") or {}).get("original") == seg.original:
            # Prepared answer for an error the client confirmed on this exact original.
            p = to_proposal(seg.seq, seg, fb["prepared"])
            p.flags += check_proposal(p, seg, snap.profile)
        elif _trivial(seg) and not fb:
            p = Proposal(seg.seq, revised=seg.original)
        else:
            near = [n for n in segs[max(0, i - 2):i + 3] if n is not seg and abs(n.seq - seg.seq) <= 2]
            ex = [] if fb and fb.get("expect") else locked_examples(seg, locked)
            known = confirmed_corrections(seg, feedback)
            key = hashlib.sha256((system_prompt(snap.profile, FIRST) + segment_prompt(seg, near, fb, ex, known)
                                  + getattr(model, "model", "")).encode()).hexdigest()
            if key in cache:
                p = Proposal.from_dict(cache[key])
            else:
                p = await score_one(model, checker, seg, near, fb, snap.profile, ex, known)
                failed = next((f for f in p.flags if f.startswith("NOT SCORED")), "")
                streak = streak + 1 if failed else 0
                if streak >= 10:
                    raise ModelUnavailable(f"10 segments in a row failed. Last: {failed}")
                if not any(f.startswith(("NOT SCORED", "second review failed")) for f in p.flags):
                    cache[key] = to_dict(p)
                    if len(cache) % 10 == 0:
                        write_json(store.cache_path, cache)
        if seg.origin_warning:
            p.flags.append(seg.origin_warning)
        if not p.findings and has_kana(seg.original) and not p.flags:
            p.flags.append("passed although the target contains kana: " + " ".join(KANA.findall(prose(seg.original)))[:60])
        p.flags += review_flags(p, seg)
        done += 1
        if done % 25 == 0:
            logger.info(f"Scored {done} segments")
        return p

    todo = [(i, s) for i, s in enumerate(segs)
            if (only is None or s.seq in only) and (not s.locked or s.errors)]
    tasks = [asyncio.create_task(work(i, s)) for i, s in todo]
    try:
        proposals = list(await asyncio.gather(*tasks))
    finally:
        for t in tasks:
            t.cancel()
        write_json(store.cache_path, cache)
    await link_repeats(checker, proposals, feedback)
    check_name_consistency(proposals)
    by_seq = snap.by_seq()
    for p in proposals:
        if str(p.seq) in feedback:
            check_feedback(p, by_seq[p.seq], feedback[str(p.seq)])
        p.flags = list(dict.fromkeys(one_line(f) for f in p.flags))
    return proposals
