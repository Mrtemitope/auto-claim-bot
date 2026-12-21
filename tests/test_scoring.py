"""Unit checks for scoring job detection and Groq response parsing."""

from bot.translator.ai_engine import parse_score_response
from bot.translator.issue_type_map import ui_issue_label
from bot.translator.job_kind import is_scoring_job, job_filename, weighted_words_from_job_card
from bot.translator.scoring_job import contiguous_pending_rows
from bot.translator.scoring_progress import job_open_priority
from bot.translator.segment_processor import SegmentProcessor


def test_scoring_names():
    assert is_scoring_job(
        "audit_mqm_input_retail_ja_jp_zh_cn_translations_261216_batch1_part1.xlf 29301 words"
    )
    assert is_scoring_job("QA_review_batch.xlf")
    assert is_scoring_job("qa_something.xliff")
    assert not is_scoring_job("retail_ja_jp_zh_cn_translations.xlf")
    assert not is_scoring_job("mtpe_job.xlf")


def test_job_filename():
    assert job_filename(
        "audit_mqm_input_retail_ja_jp_zh_cn_translations_261216_batch1_part1.xlf 29301 words"
    ).startswith("audit_mqm")


def test_weighted_words_from_job_card():
    card = (
        "Pasted text.txt 146 words / 1 files / - days Complete Open "
        "Due Date November 4, 2026 12:00 PM EST Price €4.32 Media Type Website "
        "Language Arc ja-JP ➡ zh-CN Wordcount (Raw/Weighted) 146 / 74 "
        "Subject Internet, E-Commerce"
    )
    assert weighted_words_from_job_card(card) == 74
    assert weighted_words_from_job_card(
        "job.docx 2,149 words Wordcount (Raw/Weighted) 2,149 / 1,094"
    ) == 1094
    assert weighted_words_from_job_card("job.xlf 51 words / 1 files") is None


def test_parse_score_response_ok():
    result = parse_score_response('{"errors":[],"corrected_target":""}')
    assert result["errors"] == []
    assert result["corrected_target"] == ""


def test_parse_score_response_error_with_fix():
    raw = (
        '{"errors":[{"issue_type":"Mistranslation","severity":"Critical",'
        '"note":"create vs delete"}],'
        '"corrected_target":"With DynamoDB, you can create database tables."}'
    )
    result = parse_score_response(raw)
    assert len(result["errors"]) == 1
    assert result["errors"][0]["issue_type"] == "Mistranslation"
    assert result["errors"][0]["severity"] == "Critical"
    assert "create" in result["corrected_target"]


def test_contiguous_pending_rejects_large_jump():
    rows = [{"seq": s} for s in [48, 49, 50, 65, 375, 376]]
    got = contiguous_pending_rows(rows, resume_at=48, max_gap=25)
    assert [int(r["seq"]) for r in got] == [48, 49, 50, 65]


def test_window_seq_gap_detection():
    assert SegmentProcessor.window_has_seq_gap([1, 2, 3, 40], 25) is True
    assert SegmentProcessor.window_has_seq_gap([1, 2, 3, 20], 25) is False


def test_dom_jump_ignores_segments_before_resume():
    rows = [{"seq": n} for n in [1, 2, 3, 378, 379, 380]]
    assert SegmentProcessor.dom_has_seq_jump(rows, resume_at=378, max_gap=25) is False


def test_dom_jump_detects_hole_after_resume():
    rows = [{"seq": 60}, {"seq": 400}]
    assert SegmentProcessor.dom_has_seq_jump(rows, resume_at=60, max_gap=25) is True


def test_job_open_priority_part1_before_part2():
    p1 = "audit_mqm_input_retail_ja_jp_zh_cn_translations_261216_batch1_part1.xlf"
    p2 = "audit_mqm_input_retail_ja_jp_zh_cn_translations_261216_batch1_part2.xlf"
    assert job_open_priority(p1) < job_open_priority(p2)


def test_ui_issue_label():
    assert ui_issue_label("Markup tag") == "Markup tag"
    assert ui_issue_label("Punctuation") == "Punctuation"
    assert ui_issue_label("Mistranslation") == "Mistranslation"
    assert ui_issue_label("") == "Mistranslation"
