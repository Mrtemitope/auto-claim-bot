"""Unit checks for scoring job detection and Groq response parsing."""

from bot.translator.ai_engine import parse_score_response
from bot.translator.issue_type_map import ui_issue_label
from bot.translator.job_kind import is_scoring_job, job_filename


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


def test_ui_issue_label():
    assert ui_issue_label("Markup tag") == "Markup tag"
    assert ui_issue_label("Punctuation") == "Punctuation"
    assert ui_issue_label("Mistranslation") == "Mistranslation"
    assert ui_issue_label("") == "Mistranslation"
