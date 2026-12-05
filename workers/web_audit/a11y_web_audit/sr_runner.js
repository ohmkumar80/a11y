/* Runs the virtual screen reader over the page that is already open, from the top to the end, and returns what it would say, step by
 * step, together with the visible text of the page (for the checks that compare the two). The virtual screen reader bundle
 * (window.__a11yVirtual, window.__a11yName) is injected beforehand by the scanner (pinned, hashed).
 *
 * It only moves a reading cursor: it never clicks, types or submits. Bounded by steps and time; reaching a bound is reported
 * (truncated), never an error. Positions are page coordinates, the same as the findings' rects. */
(() => {
  const SKIP_TEXT_IN = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "TEXTAREA", "OPTION", "OPTGROUP", "TITLE", "HEAD"]);
  const CONTROL_ROLES = new Set([
    "button", "link", "textbox", "searchbox", "checkbox", "radio", "combobox", "listbox", "menuitem", "menuitemcheckbox",
    "menuitemradio", "option", "slider", "spinbutton", "switch", "tab", "treeitem", "image",
  ]);

  const xpathOf = (el) => {
    const parts = [];
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      let i = 1;
      for (let s = n.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === n.tagName) i++;
      parts.unshift(`${n.tagName.toLowerCase()}[${i}]`);
    }
    return "/" + parts.join("/");
  };
  const elementOf = (n) => (n && n.nodeType === 1 ? n : n && n.parentElement);
  const pageRect = (r) => ({ x: Math.round(r.x + window.scrollX), y: Math.round(r.y + window.scrollY), w: Math.round(r.width), h: Math.round(r.height) });
  // Shown = a person looking at the page could see it: not display:none or visibility:hidden, not transparent, not squeezed to
  // a dot (the usual "visually hidden" style) and not parked far off the page.
  const shownRect = (el) => {
    try {
      if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return null;
      const r = el.getBoundingClientRect();
      if (r.width <= 1 || r.height <= 1) return null;
      if (r.right + window.scrollX <= 0 || r.bottom + window.scrollY <= 0) return null;
      return r;
    } catch (_) { return null; }
  };
  const squash = (s) => (s || "").replace(/\s+/g, " ").trim();
  // An element that is, or sits inside, a position:fixed box (a chat launcher, a cookie bar, a back-to-top button) stays where it is
  // when the page scrolls, so where it is drawn says nothing about its place in the reading order. The order check leaves it out.
  const fixedCache = new Map();
  const isFixed = (el) => {
    if (!el) return false;
    const hit = fixedCache.get(el);
    if (hit !== undefined) return hit;
    let fixed = false;
    try { fixed = getComputedStyle(el).position === "fixed" || isFixed(el.parentElement); } catch (_) { /* cannot be measured: treated as in the flow */ }
    fixedCache.set(el, fixed);
    return fixed;
  };

  const collectVisibleText = (cap) => {
    const out = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n && out.length < cap; n = walker.nextNode()) {
      const text = squash(n.nodeValue);
      if (!text || !/[\p{L}\p{N}]/u.test(text)) continue;
      const el = n.parentElement;
      if (!el || SKIP_TEXT_IN.has(el.tagName)) continue;
      if (!shownRect(el)) continue;
      let rect = null;
      try {
        const rg = document.createRange();
        rg.selectNodeContents(n);
        const rr = rg.getBoundingClientRect();
        if (rr.width > 0 && rr.height > 0) rect = pageRect(rr);
      } catch (_) { /* a node that cannot be measured is still text on the page */ }
      out.push({
        text: text.slice(0, 200), xpath: xpathOf(el), tag: el.tagName.toLowerCase(), rect,
        aria_hidden: !!el.closest('[aria-hidden="true"]'), inert: !!el.closest("[inert]"),
      });
    }
    return out;
  };

  window.__a11yReadScreen = async ({ maxSteps = 2500, maxMs = 20000, maxText = 4000 } = {}) => {
    const t0 = performance.now();
    const v = window.__a11yVirtual;
    const nameOf = window.__a11yName;
    const result = { steps: [], visible: [], truncated: false, reason: null, ms: 0, rtl: false };
    if (!v) throw new Error("the virtual screen reader is not loaded");
    result.rtl = getComputedStyle(document.documentElement).direction === "rtl";
    result.visible = collectVisibleText(maxText);
    await v.start({ container: document.body });
    try {
      let last = null;
      for (let i = 0; ; i++) {
        if (i >= maxSteps) { result.truncated = true; result.reason = "max_steps"; break; }
        if (performance.now() - t0 > maxMs) { result.truncated = true; result.reason = "max_time"; break; }
        await v.next();
        const phrase = squash(await v.lastSpokenPhrase()).slice(0, 300);
        if (!phrase) { if (last === "") break; last = ""; continue; }
        const node = v.activeNode;
        const step = { i, phrase };
        // "end of list", "end of document": the reader leaving a container. Text on the page can start with the same words
        // ("End of season sale"), but that is a text node, and a container is never one.
        if (phrase.startsWith("end of ") && !(node && node.nodeType === 3)) {
          step.kind = "end";
        } else {
          const el = elementOf(node);
          const isText = !!node && node.nodeType === 3;
          step.kind = isText ? "text" : "start";
          if (el) {
            step.tag = el.tagName.toLowerCase();
            step.xpath = xpathOf(el);
            const r = shownRect(el);
            step.shown = !!r;
            if (r) step.rect = pageRect(r);
            if (isFixed(el)) step.floating = true;
            if (!isText) {
              step.role = phrase.split(", ")[0];
              if (CONTROL_ROLES.has(step.role) || step.role === "heading") {
                try { step.name = squash(nameOf(el)).slice(0, 200); } catch (_) { step.name = ""; }
                if (["button", "link", "tab", "menuitem", "option"].includes(step.role)) step.label_text = squash(el.innerText).slice(0, 120);
              }
            }
          }
        }
        result.steps.push(step);
        if (step.kind === "end" && phrase === "end of document") break;
        last = phrase;
      }
    } finally {
      try { await v.stop(); } catch (_) { /* nothing to undo */ }
    }
    result.ms = Math.round(performance.now() - t0);
    return result;
  };
})();
