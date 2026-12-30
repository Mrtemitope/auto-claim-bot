# zh-CN Appendix (general rules)
Project-specific exceptions (CAPE, SPS, ASIN Loc, XBIT, etc.) are omitted because they do not apply to general Strings work.

## 4.1 Character Encoding
Chinese has one plural form, so "one" and "other" read the same. Message Format constructs stay in place; placeholders move for grammar.

## 4.2 Grammar
- Keep acronyms as in the source when not in TB/TM.
- Copy hyperlinks unchanged and place them per Chinese grammar.
- Drop the English plural "s" on untranslated English terms (SKU, not SKUs).
- Avoid double negatives.

## 4.3 Punctuation
- Full-width punctuation in Chinese text: ，。？！：
- Use 、 for enumerations.
- Half-width "." for English abbreviations, product/company names, decimals and file names.
- Explanatory dashes take spaces around them; hyphens for sequences and compounds. Prefer parentheses over dashes.
- No space after ？ or ：.
- Single-byte square brackets [ ].
- Full-width parentheses （）. Use half-width ( ) with a space outside when the content is only Latin letters, digits or symbols.
- “” around content with double-byte characters or tags; straight quotes with outside spacing for purely single-byte content.
- 《》 for books, papers, magazines, songs or films that have a Chinese title.
- Ellipsis …… in Chinese.

## 4.4 Spelling
Follow Simplified Chinese capitalization rules.

## 4.5 Whitespace
- Space between Latin letters and Chinese characters (AAA 电池).
- Space between digits and Chinese characters (买 5 件), also for numeric placeholders.
- Space between a number and a Latin unit (24 cm).
- No space before % or ° (10%, 180°). Temperatures: 26 °C.

## 5.1 Address Format
Japanese place names: keep administrative 市 and 町 (川北町); convert kanji to Simplified (鶴見緑地 -> 鹤见绿地); translate Japan-made kanji generics (小豆峠 -> 小豆岭); translate obscure generics (八郎潟調整池 -> 八郎潟调节池); add a generic for bare natural features (牛首 -> 牛首山); translate generics containing kana (三条通り -> 三条大街, 深田ため池 -> 深田蓄水池).

## 5.2 Currency Format
Do not convert amounts. Symbol left of the amount with no space: ¥1,234.56.

## 5.3 Date Format
Year/month/day order. Both 2013/7/14 and 2013 年 7 月 13 日 are shown as correct.

## 5.4 Measurement Format
- Chinese unit words: 厘米, 百分比, 摄氏度, 千字节, 兆字节, 千兆字节, 千米, 米, 毫米, 小时, 分钟, 秒, 克, 千克.
- Imperial units: keep and translate the original, then add the conversion in brackets with 约, one decimal.
- Do not convert screens, laptops, monitors and other products normally sized in non-metric units.
- Keep shoe and clothing sizes. Convert ring sizes only when the source system is certain.
- Small/Medium/Large -> S/M/L. Bedding: 单人床 (Single), 双人床 (Double/Queen/King).
- Keep common electronics units (W, V, Gbps, Mbps, Hz, A).

## 5.5 National Language Standard
Standard Simplified Chinese understood across mainland China. No dialect, no Traditional characters, no Japanese kanji forms.

## 5.6 Number Format
- Follow the source: digits stay digits, spelled-out numbers stay spelled out.
- Comma thousands separator; omitting it is also acceptable. Period for decimals.
- Decades in characters (八十年代).
- Ranges use half-width ~; give a shared unit once after the second number.

## 5.8 Time Format
上午 8:30, 下午 4:30, 晚上 8:30 (晚上 after 18:00).

## 6.1 Organization Style
- Formal 您; simple, clear, friendly, professional.
- Gender-neutral; avoid 他/她 slash forms.
- Instruction lists use bare verbs without 请.
- Prefer active over passive voice.
- No full stop after titles and headings.
- Keep source capitalization for foreign words. Do not translate placeholders.
- Replace & with a word for "and", except in brand names.
- Avoid obscure abbreviations. Weekdays: 周一, 周二, 周三.
- UI labels: "Your X" -> 我的 X (我的账户, 我的订单, 我的 Prime 会员).
- Names: keep Latin-script names except widely known people. Convert Japanese kanji names to Simplified characters; render kana in names with Chinese characters matching the sound.
- Titles: use the established Chinese title of books, magazines, songs and films.
- Job titles: follow TB or TM and stay consistent.
- Brands, series, models: translate only with an official mainland China name or a TB entry; otherwise keep the Latin-script form.

## 6.2 Unidiomatic Style
Avoid word-for-word source syntax, excessive attributives and overlong sentences.

## 7.1 Legal Requirements
- "Country" -> 国家/地区.
- Taiwan -> 台湾. Never ROC, 民国, 中华民国, 中国台湾, 中国台北, 中华台湾, 中华台北.
- Hong Kong / Macau -> 香港特别行政区 / 澳门特别行政区. Never 中国香港 or 中国澳门.
- Chinese advertising law: avoid superlatives in advertising such as 最佳, 最先进, 最高级, 最强劲 (use 较佳, 较为实惠).

## 9 Inclusiveness
Avoid gender stereotypes and gendered pronouns where gender is irrelevant.

## 10 JP-CN examples (illustrative only; ASIN-only removals of prices, warranties and delivery info do NOT apply)
- 掃除機 -> 扫除机 is wrong; 吸尘器.
- グレープフルーツ的香味 -> 葡萄柚的香味.
- 極度乾燥（しなさい） is the brand Superdry 极度干燥.
- iPhone 6/ 6S用ケース -> iPhone 6 用手机壳 omits information.
- ペリカン 万年筆 黒 -> Pelikan 百利金 黑色 omits the product type.
- 4G -> 4g is a capitalization error.
- 实际的电池的性能 -> 电池的实际性能.
- 12cm -> 12 drops the unit.
