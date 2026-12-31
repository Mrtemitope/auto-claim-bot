# Scoring jobs (LLM Output Validation, ja → zh-CN)

The bot drafts a review sheet and writes only the rows you approve. It never clicks **Complete** on a scoring job.

## Steps

Install the new dependency (`pip install -r requirements.txt`) and stop `python -m bot.main` first, because both use the same browser profile. The job id is the number after `/job/` in the editor URL.

```bash
python -m bot.scoring snapshot 201382093   # reads the job, changes nothing
python -m bot.scoring draft 201382093      # writes data/scoring/201382093/review.xlsx
# review the sheet, then:
python -m bot.scoring check 201382093      # validates your decisions
python -m bot.scoring apply 201382093 --limit 3   # try a few segments
python -m bot.scoring apply 201382093      # the rest; finished segments are skipped
```

Then look over the job in the portal and complete it yourself.

Try a slice first with `--segments 1-30,853` on `snapshot` and `draft`. Use `snapshot --fresh` afterwards for the full job.

## What each step does

- **snapshot** saves every segment's target, existing errors, termbase entries and context note to `snapshot.json`. Rerunning it resumes after an interruption. The untouched LLM output comes from **Previous** in the Scoring panel. The "LLM Output TM" picks up confirmed edits, so it is only a fallback when Previous is missing.
- **draft** scores each unlocked segment with the guides in `bot/scoring/guides/`. Invalid answers are sent back to the model. A second pass reviews every segment with an error, a doubt, or a warning sign. Segments where the client asked for the original target back get no new errors. Kana left in a person's name is one Minor Untranslated error per name, and the sheet warns when leftover Japanese is handled another way or the same Japanese gets different fixes. Similar locked segments from the same job are shown to the model as examples of accepted wording. Errors the client confirmed on known originals use the prepared answers in `client_feedback.json`, and other segments with the same mistake are shown that correction. Repeated errors are linked and given the same category, severity, rule and fix. Progress is cached.
- **check** and **apply** refuse a draft built on outdated original targets. They also refuse any row that breaks a hard rule: errors on locked segments, `None` severity, an error without an edited target, a span that is not exact source text, Japanese kana in the fix, or a repeat that differs from the first occurrence.
- **apply** replaces the errors on each approved segment and reads the result back. It skips segments someone edited in the portal after the snapshot. `applied.jsonl` records the state before and after each write. The editor's "Saving segments … failed" banner does not stop the run. Afterwards the bot reloads the editor, checks those segments and writes a lost change once more. The bot reaches distant segments by scrolling a short step at a time. Empty placeholder rows at the edge of the window do not stop the scroll. When the target row is on screen, the bot waits for that row's text.

Comments are built in code: `[Repeated error - ]Span: "<source>" | Why: <reason> | Fix: <text>`.

## Review sheet

Set **Decision** to `approve`, `reject` or `drop` and edit the green cells. The Summary sheet explains each choice. `--approve-clean` also approves undecided rows that have no warning and no client feedback.

## Options

| Option | Use |
| --- | --- |
| `draft --originals FILE` | Supply untouched targets: JSON `{"853": "..."}`, or CSV/XLSX with `Segment` and `Target` columns (the corrections export works) |
| `draft --profile LMTPE` | Exclude the categories LMTPE does not use. Default comes from the job references |
| `draft --replace` | Archive the current sheet and draft again |
| `snapshot --fresh` | Archive everything for the job and read it again |

| Variable | Default | Use |
| --- | --- | --- |
| `SCORING_REASONING_EFFORT` | `medium` | xAI reasoning effort |
| `SCORING_CHECK_MODEL` | same model | Model for the second pass |
| `SCORING_LOAD_WAIT_MS` | `5000` | Longest wait for a screen of rows to load before scrolling on |
| `SCORING_CONCURRENCY` | `4` | Parallel model calls |
| `SCORING_STRICT_SPACING` | `false` | Also report missing spaces around Latin letters and digits |
| `SCORING_AUTO_DRAFT` | `false` | Let the main loop snapshot and draft scoring jobs |
| `SCORING_DIR` | `data/scoring` | Where job files go |

## Limits

- Segments with inline editor tags are left for manual editing.
- The selectors for existing error cards and their delete button were not checked on the live portal. If reading or deleting fails, send the files in `data/scoring/<job>/debug/` and `logs/scoring.log`.
- Only the general rules of the zh-CN appendix are included. Project-specific exceptions are left out.
