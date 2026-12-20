# Scoring instructions pack

Used only when a Current Jobs row name starts with `audit` or `QA` (case-insensitive).

Normal MTPE jobs never load this pack. They keep DeepL draft + portal QA + Groq fix as today.

## Files

| File | Role |
| --- | --- |
| `scoring_rubric.txt` | Short system prompt: JSON shape, issue types, severity, what not to flag |
| `strings_fmtpe_core.md` | Full Strings FMTPE Core rules pasted from training (project types, accuracy, tags, TB, RME XLIFF) |
| `llm_proofreader_calibration.md` | **Development course on LLM proofreader calibration** — loaded for every scoring job (no extra job tag) |

## Saving course knowledge

1. **Narrative / modules** — paste into `llm_proofreader_calibration.md` under the section headers.
2. **Short prompt bullets** — add objects to `guidelines.json` → `llm_calibration`, same shape as `style_rules`:

```json
{"rule": "…", "example": "…"}
```

Those bullets are included in every `score_segment` call and in QA fixes (via `GuidelinesManager.get_qa_prompt_rules`).

Quiz answers for the calibration course should come from these two places once the material is filled in.

## Detection (jobs list)

Before Open, read the job filename / row label (`bot/translator/job_kind.py`):

- starts with `audit` → scoring path
- starts with `qa` → scoring path
- otherwise → existing MTPE path unchanged

Example scoring names from the portal:

- `audit_mqm_input_retail_ja_jp_zh_cn_translations_261216_batch1_part1.xlf`
- Skill on those cards often shows `Scoring and Revision`

## Scoring path (option B)

1. Open job → Scoring tab (Segment view).
2. Batches of **50** segments.
3. Groq returns errors + `corrected_target`.
4. If errors: paste corrected target, then Add Error → issue type → severity → note → Save.
5. If no errors: confirm and move on.
6. After all batches: confirm remaining, run portal QA, Complete.

Ordinary MTPE still uses DeepL + portal QA only.
