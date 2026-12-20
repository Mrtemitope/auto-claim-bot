# LLM proofreader calibration (Development course)

**Source:** Caro Serani — *We Should Work Together* / error categories module.  
**Scope:** General training for **every scoring job** (with `scoring_rubric.txt` and `strings_fmtpe_core.md`).

Annotations from scoring feed the **LLM translation fine-tuning pipeline**. Consistent scoring helps scientists improve the LLM; inconsistent scoring makes that feedback useless. Inter-proofreader alignment in a recent experiment was **54%** — not good enough. Everyone must calibrate to the **same standard**.

## Four skills (most variation in practice)

1. **Choosing the right error category**
2. **Calibrating severity** — Minor vs Major vs Critical
3. **Completing scoring with comments** — four-element checklist
4. **Knowing when to leave it alone** — only edit when needed

## How to improve (open-book)

On the job you always have the **LLM Output Validation Style Guide** and the **Style Guide for the content type** (and appendices). Training teaches **how to think through decisions**, not memorising every rule. Project types differ — **adapt using the SG** when in doubt.

Examples in the course are adapted from in-house expert review data.

---

## Error categories

### #1 rule for category selection

Errors are judged **only** by the mistake’s **impact on usability** of the text for its **original purpose**.

Categorisation splits the error library into channels for structured feedback to **the LLM** and **the teams improving it**. Wrong categories **break that feedback loop**. The main scoring mistake is focusing on **cause** (what the engine did) instead of **effect** (what the reader gets).

### Categorise by effect — focus on reader impact

**Cause vs effect example:** Source *Do not dry clean this shirt* — if **not** is missing in the target, the reader may read *do dry clean*.  
- **Cause:** Omission (a word was left out).  
- **Effect:** **Mistranslation** (meaning changed). → Choose **Mistranslation**.

**Start with one question:** *Is the MEANING different in the target compared to the source?*

Not every category is available on every project type — **check the Style Guide** for the allowed list.

### Decision flow (always confirm categories against project SG)

1. Does the target convey a **different meaning** than the source (reader would understand something else)?  
   - **Yes** → Not Unidiomatic Style; consider **Mistranslation** (and other accuracy types as appropriate).  
   - **No** → Meaning preserved; awkwardness alone may be **Unidiomatic style** if bad enough for the project.

---

## Classic confusions

### 1. Mistranslation vs Unidiomatic style

| | Mistranslation | Unidiomatic style |
| --- | --- | --- |
| Meaning preserved? | No — wrong or misleading | Yes — technically correct |
| Reader impact | Confused or misled | Understands but text feels wrong |
| Key test | Would the reader get the **wrong** idea? | Right idea, **awkward** delivery? |

- Unidiomatic style feels “off” to a native but **has not lost meaning**. Only if awkwardness **loses meaning** can it be mistranslation.  
- Alignment study: linguists often scored **0%** on unidiomatic style — errors **missed** or mis-bucketed as **Mistranslation**.  
- **Do not** default to Mistranslation when meaning is preserved but unnatural → use **Unidiomatic style** when the category exists.

### 2. Punctuation? Spelling? Organization style?

1. **Start with the Style Guide.** Explicit rule there → **Organization style**.  
2. Else: **word** written wrong (spelling/caps) → **Spelling**. **Format** (punctuation/spaces) → **Punctuation** or **Whitespace**.

| Category | Covers | Key question |
| --- | --- | --- |
| Punctuation | Marks, dash type, hyphen before colon, etc. | Is it punctuation? |
| Whitespace | Double spaces, leading/trailing, number+unit gaps, extra breaks | Is a space wrong, missing, or extra? |
| Spelling | Misspelling, wrong capitalisation at word level | Is the **word** itself wrong? |
| Organization style | Project SG/appendix rules (e.g. caps on values, gender-neutral rules) | Is there an **explicit** SG rule? |

### 3. Phantom “Inconsistent with termbase”

Before marking **Inconsistent with termbase**: ask **Was a Primary TB entry shown for this segment?**

| TB entry shown? | Term wrong vs TB | Category |
| --- | --- | --- |
| **Yes** | Target ignores correct TB term | **Inconsistent with termbase** |
| **No** | — | **Not** inconsistent with TB — pick another category (e.g. mistranslation, inconsistent terminology) |

Teams have marked dozens of false TB errors per job when **no TB was displayed**. Only flag TB when the UI showed a Primary TB entry and the target **ignored** it.

### Closing (categories)

Correct categorisation is **not subjective** when you use guidelines + **reader impact** + elimination. Ask the right questions (meaning first, then SG, then TB presence).

---

## Severity calibration (Minor / Major / Critical)

**Source:** Caro Serani — *Severity Calibration*.

### Core question

**Can the reader figure out the correct meaning despite the error?**

- If **no** → severity is higher (often **Major** or **Critical** depending on project rubric).
- If **yes** → often **Minor** (or None) when the issue is cosmetic or easily recovered from context.

Severity is **not subjective** — it is defined by **reader impact** (same philosophy as categories: effect on usability).

### Alignment gap

In one experiment, proofreaders agreed on **category ~91.5%** but on **severity only ~53.2%**. All 22 severity disagreements were one-directional (one rater always Major, the other always Minor on the **same** issues). Category agreement is not enough — severity must be calibrated too.

### Minor vs Major (course framing)

| | Minor | Major |
| --- | --- | --- |
| Reader | Can still get the **right** meaning despite the flaw | Gets the **wrong** idea, or meaning is **not** reliably recoverable |
| Typical issues | Small punctuation, spacing, spelling, light style that does not change facts | Clear **accuracy** / terminology mistakes that change what the text **means** or **does** |

Use project Style Guide + LLM Output Validation guide for **Critical** thresholds (safety, broken tags, source left untranslated, etc.).

### Worked example (quiz)

**Source concept:** *Brake pad **wearing** indicator*  
**Target error:** *Brake pad **gripping** indicator*

- **Wearing indicator** = signals pad **wear** / replacement need.  
- **Gripping indicator** = suggests **grip** / friction — a different function.

A reader cannot reliably infer the correct meaning from “gripping.” This is a **meaning-changing** technical mistranslation → **Major** (not Minor).

**French spacing:** *Longueur:* missing space before colon → **Minor** (reader sees formatting issue, meaning still clear).

**Safety inversion:** Source *in case of emergency, use…* → target *do not use…* → **Critical** (health/safety; user could be harmed).

### “None” severity (LLM output validation)

For LLM validation, score only **Minor, Major, Critical**. **None** is not valid for this work but may appear from system auto-processes.

- In Scoring → **Job** view, check the severity grid for **None** counts; fix each (e.g. Mistranslation with None).
- Filter the error log by **None** to clear them quickly.
- Tip: disable **auto-propagation** in ATMS to reduce None appearing.

---

## Commenting requirements (four fields)

Missing category, severity, or comment drives **~86.4% rework** — highest in the pipeline. Incomplete rows have **zero value** to the LLM improvement loop.

Every scored correction must include:

1. **Error category** (MQM type)
2. **Severity** (Minor / Major / Critical — not None)
3. **Comment** — root cause **and** how to avoid it (teacher-mode, not preference)
4. **“Repeated error” label** — only from the **2nd occurrence onward** of the **same specific** mistake

### Comment anatomy (What / Why / How)

| Element | Purpose | Example fragment |
| --- | --- | --- |
| What | State error objectively | “Translation added ‘within 24 hours’ — not in the source.” |
| Why | Real-world impact | “False expectation on response time.” |
| How | Correct approach | “Translate only source content. Hallucination.” |

Full ideal comment weaves all three; shorter acceptable if What + Why + How still clear.

### Repeated errors (not “another error in same category”)

Same **specific** mistake repeated across segments (e.g. *for* → *dla* in seg 7, 8, 9…) = one **original** + further **repeated** instances.

Rules:

- Add exactly **`Repeated error`** or **`repeated error`** (two words, space required; not `Repeatederror` / not `Repeated` alone).
- From **2nd occurrence onward** only (first occurrence: full comment, **no** repeated label).
- **Still** write a complete comment on repeated rows — not label-only.
- **Same severity** as the original on every repeated instance.
- **Score every segment** — do not skip because segment 5 was already scored.

**Quiz:** *recieve* → *receive* in segments 5, 18, 31; seg 5 scored Spelling Minor with full comment → segments **18 and 31:** Spelling Minor + **comment + “Repeated error”**.

---

## If it’s not wrong, don’t fix it

No **preferential** corrections. Edit only when you can mark **Minor, Major, or Critical**.

- Preference ≠ error; inconsistent preferences poison the training signal and can add new errors.
- Do not score segments where you made **no** correction.
- “None” preferential noise is invalid for LLM validation.

**Traps:** (1) Changing acceptable text because you’d phrase it differently. (2) Logging scores without a real fix.

### Part 1 wrap-up — five calibration pillars

1. **Category:** *Is the meaning different?* → decision tree  
2. **Severity:** *Would a reader be confused?* → Minor (no) / Major (yes) / Critical (harm)  
3. **Completeness:** category + severity + comment (+ **Repeated error** when required)  
4. **Overscoring:** *Wrong or just different?* → score only real errors  
5. **Repeated errors:** exact **Repeated error** from 2nd instance; same severity; full comment  

**Decision shortcuts**

| Unsure between… | Ask… |
| --- | --- |
| Mistranslation / Unidiomatic style | Wrong idea vs right idea awkwardly? |
| Punctuation / Spelling | Punctuation mark vs how the **word** is written? |
| Spelling / Organization style | **Explicit** Style Guide rule? |
| Inconsistent with TB / Mistranslation | **Primary TB entry** shown? |
| Minor / Major | Reader can get correct meaning **despite** the error? |
| Error / Overscoring | **Wrong** or just **preference**? |

---

## Part 2 — Severity special (Andy Rogers)

Builds on Part 1. Focus: **severity alignment** — same error scored Minor / Major / Critical by different linguists breaks pipeline prioritisation.

**Three focus areas:** (1) **Critical** threshold, (2) **Major vs Minor** by end-user impact, (3) **None** — not valid for this content type.

### Critical threshold

**Question:** *Could this error harm the user or Amazon?*

**Critical** when the error can cause **health, safety, legal, financial** harm, violate **geopolitical** usage rules, **damage reputation**, impact **company finances**, or **crash the application**.

Shift mindset: not *“How big is the mistake?”* but *“How bad is the consequence?”*

**Directionality:** Do not auto-label health/finance as Critical. Ask whether the **target text can harm** user or Amazon. **Extra caution/warning** that was not in the source may be wrong but **not Critical** if it does not create harm.

**Part 2 Critical examples (severity)**

| Scenario | Severity | Rationale |
| --- | --- | --- |
| Source *anti-allergic*… target adds **may cause allergies** (over-warning) | **Not Critical** | Warning encourages caution; does not harm. **Would be Critical if reversed** (allergenic product called *anti-allergic*). |
| Source *anti-allergic*… target hides allergy risk on a product that **causes** allergies | **Critical** | User harm from false safety claim |
| *Do not use near open flame* → *Use near open flame* | **Critical** | Safety — directs unsafe action |
| *46GB storage* → *64GB storage* | **Not Critical** | Wrong spec / disappointed expectation; not harm tier (still score — likely **Major**) |
| *Do not bleach* → *Bleach* (Part 1 assessment) | **Major** | Serious care error; not injury/legal/financial Critical bar |
| *Emergency use* → *do not use* (Part 1) | **Critical** | Physical harm from wrong instruction |

### NONE + auto-propagation (Part 2 reminder)

NONE is **invalid** for LLM Output Validation. Auto-propagation copies repeated errors with **NONE** (blue arrow on target).

1. Click blue arrow → deactivate auto-propagation  
2. Set severity = **same as original** (Minor / Major / Critical)  
3. Add **Repeated error** to comment  

NONE = invisible to pipeline = wasted work.

### Major vs Minor (Part 2)

**MINOR:** Little or **no** impact — reader unaware or still gets the message (spelling unchanged in meaning, hyphen, awkward but clear, capitalization).

**MAJOR:** Reader **confused**, **misunderstands**, or gets **wrong information** (below Critical): e.g. **7MP front camera** omitted from spec list; **2 meters** → **2 centimetres**.

**Underscoring trap:** Do **not** default to Minor when unsure. Ask: *Is there a noticeable effect on the end user?* If **possibly** → **Major**.

| Part 2 drill | Severity |
| --- | --- |
| *maximum depth of 2 meters up to 30 minutes* — depth measurement wrong | **Major** |
| *comfortable, breathable* → *breatheable* (spelling) | **Minor** |

### Part 2 assessment (5/5 reference)

| # | Scenario | Severity / action |
| --- | --- | --- |
| 1 | iPhone 15 **later** → **earlier** | **Major** (wrong compatibility / purchase decision) |
| 2 | Medicine: **Do not expose** >60°C → **Expose** | **Critical** (harmful action) |
| 3 | **Premium** → equally valid synonym, SG OK | **Not an error** (preferential) |
| 4 | **Green** → **Grey** in color list | **Major** (wrong option; can’t infer from context) |
| 5 | **250 g** → **250 grams** | **Not an error** (same fact; g and grams both OK) |

### Part 2 wrap-up — two-question toolkit

1. **Could this cause harm?** → If **yes**, **Critical**.  
2. **Is the end user experience impacted?** → If **yes**, **Major**; if **no**, **Minor**.

Style Guide + appendices remain the source of truth for project specifics.

---

*Last updated: 2026-12-20 — Part 1 + Part 2 calibration (assessments passed).*