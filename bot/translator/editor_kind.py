"""Detect MTPE vs scoring from the loaded Web Editor UI."""

from __future__ import annotations

from playwright.async_api import Page

_DETECT_JS = """
() => {
    const norm = (value) => (value || '').replace(/\\s+/g, ' ').trim();
    const visible = (el) => {
        if (!el) return false;
        const style = window.getComputedStyle(el);
        if (style.visibility === 'hidden' || style.display === 'none') return false;
        const rect = el.getBoundingClientRect();
        return rect.width > 4 && rect.height > 4;
    };

    let runQa = false;
    let addError = false;
    let scoringTab = false;
    let scoringHeading = false;

    for (const el of document.querySelectorAll(
        'button, a, [role="button"], [role="tab"], h1, h2, h3, h4, h5, label, span, div'
    )) {
        if (!visible(el)) continue;
        const text = norm(el.innerText);
        if (!text || text.length > 40) continue;
        if (/^run\\s*qa$/i.test(text)) runQa = true;
        if (/^add\\s*error$/i.test(text)) addError = true;
        if (/^scoring$/i.test(text)) {
            if (el.getAttribute('role') === 'tab') scoringTab = true;
            if (el.tagName === 'H1' || el.tagName === 'H2' || el.tagName === 'H3') scoringHeading = true;
        }
    }

    if (addError && (scoringTab || scoringHeading || !runQa)) return 'scoring';
    if (runQa) return 'mtpe';
    return 'unknown';
}
"""


async def detect_editor_kind(page: Page) -> str:
    """Return ``scoring``, ``mtpe``, or ``unknown`` from the open editor."""
    try:
        kind = await page.evaluate(_DETECT_JS)
    except Exception:
        return "unknown"
    if kind in ("scoring", "mtpe"):
        return kind
    return "unknown"