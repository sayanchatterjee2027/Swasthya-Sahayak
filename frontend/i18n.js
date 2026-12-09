/* Swasthya Sahayak: translate interface labels without altering patient-entered or medical-record content. */
(() => {
  const cacheKey = 'ss-ui-translations-v1';
  let cache = {};
  try { cache = JSON.parse(localStorage.getItem(cacheKey) || '{}'); } catch (_) {}
  const nodeState = new WeakMap();
  const attrState = new WeakMap();
  let scheduled = false;
  let activeLanguage = 'en';

  const token = () => { try { return sessionStorage.getItem('t'); } catch (_) { return null; } };
  const language = () => document.getElementById('lang')?.value || 'en';
  const excluded = node => !!node.parentElement?.closest(
    'script,style,textarea,code,pre,article,.tile,.tl,.pi,.stats,table,#who,[data-no-i18n]'
  );

  async function translateBatch(items, lang) {
    const missing = [...new Set(items.filter(x => x && !cache[lang + '|' + x]))];
    if (!missing.length) return;
    const auth = token();
    if (!auth) return;
    // Translate independent batches concurrently, then let applyTranslations update
    // the DOM once all batches are ready. This avoids the old serial wait per batch.
    const batches = [];
    for (let i = 0; i < missing.length; i += 80) batches.push(missing.slice(i, i + 80));
    const results = await Promise.allSettled(batches.map(async batch => {
      const response = await fetch('/api/v1/ai/translate-ui', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + auth },
        body: JSON.stringify({ target_language: lang, strings: batch })
      });
      if (!response.ok) throw new Error('Translation unavailable (' + response.status + ')');
      const data = await response.json();
      if (!Array.isArray(data.translations) || data.translations.length !== batch.length) {
        throw new Error('Invalid translation response');
      }
      return { batch, translations: data.translations };
    }));
    let succeeded = 0;
    results.forEach(result => {
      if (result.status !== 'fulfilled') {
        console.warn('One interface translation batch failed:', result.reason?.message || 'Unknown error');
        return;
      }
      succeeded++;
      const { batch, translations } = result.value;
      batch.forEach((source, index) => {
        const translated = translations[index];
        if (typeof translated === 'string' && translated.trim()) cache[lang + '|' + source] = translated;
      });
    });
    if (succeeded) {
      try { localStorage.setItem(cacheKey, JSON.stringify(cache)); } catch (_) {}
    }
  }

  async function applyTranslations() {
    scheduled = false;
    const lang = language();
    document.documentElement.lang = lang;
    if (!lang || lang === 'en') {
      const restoreWalker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      while (restoreWalker.nextNode()) {
        const node = restoreWalker.currentNode, state = nodeState.get(node);
        if (state && node.nodeValue.trim() !== state.original) node.nodeValue = node.nodeValue.replace(node.nodeValue.trim(), state.original);
      }
      document.querySelectorAll('body *').forEach(el => {
        const state = attrState.get(el);
        if (state) Object.entries(state).forEach(([key, value]) => { if (el.getAttribute(key) !== value.original) el.setAttribute(key, value.original); });
      });
      return;
    }
    activeLanguage = lang;
    const textNodes = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (excluded(node)) continue;
      const original = nodeState.get(node)?.original ?? node.nodeValue;
      if (!original.trim() || !/[A-Za-z]/.test(original) || original.trim().length > 180) continue;
      textNodes.push({ node, original: original.trim() });
    }

    const attributes = [];
    document.querySelectorAll('input[placeholder],button[title],button[aria-label],select[aria-label]').forEach(el => {
      if (el.matches('input[type="password"],input[type="file"]')) return;
      const state = attrState.get(el) || {};
      ['placeholder', 'title', 'aria-label'].forEach(key => {
        if (!el.hasAttribute(key)) return;
        const original = state[key]?.original ?? el.getAttribute(key);
        if (original && /[A-Za-z]/.test(original)) attributes.push({ el, key, original });
      });
    });

    const options = [...document.querySelectorAll('option')].map(el => {
      const original = nodeState.get(el.firstChild)?.original ?? el.textContent;
      return { el, original: original.trim() };
    }).filter(x => x.original && /[A-Za-z]/.test(x.original));

    const sources = [...textNodes.map(x => x.original), ...attributes.map(x => x.original), ...options.map(x => x.original)];
    const applyCached = () => {
      // Paint translations already stored on this device immediately, without
      // waiting for the network request for first-time/missing phrases.
      textNodes.forEach(({ node, original }) => {
        const translated = cache[lang + '|' + original];
        if (!translated) return;
        nodeState.set(node, { original, language: lang });
        if (node.nodeValue.trim() !== translated) node.nodeValue = node.nodeValue.replace(node.nodeValue.trim(), translated);
      });
      attributes.forEach(({ el, key, original }) => {
        const translated = cache[lang + '|' + original];
        if (!translated) return;
        const state = attrState.get(el) || {};
        state[key] = { original, language: lang };
        attrState.set(el, state);
        if (el.getAttribute(key) !== translated) el.setAttribute(key, translated);
      });
      options.forEach(({ el, original }) => {
        const translated = cache[lang + '|' + original];
        if (!translated || !el.firstChild) return;
        nodeState.set(el.firstChild, { original, language: lang });
        if (el.firstChild.nodeValue.trim() !== translated) el.firstChild.nodeValue = el.firstChild.nodeValue.replace(el.firstChild.nodeValue.trim(), translated);
      });
    };

    // Existing translations appear immediately. Missing phrases are translated
    // in the background and applied together when the requests complete.
    applyCached();
    await translateBatch(sources, lang);
    if (language() === lang) applyCached();
  }

  function schedule() {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(applyTranslations);
  }

  document.addEventListener('change', event => {
    if (event.target?.id === 'lang') {
      activeLanguage = event.target.value;
      schedule();
    }
  });
  const observer = new MutationObserver(records => {
    if (records.some(record => record.type === 'childList' || record.type === 'characterData')) schedule();
  });
  observer.observe(document.body, { childList: true, subtree: true, characterData: true });
  window.addEventListener('load', schedule);
  schedule();
})();
