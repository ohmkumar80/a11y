/* Runs axe-core, IBM Equal Access and HTML_CodeSniffer on the SAME DOM in the SAME page and returns
 * raw findings with one shared element identity (xpath + css + snippet), so findings from different
 * engines can be matched exactly. Bundles are injected beforehand by the scanner (pinned, hashed).
 * Each engine runs in its own try/catch: one engine failing never loses the others' results. */
(() => {
  const MAX_HTML = 300;

  // Elements inside same-origin iframes get the iframe's path as a prefix (the same convention IBM uses:
  // parent path + "/html[1]/..."), so a frame's <html> can never collide with the page's own <html>.
  const frameOf = (el) => {
    const w = el.ownerDocument && el.ownerDocument.defaultView;
    try { return w && w.frameElement ? w.frameElement : null; } catch (_) { return null; }
  };
  const xpathOf = (el) => {
    const parts = [];
    const fe = frameOf(el);
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      let i = 1;
      for (let s = n.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === n.tagName) i++;
      parts.unshift(`${n.tagName.toLowerCase()}[${i}]`);
    }
    return (fe ? xpathOf(fe) : "") + "/" + parts.join("/");
  };
  const cssOf = (el) => {
    const parts = [];
    const fe = frameOf(el);
    for (let n = el; n && n.nodeType === 1 && n !== n.ownerDocument.documentElement; n = n.parentElement) {
      if (n.id && /^[A-Za-z][\w-]*$/.test(n.id) && n.ownerDocument.querySelectorAll(`#${n.id}`).length === 1) {
        parts.unshift(`#${n.id}`);
        return (fe ? cssOf(fe) + " >>> " : "") + parts.join(" > ");
      }
      let k = 1;
      for (let s = n.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === n.tagName) k++;
      parts.unshift(`${n.tagName.toLowerCase()}:nth-of-type(${k})`);
    }
    return (fe ? cssOf(fe) + " >>> " : "") + ["html", ...parts].join(" > ");
  };
  // What an element's text and background really look like on this page, measured once so a colour fix can be worked out later
  // without the rest of the page. Background = the first opaque background colour going up the tree (translucent layers are
  // blended). A picture or gradient on the way, or a faded ancestor, means we cannot know the real background: bg_solid=false.
  const parseRgb = (s) => {
    const m = /rgba?\(([^)]+)\)/.exec(s || "");
    if (!m) return null;
    const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
    return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
  };
  const over = (t, u) => ({ r: t.r * t.a + u.r * (1 - t.a), g: t.g * t.a + u.g * (1 - t.a), b: t.b * t.a + u.b * (1 - t.a), a: 1 });
  const hex = (c) => "#" + [c.r, c.g, c.b].map((v) => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, "0")).join("");
  const paintOf = (el) => {
    try {
      const view = el.ownerDocument.defaultView;
      const cs = view.getComputedStyle(el);
      let fg = parseRgb(cs.color);
      if (!fg) return null;
      const layers = [];
      let solid = true, opacity = 1;
      for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
        const s = view.getComputedStyle(n);
        opacity *= parseFloat(s.opacity) || 0;
        if (s.backgroundImage && s.backgroundImage !== "none") solid = false;
        const bg = parseRgb(s.backgroundColor);
        if (bg && bg.a > 0) { layers.push(bg); if (bg.a >= 1) break; }
      }
      let acc = layers.length && layers[layers.length - 1].a >= 1 ? layers.pop() : { r: 255, g: 255, b: 255, a: 1 };
      while (layers.length) acc = over(layers.pop(), acc);
      if (fg.a < 1) fg = over(fg, acc);
      if (opacity < 0.99) solid = false;
      return {
        fg: hex(fg), bg: hex(acc), bg_solid: solid, size_px: parseFloat(cs.fontSize) || 16, weight: parseInt(cs.fontWeight, 10) || 400,
        text: (el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 60),
      };
    } catch (_) { return null; }
  };
  const identity = (el) => {
    if (!el || el.nodeType !== 1) el = document.documentElement;
    const r = el.getBoundingClientRect();
    // Page coordinates. An element inside a (same-origin) iframe is measured against that frame's viewport, so add
    // each enclosing frame's own offset, then the top page's scroll.
    let ox = 0, oy = 0, win = el.ownerDocument.defaultView;
    try {
      while (win && win.frameElement) { const f = win.frameElement.getBoundingClientRect(); ox += f.x; oy += f.y; win = win.parent; }
    } catch (_) { /* cross-origin parent: keep what we have */ }
    const sx = (win || window).scrollX || 0, sy = (win || window).scrollY || 0;
    let html = "";
    try { html = el.cloneNode(false).outerHTML; } catch (_) { html = `<${el.tagName.toLowerCase()}>`; }
    return {
      xpath: xpathOf(el), css: cssOf(el), tag: el.tagName.toLowerCase(), type: (el.getAttribute && el.getAttribute("type")) || null,
      html: html.slice(0, MAX_HTML),
      rect: { x: Math.round(r.x + ox + sx), y: Math.round(r.y + oy + sy), w: Math.round(r.width), h: Math.round(r.height) },
      paint: paintOf(el),
    };
  };
  // Resolves an xpath, descending into same-origin iframes: ".../iframe[1]/html[1]/body[1]/p[1]".
  const byXpath = (xp) => {
    if (!xp) return null;
    const segs = xp.split(/(?<=\/iframe\[\d+\])(?=\/html\[1\])/);
    let doc = document;
    let node = null;
    for (let i = 0; i < segs.length; i++) {
      try { node = doc.evaluate(segs[i], doc, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue; } catch (_) { return null; }
      if (!node) return null;
      if (i < segs.length - 1) { doc = node.contentDocument; if (!doc) return null; }
    }
    return node;
  };
  const scOfAxeTags = (tags) =>
    tags.filter((t) => /^wcag\d{3,}$/.test(t)).map((t) => `${t[4]}.${t[5]}.${t.slice(6)}`);

  const runAxe = async () => {
    const r = await axe.run(document, { resultTypes: ["violations", "incomplete"], elementRef: true });
    const out = [];
    const push = (kind) => (rule) =>
      rule.nodes.forEach((n) =>
        out.push({
          engine: "axe", rule_id: rule.id, kind, impact: n.impact || rule.impact, sc: scOfAxeTags(rule.tags),
          best_practice: rule.tags.includes("best-practice"), message: (n.failureSummary || rule.help || "").slice(0, 500),
          help: rule.help, help_url: rule.helpUrl, element: identity(n.element),
        }),
      );
    r.violations.forEach(push("violation"));
    r.incomplete.forEach(push("needs_review"));
    return out;
  };

  const runIbm = async () => {
    const checker = new ace.Checker();
    const eng = checker.engine;
    const scCache = {};
    const scOf = (id) => {
      if (!(id in scCache)) {
        let nums = [];
        try {
          const rule = eng.getRule(id);
          (rule.rulesets || []).filter((s) => [].concat(s.id).includes("IBM_Accessibility")).forEach((s) => (nums = nums.concat(s.num)));
        } catch (_) { /* unknown rule */ }
        scCache[id] = [...new Set(nums.filter((n) => /^\d\.\d\.\d+$/.test(n)))];
      }
      return scCache[id];
    };
    const report = await checker.check(document, ["IBM_Accessibility"]);
    const out = [];
    for (const r of report.results) {
      const [level, outcome] = r.value;
      let kind;
      if (outcome === "FAIL") kind = level === "VIOLATION" ? "violation" : "best_practice";
      else if (outcome === "POTENTIAL" || outcome === "MANUAL") kind = "needs_review";
      else continue; // PASS and INFORMATION are not findings
      const el = byXpath(r.path && r.path.dom);
      out.push({
        engine: "ibm", rule_id: r.ruleId, kind, impact: level === "VIOLATION" ? "serious" : "minor", sc: scOf(r.ruleId),
        best_practice: kind === "best_practice", message: (r.message || "").slice(0, 500), help: r.reasonId, help_url: null,
        element: el ? identity(el) : { ...identity(document.documentElement), xpath: (r.path && r.path.dom) || "/", html: (r.snippet || "").slice(0, MAX_HTML) },
      });
    }
    return out;
  };

  const runHtmlcs = () =>
    new Promise((resolve) => {
      HTMLCS.process("WCAG2AA", document, () => {
        const out = [];
        for (const m of HTMLCS.getMessages()) {
          if (m.type === 3) continue; // NOTICE: informational
          const code = m.code.split(".");
          const num = (code[3] || "").split("_"); // e.g. 1_1_1
          const sc = num.length === 3 ? [num.join(".")] : [];
          out.push({
            engine: "htmlcs", rule_id: code.slice(4).join("."), kind: m.type === 1 ? "violation" : "needs_review",
            impact: m.type === 1 ? "serious" : "moderate", sc, best_practice: false, message: (m.msg || "").slice(0, 500),
            help: m.code, help_url: null, element: identity(m.element),
          });
        }
        resolve(out);
      });
    });

  window.__a11yIdentity = identity; // used by the benchmark harness to locate ground-truth elements

  window.__a11yScan = async (enabled) => {
    const result = { findings: [], engines: {}, title: document.title, lang: document.documentElement.lang || null };
    const engines = { axe: runAxe, ibm: runIbm, htmlcs: runHtmlcs };
    for (const [id, fn] of Object.entries(engines)) {
      if (enabled && !enabled.includes(id)) continue;
      const t0 = performance.now();
      try {
        const f = await fn();
        result.findings.push(...f);
        result.engines[id] = { ok: true, count: f.length, ms: Math.round(performance.now() - t0) };
      } catch (e) {
        result.engines[id] = { ok: false, error: String(e && e.message ? e.message : e).slice(0, 200), ms: Math.round(performance.now() - t0) };
      }
    }
    return result;
  };
})();
