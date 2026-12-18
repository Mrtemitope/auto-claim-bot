# ATMS Scoring UI (from CAT-Scoring-Tutorial.mp4)

Source: `C:\Users\HomePC\Downloads\CAT-Scoring-Tutorial.mp4` (~9 min). Frames every 12s in `scoring_tutorial_frames/`.

## Layout

- Left: segment grid (Source | Target | status icons).
- Bottom-right tabs: **CAT | Search | QA | Changes | Scoring**.
- Scoring jobs: click **Scoring** so the right sidebar is the scorecard.

## Scoring sidebar

- Toggle **Viewing: Job | Segment**.
- **Job**: matrix of issue types × severity (None / Minor / Major / Critical) + Error Log of all scored segments.
- **Segment**: for the focused row — **Changes to target** (Previous vs Current) + **Errors** list.

## Per-segment click path (Segment view)

1. Select the segment in the grid (row highlights).
2. Click **Add Error**.
3. Modal **Choose Issue type** — pick one leaf type (e.g. Accuracy → Mistranslation).
4. Modal **Choose severity** — None | Minor | Major | Critical.
5. Error card appears, e.g. `1: Mistranslation [Critical]`.
6. Click **Add note** → type short note → **Save** (or Cancel).
7. Move to the next segment. Repeat only when Groq says there is an error.

Empty scorecard copy: *"The scorecard is empty. Select a segment and start adding errors."*

## Issue type menu (exact labels from tutorial)

- **ACCURACY:** Addition, Mistranslation, Omission, Untranslated
- **DESIGN** (group; expand when needed)
- **FLUENCY:** Grammar, Grammatical register, Inconsistency, Spelling, Typography, Unintelligible
- **LOCALE CONVENTION**
- **STYLE**
- **TERMINOLOGY**
- **VERITY:** Completeness, Legal requirements, Locale-specific content

Severity colors in UI: Minor = yellow, Major = orange, Critical = red. **None** is selectable (tutorial used Spelling + None with note "Repeat").

## Status icons

- Grey/green check = segment without a logged scoring error (or confirmed).
- Red **X** = segment has at least one scoring error.

## Job view after scoring

Error Log lists segments with colored tags (e.g. Segment 8 → Mistranslation). Totals row counts None / Minor / Major / Critical.

## Bot mapping

| Step | Automation |
| --- | --- |
| Enter Scoring | Click bottom tab `Scoring` after editor loads |
| Review | Groq + `scoring_rubric.txt` + `strings_fmtpe_core.md` on source/target (+ context note if readable) |
| No error | Skip Add Error; next segment |
| Error | Add Error → issue type → severity → note → Save |
| Batch | 50 segments, then next 50 |
| Finish | Existing Complete on jobs list after last batch |

Detection of scoring jobs stays on the **Current Jobs** filename (`audit…` / `QA…`), not on the Scoring tab alone (MTPE editors may also show a Scoring tab).
