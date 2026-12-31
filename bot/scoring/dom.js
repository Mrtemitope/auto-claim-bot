// Helpers evaluated inside the ATMS Web Editor.
(() => {
  const txt = (el) => (el ? el.textContent || '' : '');
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const icon = (row, sel) => {
    const img = row.querySelector(sel + ' img');
    return img ? (img.getAttribute('src') || '').split('/').pop().split('?')[0] : '';
  };
  const cellText = (cell) => {
    const box = cell && cell.querySelector('.te_text_container');
    if (!box) return '';
    let out = '';
    const walk = (n) => {
      for (const c of n.childNodes) {
        if (c.nodeType === 3) out += c.nodeValue;
        else if (c.nodeType === 1) {
          if (c.classList.contains('te_tag')) out += '{' + clean(c.textContent) + '}';
          else if (c.tagName === 'BR') out += '\n';
          else walk(c);
        }
      }
    };
    walk(box);
    return out;
  };
  const seqOf = (row) => Number(row.getAttribute('display-position') || clean(txt(row.querySelector('.twe_position'))));
  const readRow = (row) => {
    const target = row.querySelector('.twe_target');
    const rep = row.querySelector('.twe_repetition_icon');
    const repImg = rep && rep.querySelector('img');
    return {
      seq: seqOf(row),
      loaded: !row.classList.contains('twe_inactive') && !!row.querySelector('.te_txt'),
      active: row.classList.contains('twe_active'),
      locked: row.classList.contains('twe_locked') || !!row.querySelector('.lock_icon img'),
      // remove.png is the red X the editor shows on segments that carry an error.
      confirmed: /^(ok|remove)\./i.test(icon(row, '.twe_confirm_icon')),
      flagged: /^remove\./i.test(icon(row, '.twe_confirm_icon')),
      repetition: !!(rep && (repImg || rep.children.length)),
      repetition_state: rep ? [rep.className, repImg ? repImg.getAttribute('src') : '', repImg ? repImg.className : '', rep.getAttribute('title') || ''].join('|') : '',
      has_tags: !!row.querySelector('.te_tag'),
      source: cellText(row.querySelector('.twe_source')),
      current: cellText(target),
    };
  };
  const rowFor = (seq) => document.querySelector(`tr.twe_segment[display-position="${seq}"]`);
  const parse = (html) => new DOMParser().parseFromString(html || '', 'text/html').body;

  const meta = () => ({
    total: Number(clean(txt(document.querySelector('#status-bar-segments-all'))).replace(/,/g, '')) || 0,
    filename: clean(txt(document.querySelector('#status-bar-file-name'))),
    references: [...document.querySelectorAll('#reference-container td.note')].map((e) => clean(txt(e))),
    source_lang: clean(txt(document.querySelector('th.twe_table_head_source'))).replace(/^source:\s*/i, ''),
    target_lang: clean(txt(document.querySelector('th.twe_table_head_target'))).replace(/^target:\s*/i, ''),
    has_scoring: !!document.querySelector('#scoring-panel-tab, #scoring-container'),
  });
  const failure = () => {
    const alerts = [...document.querySelectorAll('#notification-center .alert-error')];
    alerts.forEach((e) => { e.style.display = 'none'; });  // keep it from covering controls
    return alerts.map((e) => clean(txt(e.querySelector('.message') || e))).join(' ');
  };

  const cat = () => [...document.querySelectorAll('#cat tr.record')].map((r) => {
    const m = parse(r.getAttribute('data-metadata'));
    const fields = {};
    for (const d of m.querySelectorAll(':scope > div')) {
      const s = clean(d.textContent); const i = s.indexOf(':');
      if (i > 0) fields[s.slice(0, i)] = s.slice(i + 1).trim();
    }
    const badge = r.querySelector('.memory-result');
    const details = [...parse(r.getAttribute('data-diff')).querySelectorAll('li')]
      .map((li) => clean(li.textContent)).filter((s) => !/^Reference:/i.test(s)).join('; ');
    return {
      type: r.getAttribute('data-type') || '',
      score: r.getAttribute('data-score') || '',
      badge: clean(txt(badge)),
      source: r.getAttribute('data-source-text') || '',
      target: r.getAttribute('data-target-text') || '',
      forbidden: /forbidden/i.test([r.className, badge ? badge.className : '', details, fields['TB Name'] || '', r.title].join(' ')),
      details, meta: fields,
    };
  });

  const context = () => [...document.querySelectorAll('#context-note-container tr')].map((r) => {
    const k = clean(txt(r.querySelector('.key'))).replace(/:$/, '');
    const v = txt(r.querySelector('.value')).trim();
    return k && v ? [k, v] : null;
  }).filter(Boolean);

  const spaced = (el) => {
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT); const parts = [];
    while (w.nextNode()) parts.push(w.currentNode.nodeValue);
    return clean(parts.join(' '));
  };
  const SEV = 'none|minor|major|critical';
  const HEAD = new RegExp(`^\\s*(\\d+)\\s*:\\s*([A-Za-z][A-Za-z /-]{1,50}?)\\s*[\\[(]?\\b(${SEV})\\b[\\])]?`, 'i');
  const panel = () => document.querySelector('#scoring-container');
  const cards = () => {
    const box = document.querySelector('#scoring-container [data-testid="issues"]');
    if (!box) return [];
    const heads = [];
    for (const el of box.querySelectorAll('*')) {
      if (!/^\s*\d/.test(el.textContent || '')) continue;
      const t = spaced(el);
      if (!HEAD.test(t)) continue;
      if ([...el.children].some((c) => HEAD.test(spaced(c)))) continue;
      heads.push(el);
    }
    return heads.map((h) => {
      let card = h;
      while (card.parentElement && card.parentElement !== box &&
             heads.filter((o) => card.parentElement.contains(o)).length === 1) card = card.parentElement;
      return { head: h, card };
    });
  };
  const deleter = (card) => {
    const all = [...card.querySelectorAll('button, [role="button"], a, i, svg, img, [class*="elete"], [class*="emove"], [class*="rash"]')];
    const label = (e) => ['title', 'aria-label', 'data-testid', 'class', 'alt', 'src', 'name'].map((a) => e.getAttribute(a) || '').join(' ') + ' ' + clean(e.textContent);
    let hit = all.find((e) => /delete|remove|trash|bin\b|discard/i.test(label(e)) && !/note|comment/i.test(label(e)));
    if (!hit) {
      // The tutorial UI shows a single unlabeled trash icon at the right of the card.
      const icons = [...card.querySelectorAll('button, [role="button"]')].filter((e) => !clean(e.textContent) && e.querySelector('svg, img, i'));
      if (icons.length === 1) hit = icons[0];
    }
    if (!hit) {
      const bare = [...card.querySelectorAll('svg, img, i')].filter((e) => !clean(e.textContent) && !e.closest('a'));
      if (bare.length === 1) hit = bare[0];
    }
    return hit ? (hit.closest('button, [role="button"], a') || hit) : null;
  };
  const scoring = () => {
    const p = panel();
    if (!p) return null;
    const prev = p.querySelector('[data-testid="previous-target-text"]');
    const cur = p.querySelector('[data-testid="current-target-text"]');
    const box = p.querySelector('[data-testid="issues"]');
    document.querySelectorAll('[data-bot-del], [data-bot-card]').forEach((e) => { e.removeAttribute('data-bot-del'); e.removeAttribute('data-bot-card'); });
    const list = cards().map(({ head, card }, i) => {
      card.setAttribute('data-bot-card', String(i));
      const m = HEAD.exec(spaced(head));
      const copy = card.cloneNode(true);
      const path = []; for (let n = head; n !== card; n = n.parentElement) path.unshift([...n.parentElement.children].indexOf(n));
      let rest = '';
      if (path.length) { let n = copy; for (const i of path) n = n.children[i]; n.remove(); rest = spaced(copy); }
      else rest = spaced(head).slice(m[0].length).trim();
      rest = rest.replace(/^add (a )?(note|comment)$/i, '').replace(/\s+(edit|edit note)$/i, '');
      const d = deleter(card);
      if (d) d.setAttribute('data-bot-del', String(i));
      return { issue_type: m[2].replace(/[\s\[(|-]+$/, ''), severity: m[3][0].toUpperCase() + m[3].slice(1).toLowerCase(), note: rest, deletable: !!d };
    });
    const boxText = clean(txt(box));
    let kept = null;
    if (cur) {
      const copy = cur.cloneNode(true);
      const live = [...cur.querySelectorAll('*')], dup = [...copy.querySelectorAll('*')];
      live.forEach((e, i) => {
        const gone = e.tagName === 'DEL' || e.tagName === 'S' || /line-through/.test(getComputedStyle(e).textDecorationLine || '') ||
          /delet|remov/i.test((e.getAttribute('class') || '') + (e.getAttribute('data-testid') || ''));
        if (gone) dup[i].remove();
      });
      kept = copy.textContent;
    }
    return {
      previous: prev ? prev.textContent : null,
      current: kept,
      raw_current: cur ? cur.textContent : null,
      ready: !!box,
      errors: list,
      unparsed: !!box && ((!list.length && !/no errors/i.test(boxText) && clean(boxText.replace(/add error/i, '')) !== '')),
    };
  };

  const jobView = () => {
    const p = panel();
    if (!p) return null;
    const text = p.innerText || p.textContent || '';
    let total = null;
    for (const tr of p.querySelectorAll('tr')) {
      const cells = [...tr.children].map((c) => clean(c.textContent));
      if (/^totals?$/i.test(cells[0] || '')) {
        total = cells.slice(1).reduce((a, c) => a + (/^\d+$/.test(c) ? Number(c) : 0), 0);
      }
    }
    if (total === null) {
      const m = /Totals?\s+((?:\d+\s*){1,4})/i.exec(text);
      if (m) total = m[1].trim().split(/\s+/).reduce((a, c) => a + Number(c), 0);
    }
    const seqs = [...new Set([...text.matchAll(/Segment\s*#?\s*(\d+)/gi)].map((m) => Number(m[1])))];
    return { total, seqs, empty: /scorecard is empty|no errors/i.test(text) };
  };
  const scrollLog = () => {
    let moved = false;
    for (const e of document.querySelectorAll('#scoring-container-tab, #scoring-container, #scoring-container *')) {
      if (e.scrollHeight > e.clientHeight + 20 && e.clientHeight > 0) {
        const b = e.scrollTop; e.scrollTop = b + e.clientHeight * 0.8; if (e.scrollTop > b) moved = true;
      }
    }
    return moved;
  };

  // Find a menu entry for a label, preferring one outside the grid and existing cards.
  const markChoice = (label) => {
    document.querySelectorAll('[data-bot-choice]').forEach((e) => e.removeAttribute('data-bot-choice'));
    const key = (s) => (s || '').toLowerCase().replace(/[^a-z]/g, '');
    const want = key(label);
    const hits = [...document.querySelectorAll('body *')].filter((e) => {
      if ((e.textContent || '').length > 80 || key(e.textContent) !== want) return false;
      if ([...e.children].some((c) => key(c.textContent) === want)) return false;
      if (e.closest('#left-panel, #mainMenuContainer, #cat-panel, #qa, #search, .modal.hide, .modal.fade:not(.in)')) return false;
      // A menu may render inside the issues box, but never pick from an existing card.
      if (e.closest('[data-bot-card]')) return false;
      const r = e.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden';
    });
    const role = hits.filter((e) => e.closest('[role="menuitem"], [role="option"], [role="menu"], [role="listbox"]'));
    if (role.length) { role[role.length - 1].setAttribute('data-bot-choice', '1'); return true; }
    if (!hits.length) return false;
    hits[hits.length - 1].setAttribute('data-bot-choice', '1');
    return true;
  };

  return {
    meta, failure, cat, context, scoring, jobView, scrollLog, markChoice,
    rows: () => [...document.querySelectorAll('tr.twe_segment')].map(readRow),
    row: (seq) => { const r = rowFor(seq); return r ? readRow(r) : null; },
    html: (sel) => { const e = document.querySelector(sel); return e ? e.outerHTML : ''; },
    // Report the rows on screen; with `move`, first scroll the grid one step toward `seq`.
    scroll: ({ seq, move }) => {
      const rows = () => [...document.querySelectorAll('tr.twe_segment')];
      // Walk up from a target cell, the same scroller the older editor code used.
      const anchor = document.querySelector('.twe_target') || rows()[0];
      let c = anchor && anchor.parentElement;
      while (c && c !== document.body) {
        const o = getComputedStyle(c).overflowY;
        if ((o === 'auto' || o === 'scroll') && c.scrollHeight > c.clientHeight + 4) break;
        c = c.parentElement;
      }
      if (!c || c === document.body) return null;
      const box = c.getBoundingClientRect();
      const view = () => {
        const all = rows();
        if (!all.length) return [];
        let lo = 0, hi = all.length - 1;
        while (lo < hi) {
          const mid = (lo + hi) >> 1;
          if (all[mid].getBoundingClientRect().bottom <= box.top) lo = mid + 1; else hi = mid;
        }
        const seen = [];
        for (let i = lo; i < all.length && all[i].getBoundingClientRect().top < box.bottom; i++) seen.push(all[i]);
        return seen;
      };
      const mounted = (r) => !r.classList.contains('twe_inactive') && !!r.querySelector('.te_txt');
      let seen = view();
      if (!seen.length) return null;
      const before = c.scrollTop;
      if (move) {
        const first = seqOf(seen[0]), last = seqOf(seen[seen.length - 1]);
        // A short step keeps the next rows inside the window the editor is already fetching.
        const step = Math.max(80, c.clientHeight * 0.35);
        const target = rowFor(seq);
        let delta = seq > last ? step : seq < first ? -step : 0;
        if (delta && target) {
          const want = target.getBoundingClientRect().top - box.top - box.height / 3;
          if (Math.abs(want) < step * 1.5) delta = want;
        }
        c.scrollTop = before + delta;
        seen = view();
      }
      if (!seen.length) return null;
      const target = seq ? rowFor(seq) : null;
      const targetVisible = !!(target && seen.includes(target));
      // The editor keeps empty placeholder rows at the edge of the window. Those
      // must not count as "this screen has not loaded", or scrolling never advances.
      const inner = seen.length > 2 ? seen.slice(1, -1) : seen;
      return {
        moved: Math.abs(c.scrollTop - before) > 1,
        first: seqOf(seen[0]), last: seqOf(seen[seen.length - 1]),
        target_visible: targetVisible,
        target_loaded: !!(target && mounted(target)),
        pending: targetVisible ? !mounted(target) : inner.some((r) => !mounted(r)),
      };
    },
    ready: () => !!document.querySelector('tr.twe_segment:not(.twe_inactive) .te_txt'),
    command: (sel) => { const e = document.querySelector(sel); if (!e) return false; e.click(); return true; },
  };
})()
