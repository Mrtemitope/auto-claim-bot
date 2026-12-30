"""Data carried from snapshot to review sheet to the editor."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields


def _load(cls, data: dict):
    known = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class Term:
    source: str
    target: str
    priority: str = ""  # "TB*", "TB**" or "TB"
    forbidden: bool = False
    details: str = ""
    tb_name: str = ""


@dataclass
class LoggedError:
    issue_type: str
    severity: str
    note: str = ""


@dataclass
class Segment:
    seq: int
    source: str
    current: str
    locked: bool = False
    confirmed: bool = False
    repetition: bool = False
    has_tags: bool = False
    original: str = ""
    origin: str = ""  # where `original` came from
    origin_warning: str = ""
    previous: str | None = None
    tm_matches: list[dict] = field(default_factory=list)
    terms: list[Term] = field(default_factory=list)
    context: str = ""
    errors: list[LoggedError] = field(default_factory=list)
    inspected: bool = False  # panels were read for this row
    problem: str = ""  # snapshot could not read this row reliably

    @classmethod
    def from_dict(cls, d: dict) -> "Segment":
        seg = _load(cls, d)
        seg.terms = [_load(Term, t) for t in d.get("terms", [])]
        seg.errors = [_load(LoggedError, e) for e in d.get("errors", [])]
        return seg


@dataclass
class Snapshot:
    job_id: str
    filename: str = ""
    url: str = ""
    total: int = 0
    created: str = ""
    profile: str = "FMTPE"
    references: list[str] = field(default_factory=list)
    logged_total: int | None = None
    warnings: list[str] = field(default_factory=list)
    complete: bool = False
    segments: list[Segment] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "Snapshot":
        snap = _load(cls, d)
        snap.segments = [Segment.from_dict(s) for s in d.get("segments", [])]
        return snap

    def by_seq(self) -> dict[int, Segment]:
        return {s.seq: s for s in self.segments}


@dataclass
class Finding:
    issue_type: str
    severity: str
    span: str
    why: str
    fix: str
    wrong: str = ""  # offending text in the original target
    rule: str = ""  # citation id
    hallucination: bool = False
    repeat_of: int | None = None
    kana_exception: str = ""


@dataclass
class Proposal:
    seq: int
    findings: list[Finding] = field(default_factory=list)
    revised: str = ""  # desired final target
    flags: list[str] = field(default_factory=list)  # reasons a human must look
    client_note: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> "Proposal":
        p = _load(cls, d)
        p.findings = [_load(Finding, f) for f in d.get("findings", [])]
        return p


def to_dict(obj) -> dict:
    return asdict(obj)
