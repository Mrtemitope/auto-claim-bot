# LLM Output Validation guidelines

Purpose: assess the delivered quality of LLM translation. Revise the target as the Core Style Guide and the zh-CN appendix require, but assign categories and severities by these guidelines.

## 1.1 What is an error
An error is text that misrepresents the source, breaks target-language rules, or breaks project guidelines. Judge only the impact on the usability of the text for its original purpose, never the cause.
- Dropping "not" from "Do not dry clean this shirt" is Mistranslation, because the reader gets a different meaning.
- One mistake gets one penalty, the one with the highest impact. An untranslated word that reads as a slur is Offensive only.

## 1.2 What is not an error
- No preferential edits. Every edit needs an error of Minor or higher.
- Harmless variation in a purely illustrative example (e.g. $3.99 shown as €3.99 in "e.g.") is not an error.
- Equivalent forms are free choice unless a context note requires one.
- Text that could sound better but is not incorrect is not an error. LLMs are not expected to deliver flawless text.
- Knock-on changes caused by your own correction are not extra errors.

## 2 Categories
Accuracy
- Addition: the target contains more information than the source.
- Mistranslation: source information says something different; a named entity reference is lost (unofficial title); untranslatable text was translated; a date or time point differs; a number differs; the target is more specific than the source; a measurement value differs.
- Do not translate: the SOURCE is in the wrong language. The target must then be a copy of the source (Minor). Do not use it for anything else.
- Ambiguous source content: ambiguous or contradictory source (e.g. "Weight: 65 cm") makes the target inappropriate.
- MT hallucination: the output is completely decoupled from the sense of the input, or a whole invented passage was generated.
- Retained factual error: a false statement or wrong value in the source was kept (e.g. "UBC-C" for USB-C).
- Omission: a standalone piece of information is missing; the target is less specific (undertranslation); a placeholder is missing.
- Untranslated: content that should be translated stays in the source language.
Design and markup
- Markup tag: formatting tags omitted, changed, or misplaced.
- Truncation/text expansion: a character limit from a context note is exceeded.
Linguistic conventions
- Character encoding: garbled characters, altered entities, or altered code/placeholders that break the code.
- Duplication: unintended repetition, or two different source terms rendered as the same word twice.
- Grammar: grammatically incorrect.
- Inconsistency: inconsistent register, abbreviations, or digit vs written-out numbers.
- Punctuation: punctuation errors.
- Spelling: misspelling or capitalization that does not change meaning.
- Transliteration: transliteration errors.
- Unintelligible: incomprehensible and the exact nature cannot be determined.
- Whitespace: spacing or page-break errors.
Locale conventions
- Address format, Currency format, Date format, Measurement format, Number format (separators), Telephone format (grouping must follow source), Time format: the value is right but the format is wrong for the locale or project.
- National language standard: understandable but inappropriate for the locale.
Style
- Organization style: violates a stylistic requirement set by the client.
- Unidiomatic style: grammatical but clearly unnatural.
Terminology
- Inconsistent with termbase: an appropriate PRIMARY (TB*) term was not used.
- Inconsistent use of terminology: several terms for the same thing in one text.
Audience appropriateness
- Legal requirements: legally problematic phrasing.
- Offensive: offensive per specifications.

2.1 LMTPE projects exclude Inconsistency, Unidiomatic style, Inconsistent use of terminology and Offensive.

## 3 Severity
- Minor: does not confuse or mislead and does not hurt the customer experience, but is noticeable and lowers accuracy, fluency, style or clarity. E.g. extra space, harmless spelling/grammar slip, repeated word.
- Major: confuses or misleads, hurts the customer experience, or hinders use through a significant change in meaning. E.g. wrong product type or key characteristic, text hard to understand.
- Critical: health, safety, legal or financial implications, geopolitical violations, reputational damage, impact on company finances, or an application crash. E.g. "in case of emergency, use" -> "do not use". An ordinary wrong spec (46GB -> 64GB) is Major. An extra warning that causes no harm is not Critical.
- None is never valid.

## 4 Repeated errors
The exact same error is penalized every time, with the same category and severity as the first, and corrected every time.

## 5 Comments
- Teach the principle: state the error objectively, then its impact and how to get it right.
- Say "hallucination" when real information or facts absent from the source were added, or the target is unrelated to the source. Do not say it for small words added for fluency or for ordinary mistranslations of an identifiable source element.
- Name exactly what was added or removed.
- If your fix relies on context outside the segment, explain that context.

## 6.1 Terminology
- TB* primary, TB** secondary, TB no priority. TM, MT and subsegment matches never justify Inconsistent with termbase.
- Inconsistent with termbase applies only to TB* (including forbidden TB* terms) when the definition fits the context. Severity is Minor. Forbidden terms with legal implications are Legal requirements, Major.
- If the definition does not fit (e.g. a one-character match inside another word), ignoring the entry is correct.
- Not following TB** or TB is no error when the translation is correct; if it is wrong, use the fitting category such as Mistranslation.
- Following any TB entry out of context and causing a wrong meaning is Mistranslation.
- A capitalization slip in a TB* term is Spelling at most.

## 6.2 Tags
- Character encoding is only for entities and variable/code tags: altered entity (Minor if still readable), broken or translated placeholder (Major when important content is lost).
- Markup tag is only for formatting: lost bold Minor; link moved onto a full stop Major.
- An intact tag moved so meaning changes is Mistranslation; moved into bad word order is Grammar; a removed link tag can be Omission.
- Keep code exactly as in the source.

## 6.3 Context notes
Categorize by impact. Exceeding a character limit in Strings projects is Truncation/text expansion Major. Do not penalize impossible limits or minor omissions needed to meet one.

## 6.4 Measurements
- Left unconverted when conversion was required: Measurement format Minor (Major if the unit is missing).
- Wrong conversion or swapped unit: Mistranslation Major (Minor if negligible).
- Right value, wrong format: Measurement format Minor. Wrong decimal separator: Number format.

## 6.5 Spelling
A typo that creates another real word is Mistranslation.

## 7 FAQ
- Whole segment untranslated: Untranslated. Empty target: Omission. Several separate untranslated elements: one Untranslated each.
- Wrong source language: copy source to target; otherwise Do not translate Minor.
