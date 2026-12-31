"""The Excel review sheet."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from .model import Finding, Proposal, Segment, Snapshot
from .taxonomy import SEVERITIES, allowed_types, canonical_severity, canonical_type, citations
from .validate import build_comment, check_proposal, check_repeats, one_line

COLUMNS = [
    ("Decision", 11), ("Segment", 9), ("Action", 16), ("Check this", 40), ("Client feedback", 30),
    ("Source", 40), ("Original target", 40), ("Original from", 16), ("Current target", 30),
    ("Existing errors", 30), ("Issue type", 18), ("Severity", 10), ("Span", 22), ("Why", 45),
    ("Fix", 22), ("Rule", 10), ("Hallucination", 8), ("Repeat of", 8), ("Wrong text", 18),
    ("Kana exception", 12), ("Revised target", 40), ("Comment preview", 50),
]
EDITABLE = {"Decision", "Issue type", "Severity", "Span", "Why", "Fix", "Rule", "Hallucination",
            "Repeat of", "Wrong text", "Kana exception", "Revised target"}


def action(seg: Segment, p: Proposal) -> str:
    if any(f.startswith("NOT SCORED") for f in p.flags):
        return "not scored"
    if seg.locked:
        return "delete (locked)"
    if p.findings:
        return "replace errors" if seg.errors else "add errors"
    if seg.errors:
        return "delete errors" + (" + restore" if p.revised != seg.current else "")
    return "restore target" if p.revised != seg.current else "no change"


def needs_change(seg: Segment, p: Proposal) -> bool:
    return bool(p.findings or seg.errors or (not seg.locked and p.revised != seg.current))


def _put(ws, row: int, col: int, value):
    cell = ws.cell(row=row, column=col)
    if isinstance(value, str):
        cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
        cell.data_type = "s"  # never let text become a formula
    else:
        cell.value = value
    return cell


def _existing(seg: Segment) -> str:
    return "\n".join(f"{e.issue_type} [{e.severity}] {e.note}" for e in seg.errors)


def write_sheet(path: Path, snap: Snapshot, proposals: list[Proposal]) -> None:
    by_seq = snap.by_seq()
    wb = Workbook()
    ws = wb.active
    ws.title = "Review"
    head, edit, warn = (PatternFill("solid", fgColor=c) for c in ("1F4E78", "E2EFDA", "FFF2CC"))
    for c, (name, width) in enumerate(COLUMNS, 1):
        cell = _put(ws, 1, c, name)
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), head
        ws.column_dimensions[cell.column_letter].width = width
    letter = {n: ws.cell(1, i).column_letter for i, (n, _) in enumerate(COLUMNS, 1)}

    shown = [p for p in proposals if needs_change(by_seq[p.seq], p) or p.flags or p.client_note]
    shown.sort(key=lambda p: (not p.client_note, not p.flags, p.seq))
    r = 1
    for p in shown:
        seg = by_seq[p.seq]
        for f in p.findings or [None]:
            r += 1
            row = {
                "Segment": p.seq, "Action": action(seg, p), "Check this": "\n".join(p.flags),
                "Client feedback": p.client_note, "Source": seg.source, "Original target": seg.original,
                "Original from": seg.origin, "Current target": seg.current, "Existing errors": _existing(seg),
                "Revised target": p.revised,
            }
            if f:
                row.update({"Issue type": f.issue_type, "Severity": f.severity, "Span": f.span, "Why": f.why,
                            "Fix": f.fix, "Rule": f.rule, "Hallucination": "yes" if f.hallucination else "",
                            "Repeat of": f.repeat_of, "Wrong text": f.wrong, "Kana exception": f.kana_exception,
                            "Comment preview": build_comment(f)})
            for c, (name, _) in enumerate(COLUMNS, 1):
                cell = _put(ws, r, c, row.get(name) or None)
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if name in EDITABLE:
                    cell.fill = edit
                elif name == "Check this" and p.flags:
                    cell.fill = warn
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{letter['Comment preview']}{max(r, 2)}"

    lists = wb.create_sheet("Lists")
    for i, t in enumerate(allowed_types(snap.profile), 1):
        lists.cell(i, 1, t)
    for i, (k, v) in enumerate(citations().items(), 1):
        lists.cell(i, 3, k)
        lists.cell(i, 4, v)
    lists.column_dimensions["A"].width = 32
    lists.column_dimensions["D"].width = 60
    n = len(allowed_types(snap.profile))
    for name, formula in (("Decision", '"approve,reject,drop"'), ("Issue type", f"=Lists!$A$1:$A${n}"),
                          ("Severity", f'"{",".join(SEVERITIES)}"'), ("Hallucination", '"yes,no"')):
        dv = DataValidation(type="list", formula1=formula, allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{letter[name]}2:{letter[name]}{r + 500}")

    info = wb.create_sheet("Summary", 0)
    info.column_dimensions["A"].width = 28
    info.column_dimensions["B"].width = 110
    before = Counter(e.severity for s in snap.segments for e in s.errors)
    after = Counter(f.severity for p in proposals for f in p.findings)
    lines = [
        ("Job", snap.job_id), ("File", snap.filename), ("Snapshot taken", snap.created), ("Profile", snap.profile),
        ("Segments", f"{len(snap.segments)} of {snap.total} ({sum(s.locked for s in snap.segments)} locked)"),
        ("Errors before", ", ".join(f"{k}: {v}" for k, v in before.items()) or "none"),
        ("Errors proposed", ", ".join(f"{k}: {after[k]}" for k in SEVERITIES)),
        ("Segments to check", str(sum(bool(p.flags) for p in proposals))),
        *[("Warning", w) for w in snap.warnings],
        ("", ""),
        ("How to review", "Edit green cells on the Review sheet. Only approved segments are written to the portal."),
        ("approve", "Apply this segment. Every row of the segment must be approve or drop."),
        ("reject / blank", "Leave the whole segment untouched in the portal."),
        ("drop", "Leave this one error out and fix the Revised target to match."),
        ("Add an error", "Add a row with the Segment number and the green fields filled in."),
        ("Remove all errors", "Clear the error fields and set Revised target equal to Original target."),
        ("Revised target", "If rows of one segment differ, the row you edited wins."),
        ("Comment preview", "For reading only. The final comment is rebuilt from the green fields."),
        ("Then run", f"python -m bot.scoring check {snap.job_id}   and   python -m bot.scoring apply {snap.job_id}"),
    ]
    for i, (a, b) in enumerate(lines, 1):
        _put(info, i, 1, a).font = Font(bold=True)
        _put(info, i, 2, b)
    wb.active = 1
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v)


def _int(v) -> int | None:
    t = _text(v).strip()
    return int(t) if re.fullmatch(r"\d+", t) else None


def read_sheet(path: Path, snap: Snapshot, drafted: list[Proposal], approve_clean: bool = False):
    """Return (approved proposals, problems, counts)."""
    wb = load_workbook(path, data_only=True)
    meta = {r[0]: _text(r[1]) for r in wb["Summary"].iter_rows(max_row=4, max_col=2, values_only=True)}
    if meta.get("Job") != snap.job_id or meta.get("Snapshot taken") != snap.created:
        raise ValueError("This review sheet belongs to a different job or snapshot.")
    rows = wb["Review"].iter_rows(values_only=True)
    header = [_text(h) for h in next(rows)]
    by_seq, base = snap.by_seq(), {p.seq: p for p in drafted}
    groups: dict[int, list[dict]] = {}
    problems: list[str] = []
    for n, values in enumerate(rows, 2):
        row = {h: _text(v) for h, v in zip(header, values)}
        if not any(v.strip() for v in row.values()):
            continue
        seq = _int(row.get("Segment"))
        if seq not in by_seq:
            problems.append(f"row {n}: unknown segment '{row.get('Segment')}'")
            continue
        row["_n"] = n
        groups.setdefault(seq, []).append(row)

    approved: list[Proposal] = []
    counts = Counter()
    for seq, group in sorted(groups.items()):
        seg, old = by_seq[seq], base.get(seq)
        decisions = [g.get("Decision", "").strip().lower() for g in group]
        bad = [d for d in decisions if d not in ("", "approve", "reject", "drop")]
        if bad:
            problems.append(f"segment {seq}: unknown decision '{bad[0]}'")
            continue
        if approve_clean and old and not old.flags and not old.client_note and not any(decisions):
            decisions = ["approve"] * len(group)
        if "reject" in decisions:
            counts["rejected"] += 1
            continue
        if "" in decisions:
            counts["undecided"] += 1
            continue
        p = Proposal(seq=seq)
        targets = []
        for g, d in zip(group, decisions):
            if g.get("Revised target", "").strip():
                targets.append(g["Revised target"])
            get = lambda k: g.get(k, "").strip()
            if d == "drop" or not any(get(k) for k in ("Issue type", "Severity", "Span", "Why", "Fix")):
                continue
            if get("Repeat of") and _int(get("Repeat of")) is None:
                problems.append(f"row {g['_n']}: Repeat of must be a segment number")
            kind = canonical_type(get("Issue type")) or get("Issue type")
            p.findings.append(Finding(
                issue_type=kind, severity=canonical_severity(get("Severity")) or get("Severity"),
                span=get("Span"), why=get("Why"), fix=get("Fix"), wrong=get("Wrong text"),
                rule=get("Rule").upper(),
                hallucination=get("Hallucination").lower() in ("yes", "y", "true", "1") or kind == "MT hallucination",
                repeat_of=_int(get("Repeat of")), kana_exception=get("Kana exception"),
            ))
        norm = lambda t: t.replace("\r\n", "\n")
        targets = list(dict.fromkeys(norm(t) for t in targets))
        if len(targets) > 1 and old:
            targets = [t for t in targets if t != old.revised] or targets
        if len(targets) > 1:
            problems.append(f"segment {seq}: rows have conflicting revised targets")
            continue
        if targets and old and targets[0] == ILLEGAL_CHARACTERS_RE.sub("", old.revised):
            targets = [old.revised]
        if seg.locked:
            p.revised = seg.current
        elif not p.findings:
            p.revised = seg.original
            if targets and one_line(targets[0]) != one_line(seg.original) and "drop" not in decisions:
                problems.append(f"segment {seq}: no errors left, so Revised target must equal the original")
                continue
        else:
            p.revised = targets[0] if targets else ""
            if p.revised == ILLEGAL_CHARACTERS_RE.sub("", seg.original):
                p.revised = seg.original
        errs = check_proposal(p, seg, snap.profile)
        if seg.problem and not seg.locked:
            errs.append(f"snapshot is incomplete for this segment ({seg.problem})")
        if seg.has_tags and not seg.locked and p.revised != seg.current:
            errs.append("segment has inline tags; edit it by hand and mark it reject")
        if errs:
            problems += [f"segment {seq}: {e}" for e in errs]
            continue
        if needs_change(seg, p):
            approved.append(p)
            counts["approved"] += 1
    ok = {p.seq for p in approved}
    # Other segments keep what is already in the portal.
    kept = {}
    journal = path.parent / "applied.jsonl"
    if journal.exists():
        import json
        for e in map(json.loads, journal.read_text(encoding="utf-8").splitlines()):
            kept[e["seq"]] = [Finding(x["issue_type"], x["severity"], "", "", "") for x in e["errors"]]
    merged = approved + [
        Proposal(s.seq, kept.get(s.seq, [Finding(e.issue_type, e.severity, "", "", "") for e in s.errors]))
        for s in snap.segments if s.seq not in ok]
    problems += [m + " (approve the earlier segment or clear 'Repeat of')"
                 for m in check_repeats(merged) if int(m.split()[1].rstrip(":")) in ok]
    return approved, problems, counts
