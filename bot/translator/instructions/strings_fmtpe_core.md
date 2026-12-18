# Strings FMTPE Core (scoring reference)

Source: Amazon Translation Learn — Strings FMTPE Core book, pasted for the scoring bot.
Priority when rules conflict: Context note > Primary TB* > this style guide > Secondary TB** > TM.

Hard rule for every Strings job: never edit the source. Editing source breaks website code and client platforms.

---

## 2. Types of Strings projects

Identify project type from the Client field in Translator Portal. Shared style guides for all Strings work:

- Strings Core Style Guide (this document)
- Strings Language Appendices
- Strings QA Guidelines

### Project table (Client → TB / notes)

| Project | Client | Audience | Primary TB | Notes |
| --- | --- | --- | --- | --- |
| Prime Gaming | Prime Gaming | External | Global TB + Twitch Prime TB - Reviewed | it-IT, en-GB, tr-TR: Verity / Legal Requirements in appendices |
| Prime Gaming Marketing | Prime Gaming Marketing | External | Global TB + Twitch Prime TB - Reviewed | Same legal notes |
| FinOps | FinOps | Internal + external | Global TB | finops-localization@amazon.com |
| RME L&D | Reliability Maintenance Engineering Learning and Development | Associates | Global TB | XLIFF annex applies |
| Amazon Kids | Amazon Kids | Parents + kids | Global TB | ja-JP appendix company style |
| Devices | Devices | Device customers | Global TB | |
| AWS Builder Center | AWS Builder Center | Builders | AWSLoc Glossary + AWS Builder Center DNT TB | AWSLoc-PS SGs |
| AET Localization | AET - myHR TAS and related AET clients | Internal HR | Global TB | See AET section |
| CAPE Apps & Games | CAPE Apps & Games | Appstore | Global TB | |
| Prime Video L&D | Prime Video Learning and Development | Content partners | Global TB | |
| SPS | LOB_ContentType_Skill client IDs | Sellers / vendors / brands | Selling Partner TBs by LOB | Generic SPS + LOB + content-type exceptions |
| Amazon Learn | Amazon Learn | Internal | Global TB | |
| Employee Onboarding & Experience | Employee Onboarding & Experience | Internal | Global TB + People Engine TB | |
| Prime Video UX Localization | Prime Video Strings | End customers | Global TB + Character names + AO Titles + Channel name DNT | |
| Prime Video Carousel | Prime Video Carousel | PV customers | Same as UX | Max 10 words per title string (PSMS-ID) |
| Customer Service Stores Solutions | Customer Service Stores Solutions | Customers + CSAs | Global TB + Customer Service TB | Language-specific company style for some locales |
| Amazon Business Strings | Amazon Business Strings | B2B | Global TB + ABUX Exceptions | |
| Customer Service Amazon Business | Customer Service Amazon Business | Customers + CSAs | Global TB + ABUX AB + Customer Service TB | |
| CS Shipping and Delivery Support | Customer Service Shipping and Delivery Support | Agents | Global TB + Customer Service TB | |

### 2.1 Customer Service Stores Solutions

Customer-facing: friendly, helpful, direct. Help pages, blurbs, policies may need appendix tone.

Blurbs: use "I" not "we"; ownership; avoid maybe/should/probably. Structure: Hello → acknowledge → answer → educate (short) → Thanks for choosing Amazon. Translate blurb titles in snake_case. Translate bracket customizations; keep brackets. URLs at end of sentence.

Customer Service-facing: policies and references use breadcrumb titles with spaces around slashes. Localize gists and keywords.

### 2.2 AET

Self-service, Smart Forms / HR Cases, MyHR, Ivy, AtoZ, Benefits Experience. Compassionate Care uses respectful address when the locale has it. AtoZ has extra rules under mistranslation, untranslated, truncation, company style; check context notes and References.

Benefits: descriptions start with noun phrase; tile/card headings = benefit name; tile/card descriptions = one sentence, second person verb, no period.

### 2.3 SPS

Client ID format `LOB_ContentType_Skill`. Apply generic + SPS + LOB + content-type exceptions.

Seller Central content: UI strings, mass emails (SPACE/space in filename — no errors allowed), help, seller news, non-workflow blurbs.

Also: Vendor Central, Brand Registry, CTCM (blurbs + SMS), Paragon / P4A strings.

### 2.4 Amazon Business Strings

Tone: laid-back polite, clear, solution-oriented; serious on policies. No unsubstantiated superiority claims. UI strings clear and natural. No exclamation points.

---

## 3. Context Notes

Always read Context Notes (Tools → Context Notes / Alt+N). Instructions in notes beat TB/TM. Same string ID / PSMS-ID / Panther key = treat segments as one string. Size charts: product + gender in notes.

---

## 4. Accuracy

### 4.1 Addition

Do not add information, variables, or coding elements absent from the source.

### 4.2 Mistranslation

False TB matches: yellow highlight is not enough — definition must match usage.

Do not replace phone numbers, URLs, emails, trouble-ticket CTI paths, monetary amounts, or measurement units unless a context note says so. Report bad source units via ticket.

**SPS DNT:** dates words/abbreviations (order may localize); product attributes snake_case / single-word attributes; internal tool names (translate the word "tool" if present); ALL-CAPS; programming logic in `$()$`, `${}`, `{}`, `{{}}`, `[]`, `<>`, `%`, or after `$ARGS`. Lowercase inside those markers: translate. Mixed case: leave UPPER, translate lower.

Mass mail: do not translate coding labels in headers (`from =`, `subject =`, …); keep left of the alias.

Blurb: translate bracket options used in replies; DNT blurb titles, KnowledgeContentID / Public Alias / BCC / Expiration, coding labels.

Seller Central: DNT flat-file headers, CamelCase / hyphen / snake_case report headers and reason codes.

CTCM: DNT FreeMarker/list macros and tokens.

Prime Gaming: game/character names stay English unless TB or appendix requires transliteration.

Employee Onboarding: DNT uppercase placeholders in `[]`/`{}`; AWS UI labels; Trusted Advisor options; many team/event names per guide.

AET: DNT country/region codes, audience labels like Global, search pages, `banner-*` technical strings.

AtoZ: rewrite inside.hr language breadcrumbs to English (`…/fr/en/…`) except Canada `ca/fr_ca`. Inside Amazon placeholders stay English. DNT official team names.

Digital Devices / Alexa Support: titles in round brackets after keywords stay English for CSA jobs; DNT team names and acronyms; red TCA mass-mail instructions untranslated; AC3 UI elements untranslated; mass-mail square brackets untranslated.

Spectrum: translate UI (infinitive buttons); DNT blurb titles and gists; translate bracket choices when they are reply options.

CS SDS: program-specific title/gist rules; translate UI; EXR/LMIR leave `[TEXT]` untranslated; Off-Road SLS exceptions for Brazilian Portuguese.

### 4.3 Omission

Do not drop source info, variables, or coding elements.

### 4.4 Untranslated

Translate ordinary source words unless common in target or TB says otherwise. Translate generic product/feature names. Localize example placeholders in `[]`. Localize dummy personal names/emails for the locale. Translate text between `*`, `**`, `***`. Expand acronyms when a well-known target form exists. CS Stores Solutions: translate blurb titles like `block_data_privacy`.

---

## 5. Design and Markup

### 5.1 Markup Tag

Keep all formatting tags; reorder only for target fluency; fix tag errors before delivery. Retain Markdown (`*`, `**`, `~~`, `#`). Markdown links: `[anchor](url)` with no space before `(`. Prefer source formatting over a TM match that adds bold the source does not have.

### 5.2 Truncation / Text Expansion

Honor character limits in context notes or red overflow highlights.

AtoZ XML metadata: Title 80 Latin / 40 JA·KO / 30 ZH; Page Summary 150; Keywords bilingual source then target without spaces after commas; Banner 300.

Prime Video HVM/EOC: 30 characters (via context notes).

SPS SOP titles: max 128 bytes.

Prime Video Carousel: ≤10 words per PSMS-ID string (segments sharing a key share the limit).

---

## 6. Linguistic Conventions

### 6.1 Character Encoding

Keep XML/HTML entities. Template-code quotes stay straight ASCII `"`. Enable Context Notes. Untranslatable placeholders (blue tags or not) must match source exactly. ICU: do not modify placeholders; reorder for grammar. Message Format plural/select: constructs stay put; placeholders may move. Prefer Expand Tags / Message Format Friendly Tags. Check context note for plural instance (`one` / `many` / …).

RME: see Annex XLIFF — never delete, reorder, or pad tags.

Prime Gaming: `[text](url)` with no space; QA may flag space as Not allowed.

SPS country condition tags: keep both condition blocks; do not invent joining words that break country gating.

### 6.2–6.9

No duplicated text. Grammar must agree with plural/select forms. Placeholders in grammatical position. Same String ID must stay consistent. Terminal punctuation follows source presence; locale punctuation marks. Spell-check; capitalize UI as locale requires; keep brand capitalization (e.g. iPhone). Transliterate per appendix. Target must be intelligible. No double spaces; leading/trailing space only if harmless; no extra page breaks (use ¶ view).

---

## 7. Locale Conventions

Currency: keep symbol/code; adapt spacing/position. Dates: keep components from source; order/format per locale. Measurements: convert when colloquial/precise and unit wrong for locale — except SPS (format only, no convert). Numbers: AET may keep 0–12 as digits when EN does; Amazon Business mirror source. Phones: keep grouping (FinOps: `001-123-456-7890`). Times: Amazon Business localizes timezone per language table.

---

## 8. Style

Inclusive, people-first, constructive. Short titles. Clear UI boundaries. Expand obscure acronyms once. Block capitals for emphasis when source uses them. Official local names for brands/laws when they exist. Amazon brands: DNT if understood; translate if not (appendix wins).

AtoZ: remove "(opens in a new tab)". SPS Seller Central: Amazon = it/its in facts, we/our in seller mail. CTCM: `--` / `-` list markers; URL at end; passive for enforcement; apologize only when truly at fault; straight quotes for UI. Amazon Business: translate branded terms except Amazon Business itself (and listed language exceptions). Spectrum: do not expand acronyms unless TB. CS SDS: spell out acronym then use it.

Unidiomatic: prefer natural target over literal source.

---

## 9. Terminology

Stay consistent. If no TB, reuse correct TM then stick with it.

Primary TBs vary by project (Global TB usually first). Asterisks next to **TB** mark priority (`TB*` primary, `TB**` secondary) — ignore asterisks inside target terms.

Priority: Context note > Primary TB* > Style guide > Secondary TB** > TM. Global TB beats other TBs and documents SG exceptions. Acronym Central TB = English expansions only. Forbidden terms appear red/strikethrough — check definition; false positives may be ignored in QA.

---

## 10. Legal / Forbidden

"marketplace" banned for Amazon store presence unless approved TB entry — use store/website/location.

Prime Gaming / Marketing: forbidden "free" (en_GB no-cost sense), "gratis" (it_IT), "deneme" (tr_TR) in the banned sense; other senses may be allowed. See Legal Requirements appendix.

---

## 11. Annex — RME XLIFF tags

XLIFF 1.2 / 2.0 block, generic, and span tags. Rules:

1. Do not delete paired or self-contained tags.
2. Do not reorder them.
3. Do not add characters/spaces before or after them.
4. Run QA focusing Tags/Formatting and Malformed.
5. Enable Expand Tags.

Swapped or deleted tags break training-page formatting (wrong colors, raw HTML on page). That is a real scoring error (Markup tag / Malformed), not a separate "corrupted job" type.
