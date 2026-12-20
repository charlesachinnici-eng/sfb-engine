/* ==========================================================================
   SFB Engine · Theme Runtime  (web/theme.js)
   --------------------------------------------------------------------------
   Loaded synchronously in <head> on every page, right after theme.css.

   * Applies the active species skin + the player's personal color overrides
     before first paint (skins are cached in localStorage).
   * Wires up the shared top navigation.
   * Makes every [data-panel] inside a [data-zone] collapsible, hideable and
     drag-and-drop movable, persisting the layout per page.
   * Injects the "Interface" customizer drawer (Skins / Colors / Layout / Share).
   * Exposes window.SFBTheme for app.js and the Skin Designer.
   ========================================================================== */
(() => {
  if (window.SFBTheme) return;

  // ------------------------------------------------------------------------
  // Token catalogue - the single source of truth for every themable color.
  // ------------------------------------------------------------------------
  const TOKENS = [
    { key: "bg", group: "Surfaces", label: "App background", def: "#0b1120" },
    { key: "bg-deep", group: "Surfaces", label: "Deep space (map / SSD)", def: "#060a14" },
    { key: "panel", group: "Surfaces", label: "Side panel", def: "#111827" },
    { key: "card", group: "Surfaces", label: "Card", def: "#0f172a" },
    { key: "card-alt", group: "Surfaces", label: "Sub-card", def: "#111827" },
    { key: "control", group: "Surfaces", label: "Inputs & buttons", def: "#1e293b" },
    { key: "border", group: "Surfaces", label: "Border", def: "#1e293b" },
    { key: "border-strong", group: "Surfaces", label: "Strong border", def: "#334155" },

    { key: "text", group: "Text", label: "Body text", def: "#e2e8f0" },
    { key: "text-strong", group: "Text", label: "Bright text", def: "#f8fafc" },
    { key: "muted", group: "Text", label: "Muted text", def: "#94a3b8" },
    { key: "dim", group: "Text", label: "Dim text", def: "#64748b" },

    { key: "accent", group: "Accents", label: "Primary accent", def: "#38bdf8" },
    { key: "ok", group: "Accents", label: "Success / go", def: "#34d399" },
    { key: "warn", group: "Accents", label: "Warning / sub-headings", def: "#fbbf24" },
    { key: "danger", group: "Accents", label: "Danger / damage", def: "#f87171" },
    { key: "purple", group: "Accents", label: "Special / cloak", def: "#c084fc" },

    { key: "hex-fill", group: "Tactical Map", label: "Hex fill", def: "#0f172a" },
    { key: "hex-stroke", group: "Tactical Map", label: "Hex outline", def: "#1e293b" },
    { key: "hex-label", group: "Tactical Map", label: "Hex numbers", def: "#475569" },
    { key: "highlight", group: "Tactical Map", label: "Selection & line of fire", def: "#facc15" },
    { key: "planet", group: "Tactical Map", label: "Planet", def: "#1d4ed8" },
    { key: "planet-edge", group: "Tactical Map", label: "Planet edge", def: "#93c5fd" },
    { key: "asteroid", group: "Tactical Map", label: "Asteroid", def: "#78716c" },
    { key: "asteroid-edge", group: "Tactical Map", label: "Asteroid edge", def: "#d6d3d1" },
    { key: "plasma", group: "Tactical Map", label: "Plasma torpedo", def: "#f97316" },
  ];
  const TOKEN_KEYS = TOKENS.map((t) => t.key);
  const DEFAULT_COLORS = Object.fromEntries(TOKENS.map((t) => [t.key, t.def]));

  const FONTS = {
    mono: { label: "Monospace (terminal)", stack: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" },
    sans: { label: "Sans-serif (clean)", stack: "\"Segoe UI\", system-ui, -apple-system, Roboto, Helvetica, Arial, sans-serif" },
    condensed: { label: "Condensed (technical)", stack: "Bahnschrift, \"Arial Narrow\", \"Roboto Condensed\", \"Segoe UI\", sans-serif" },
    serif: { label: "Serif (classical)", stack: "\"Palatino Linotype\", Palatino, \"Book Antiqua\", Georgia, serif" },
    display: { label: "Display (angular)", stack: "\"Copperplate Gothic Bold\", Copperplate, \"Trebuchet MS\", \"Segoe UI\", sans-serif" },
  };
  const HEADER_STYLES = { plain: "Plain", underline: "Underline", bar: "Side bar", filled: "Filled banner" };
  const PATTERNS = { none: "None", grid: "Grid", hex: "Hex lattice", scanlines: "Scanlines", dots: "Star dots" };

  const DEFAULT_SKIN = {
    skin_id: "default",
    name: "Star Fleet Standard",
    species: "Generic",
    description: "The stock SFB Engine console.",
    empires: [],
    colors: { ...DEFAULT_COLORS },
    font: "mono",
    radius: 6,
    border_width: 1,
    glow: 0,
    header_style: "plain",
    header_case: "upper",
    pattern: "none",
  };

  // Card-header looks, expressed as inheritable custom properties.
  const HEADER_VARS_BASE = {
    "--h-bg": "transparent",
    "--h-color": "var(--accent)",
    "--h-border-bottom": "0 solid transparent",
    "--h-border-left": "0 solid transparent",
    "--h-pad": "0",
    "--h-margin": "0 0 calc(8px * var(--space)) 0",
    "--h-radius": "0",
    "--h-collapse-mb": "0",
  };
  const HEADER_VARS = {
    plain: {},
    underline: {
      "--h-border-bottom": "var(--border-w) solid color-mix(in srgb, var(--accent) 45%, transparent)",
      "--h-pad": "0 0 5px 0",
    },
    bar: { "--h-border-left": "3px solid var(--accent)", "--h-pad": "0 0 0 8px" },
    filled: {
      "--h-bg": "var(--accent-fill)",
      "--h-color": "var(--accent-ink)",
      "--h-pad": "6px calc(12px * var(--space))",
      "--h-margin": "calc(-10px * var(--space)) calc(-12px * var(--space)) calc(8px * var(--space))",
      "--h-radius": "calc(var(--radius) - var(--border-w)) calc(var(--radius) - var(--border-w)) 0 0",
      "--h-collapse-mb": "calc(-10px * var(--space))",
    },
  };

  // Background textures. Every layer gets its own size so the map's radial
  // gradient (appended after the pattern) is never tiled.
  const tint = (pct) => `color-mix(in srgb, var(--accent) ${pct}%, transparent)`;
  const PATTERN_VARS = {
    none: { image: "none", size: "auto" },
    grid: {
      image: `linear-gradient(${tint(6)} 1px, transparent 1px), linear-gradient(90deg, ${tint(6)} 1px, transparent 1px)`,
      size: "28px 28px, 28px 28px",
    },
    dots: { image: `radial-gradient(${tint(14)} 1px, transparent 1.6px)`, size: "16px 16px" },
    scanlines: { image: `repeating-linear-gradient(0deg, ${tint(5)} 0 1px, transparent 1px 4px)`, size: "auto" },
    hex: {
      image:
        `radial-gradient(circle at 0 0, transparent 9px, ${tint(8)} 10px, transparent 11px), ` +
        `radial-gradient(circle at 100% 100%, transparent 9px, ${tint(8)} 10px, transparent 11px)`,
      size: "22px 22px, 22px 22px",
    },
  };

  const PAGE_DEFAULT_SIDE_W = { tactical: 430, shipbuilder: 420, scenariobuilder: 440, skinbuilder: 460 };

  const LS_PREFS = "sfb_ui_prefs_v1";
  const LS_SKINS = "sfb_ui_skins_v1";
  const LS_DRAFT = "sfb_skin_draft_v1";

  const root = document.documentElement;
  const path = window.location.pathname.replace(/\/+$/, "") || "/";
  const PAGE =
    path === "/" || path.endsWith("/index.html") ? "tactical"
    : path.includes("shipbuilder") ? "shipbuilder"
    : path.includes("scenariobuilder") ? "scenariobuilder"
    : path.includes("skinbuilder") ? "skinbuilder"
    : "other";
  const urlParams = new URLSearchParams(window.location.search);
  const PREVIEW_MODE = urlParams.get("skin_preview") === "1";

  // ------------------------------------------------------------------------
  // Storage helpers
  // ------------------------------------------------------------------------
  function readJson(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (_) {
      return fallback;
    }
  }
  function writeJson(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) {}
  }

  const HEX_RE = /^#[0-9a-fA-F]{6}$/;

  function normalizeSkin(raw) {
    const s = { ...DEFAULT_SKIN, ...(raw || {}) };
    const colors = {};
    Object.entries((raw && raw.colors) || {}).forEach(([k, v]) => {
      if (TOKEN_KEYS.includes(k) && HEX_RE.test(String(v))) colors[k] = String(v).toLowerCase();
    });
    s.colors = { ...DEFAULT_COLORS, ...colors };
    if (!FONTS[s.font]) s.font = "mono";
    if (!HEADER_STYLES[s.header_style]) s.header_style = "plain";
    if (!PATTERNS[s.pattern]) s.pattern = "none";
    s.header_case = s.header_case === "normal" ? "normal" : "upper";
    s.radius = clampNum(s.radius, 0, 20, 6);
    s.border_width = clampNum(s.border_width, 1, 3, 1);
    s.glow = clampNum(s.glow, 0, 24, 0);
    s.empires = Array.isArray(s.empires) ? s.empires.map(String) : [];
    return s;
  }

  function clampNum(v, lo, hi, def) {
    const n = Number(v);
    if (!Number.isFinite(n)) return def;
    return Math.min(hi, Math.max(lo, n));
  }

  const DEFAULT_PREFS = {
    skin: "default",
    autoFaction: false,
    overrides: {},
    font: "",
    scale: 1,
    density: 1,
    layout: {},
  };

  let prefs = { ...DEFAULT_PREFS, ...readJson(LS_PREFS, {}) };
  if (!prefs.overrides || typeof prefs.overrides !== "object") prefs.overrides = {};
  if (!prefs.layout || typeof prefs.layout !== "object") prefs.layout = {};

  let skins = {};
  Object.values(readJson(LS_SKINS, {}) || {}).forEach((s) => {
    if (s && s.skin_id) skins[s.skin_id] = normalizeSkin(s);
  });
  if (!skins.default) skins.default = normalizeSkin(DEFAULT_SKIN);

  let factionRole = null;
  let draftSkin = PREVIEW_MODE ? readJson(LS_DRAFT, null) : null;

  function savePrefs() { writeJson(LS_PREFS, prefs); }

  function pageLayout() {
    if (!prefs.layout[PAGE]) prefs.layout[PAGE] = {};
    return prefs.layout[PAGE];
  }

  // ------------------------------------------------------------------------
  // Skin resolution & application
  // ------------------------------------------------------------------------
  function findFactionSkin(role) {
    if (!role) return null;
    const r = String(role).toUpperCase();
    return Object.values(skins).find((s) => (s.empires || []).some((e) => String(e).toUpperCase() === r)) || null;
  }

  function resolveSkin() {
    if (draftSkin) return normalizeSkin(draftSkin);
    if (prefs.autoFaction && PAGE === "tactical") {
      const fs = findFactionSkin(factionRole);
      if (fs) return fs;
    }
    return skins[prefs.skin] || skins.default || normalizeSkin(DEFAULT_SKIN);
  }

  function hexToRgb(hex) {
    const h = String(hex || "").replace("#", "");
    if (h.length !== 6) return { r: 0, g: 0, b: 0 };
    return { r: parseInt(h.slice(0, 2), 16), g: parseInt(h.slice(2, 4), 16), b: parseInt(h.slice(4, 6), 16) };
  }
  function luminance(hex) {
    const { r, g, b } = hexToRgb(hex);
    const lin = (c) => {
      const v = c / 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  }
  function contrastRatio(a, b) {
    const la = luminance(a);
    const lb = luminance(b);
    return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
  }

  /** Convert a skin (+ optional personal overrides) into CSS custom properties. */
  function skinToVars(skin, overrides = {}, fontOverride = "") {
    const s = normalizeSkin(skin);
    const colors = { ...s.colors };
    Object.entries(overrides || {}).forEach(([k, v]) => {
      if (TOKEN_KEYS.includes(k) && HEX_RE.test(String(v))) colors[k] = v;
    });
    const vars = {};
    TOKEN_KEYS.forEach((k) => { vars[`--${k}`] = colors[k]; });
    const fontKey = fontOverride && FONTS[fontOverride] ? fontOverride : s.font;
    vars["--font"] = FONTS[fontKey].stack;
    vars["--radius"] = `${s.radius}px`;
    vars["--border-w"] = `${s.border_width}px`;
    vars["--glow"] = `${s.glow}px`;
    vars["--header-case"] = s.header_case === "normal" ? "none" : "uppercase";
    vars["--header-spacing"] = s.header_case === "normal" ? "0.02em" : "0.08em";
    Object.assign(vars, HEADER_VARS_BASE, HEADER_VARS[s.header_style] || {});
    const pat = PATTERN_VARS[s.pattern] || PATTERN_VARS.none;
    vars["--pattern-image"] = pat.image;
    vars["--pattern-size"] = pat.size;
    return {
      vars,
      attrs: { pattern: s.pattern, header: s.header_style },
      scheme: luminance(colors.bg) > 0.4 ? "light" : "dark",
    };
  }

  /** Apply a skin to any element (used by the Skin Designer's scoped preview). */
  function applySkinTo(el, skin, overrides = {}, fontOverride = "") {
    const { vars, attrs, scheme } = skinToVars(skin, overrides, fontOverride);
    Object.entries(vars).forEach(([k, v]) => el.style.setProperty(k, v));
    el.dataset.pattern = attrs.pattern;
    el.dataset.header = attrs.header;
    el.style.colorScheme = scheme;
  }

  function applyTheme() {
    const skin = resolveSkin();
    applySkinTo(root, skin, prefs.overrides, prefs.font);
    root.style.setProperty("--ui-scale", String(clampNum(prefs.scale, 0.8, 1.4, 1)));
    root.style.setProperty("--space", String(clampNum(prefs.density, 0.6, 1.5, 1)));

    const lay = pageLayout();
    root.dataset.side = lay.side === "left" ? "left" : "right";
    root.style.setProperty("--side-w", `${clampNum(lay.sideW, 300, 760, PAGE_DEFAULT_SIDE_W[PAGE] || 430)}px`);
    root.style.setProperty("--dock-w", `${clampNum(lay.dockW, 240, 640, 360)}px`);
    root.dataset.activeSkin = skin.skin_id;

    window.dispatchEvent(new CustomEvent("sfb-theme-change", { detail: { skin } }));
  }

  // Apply immediately (we are in <head>) so there is no flash of the stock theme.
  applyTheme();

  // ------------------------------------------------------------------------
  // Skin catalogue from the server
  // ------------------------------------------------------------------------
  async function refreshSkins() {
    try {
      const res = await fetch("/api/skins", { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      const next = {};
      (data.skins || []).forEach((s) => { if (s && s.skin_id) next[s.skin_id] = normalizeSkin(s); });
      if (!next.default) next.default = normalizeSkin(DEFAULT_SKIN);
      skins = next;
      writeJson(LS_SKINS, skins);
      applyTheme();
      renderSkinTiles();
    } catch (_) {}
  }

  // ------------------------------------------------------------------------
  // Shared navigation
  // ------------------------------------------------------------------------
  function initNav() {
    let lastMatch = "";
    try { lastMatch = sessionStorage.getItem("sfb_last_match") || ""; } catch (_) {}
    document.querySelectorAll(".app-nav a[data-nav]").forEach((a) => {
      if (a.dataset.nav === PAGE) a.classList.add("active");
      if (a.dataset.nav === "tactical" && PAGE !== "tactical" && lastMatch) a.href = "/" + lastMatch;
    });
    document.querySelectorAll("[data-open-customizer]").forEach((btn) => {
      btn.addEventListener("click", () => openCustomizer());
    });
  }

  // ------------------------------------------------------------------------
  // Movable / collapsible / hideable panels
  // ------------------------------------------------------------------------
  let defaultPlacement = [];
  let editing = false;
  let dragEl = null;
  let editBar = null;

  const zones = () => [...document.querySelectorAll("[data-zone]")];
  const panels = () => [...document.querySelectorAll("[data-panel]")];
  const panelById = (id) => document.querySelector(`[data-panel="${CSS.escape(id)}"]`);
  const zoneById = (id) => document.querySelector(`[data-zone="${CSS.escape(id)}"]`);

  function panelTitle(p) {
    if (p.dataset.panelTitle) return p.dataset.panelTitle;
    const h = p.querySelector(":scope > h2, :scope > h3");
    const t = h ? (h.querySelector("span")?.textContent || h.textContent) : p.dataset.panel;
    return (t || p.dataset.panel).replace(/\s+/g, " ").trim().slice(0, 48);
  }

  function directPanels(zone) {
    return [...zone.children].filter((c) => c.hasAttribute("data-panel"));
  }

  function captureLayout() {
    const lay = pageLayout();
    lay.zones = {};
    zones().forEach((z) => { lay.zones[z.dataset.zone] = directPanels(z).map((p) => p.dataset.panel); });
    lay.collapsed = panels().filter((p) => p.classList.contains("panel-collapsed")).map((p) => p.dataset.panel);
    lay.hidden = panels().filter((p) => p.classList.contains("panel-user-hidden")).map((p) => p.dataset.panel);
    savePrefs();
  }

  function restoreLayout() {
    const lay = pageLayout();
    if (lay.zones) {
      Object.entries(lay.zones).forEach(([zid, ids]) => {
        const z = zoneById(zid);
        if (!z || !Array.isArray(ids)) return;
        ids.forEach((id) => {
          const p = panelById(id);
          if (p && !p.contains(z)) z.appendChild(p);
        });
      });
    }
    const collapsed = new Set(lay.collapsed || []);
    const hidden = new Set(lay.hidden || []);
    panels().forEach((p) => {
      p.classList.toggle("panel-collapsed", collapsed.has(p.dataset.panel));
      p.classList.toggle("panel-user-hidden", hidden.has(p.dataset.panel));
    });
  }

  function resetLayout() {
    defaultPlacement.forEach(({ zone, ids }) => {
      ids.forEach((id) => { const p = panelById(id); if (p) zone.appendChild(p); });
    });
    panels().forEach((p) => p.classList.remove("panel-collapsed", "panel-user-hidden"));
    const lay = pageLayout();
    delete lay.zones; delete lay.collapsed; delete lay.hidden;
    delete lay.side; delete lay.sideW; delete lay.dockW;
    savePrefs();
    applyTheme();
    renderLayoutPane();
  }

  function initPanels() {
    defaultPlacement = zones().map((z) => ({ zone: z, ids: directPanels(z).map((p) => p.dataset.panel) }));

    panels().forEach((p) => {
      const h = p.querySelector(":scope > h2, :scope > h3");
      if (!h) return;
      h.classList.add("has-collapse");
      h.title = h.title || "Click to collapse / expand";
      h.addEventListener("click", (e) => {
        if (editing) return;
        if (e.target.closest("button, a, select, input, textarea, label, option")) return;
        p.classList.toggle("panel-collapsed");
        captureLayout();
        renderLayoutPane();
      });
    });

    restoreLayout();

    document.addEventListener("dragstart", (e) => {
      if (!editing) return;
      const p = e.target.closest?.("[data-panel]");
      if (!p) return;
      dragEl = p;
      p.classList.add("dragging");
      e.dataTransfer.effectAllowed = "move";
      try { e.dataTransfer.setData("text/plain", p.dataset.panel); } catch (_) {}
    });
    document.addEventListener("dragover", (e) => {
      if (!editing || !dragEl) return;
      const zone = e.target.closest?.("[data-zone]");
      if (!zone || dragEl.contains(zone)) return;
      e.preventDefault();
      const before = insertionPoint(zone, e.clientX, e.clientY);
      if (before === dragEl) return;
      if (before) zone.insertBefore(dragEl, before);
      else if (dragEl.parentElement !== zone || zone.lastElementChild !== dragEl) zone.appendChild(dragEl);
    });
    document.addEventListener("drop", (e) => {
      if (editing && dragEl) e.preventDefault();
    });
    document.addEventListener("dragend", () => {
      if (!dragEl) return;
      dragEl.classList.remove("dragging");
      dragEl = null;
      captureLayout();
      renderLayoutPane();
    });
  }

  function insertionPoint(zone, x, y) {
    for (const p of directPanels(zone)) {
      if (p === dragEl) continue;
      const r = p.getBoundingClientRect();
      if (y < r.top) return p;
      if (y <= r.bottom && x < r.left + r.width / 2) return p;
    }
    return null;
  }

  function setEditing(on) {
    editing = on;
    root.classList.toggle("layout-editing", on);
    panels().forEach((p) => { p.draggable = on; });
    if (on && !editBar) {
      editBar = document.createElement("div");
      editBar.className = "layout-edit-bar";
      editBar.innerHTML =
        `<span>Layout edit mode &middot; drag panels between columns</span>` +
        `<button type="button" class="small" data-act="reset">Reset</button>` +
        `<button type="button" class="small ok-btn" data-act="done">Done</button>`;
      editBar.addEventListener("click", (e) => {
        const act = e.target.closest("button")?.dataset.act;
        if (act === "done") setEditing(false);
        if (act === "reset") resetLayout();
      });
      document.body.appendChild(editBar);
    }
    if (editBar) editBar.classList.toggle("hidden", !on);
    if (!on) captureLayout();
  }

  // ------------------------------------------------------------------------
  // Interface customizer drawer
  // ------------------------------------------------------------------------
  let drawer = null;
  let backdrop = null;

  function esc(s) {
    return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function buildCustomizer() {
    backdrop = document.createElement("div");
    backdrop.className = "sfb-backdrop";
    drawer = document.createElement("section");
    drawer.className = "sfb-drawer";
    drawer.id = "sfb-ui-drawer";
    drawer.setAttribute("aria-hidden", "true");
    drawer.innerHTML = `
      <div class="sfb-drawer-head">
        <h2>Interface &middot; Customize</h2>
        <button type="button" class="small" data-close>Close (Esc)</button>
      </div>
      <div class="sfb-drawer-tabs">
        <button type="button" class="sfb-drawer-tab active" data-pane="skins">Skins</button>
        <button type="button" class="sfb-drawer-tab" data-pane="colors">Colors &amp; Text</button>
        <button type="button" class="sfb-drawer-tab" data-pane="layout">Layout</button>
        <button type="button" class="sfb-drawer-tab" data-pane="share">Import / Export</button>
      </div>
      <div class="sfb-drawer-body">
        <div class="sfb-drawer-pane active" data-pane="skins">
          <h4>Species Skins</h4>
          <div class="sfb-ref-note">Standard skins published by the game designer. Your personal color tweaks (Colors tab) are layered on top.</div>
          <div class="skin-grid" id="sfb-skin-grid"></div>
          <h4>Faction Matching</h4>
          <label class="row" style="gap:8px;cursor:pointer;">
            <input type="checkbox" id="sfb-auto-faction" />
            <span>On the Tactical Map, automatically wear the skin of the empire I'm playing</span>
          </label>
          <div class="row mt-8">
            <a class="nav-link" href="/skinbuilder">Open the Skin Designer &rarr;</a>
          </div>
        </div>

        <div class="sfb-drawer-pane" data-pane="colors">
          <h4>Text &amp; Density</h4>
          <div class="field"><label>Font</label>
            <select id="sfb-font-select"></select>
          </div>
          <div class="field"><label>Panel text size <span id="sfb-scale-val"></span></label>
            <input type="range" id="sfb-scale" min="0.8" max="1.4" step="0.05" style="width:150px;" />
          </div>
          <div class="field"><label>Spacing</label>
            <select id="sfb-density">
              <option value="0.7">Compact</option>
              <option value="1">Standard</option>
              <option value="1.3">Comfortable</option>
            </select>
          </div>
          <div class="row mb-6" style="justify-content:space-between;margin-top:12px;">
            <span class="sfb-ref-note" style="margin:0;">Highlighted colors are your personal overrides.</span>
            <button type="button" class="small warn-btn" id="sfb-clear-overrides">Reset all colors</button>
          </div>
          <div id="sfb-token-list"></div>
        </div>

        <div class="sfb-drawer-pane" data-pane="layout">
          <h4>Arrange Panels</h4>
          <div class="row mb-6">
            <button type="button" class="primary" id="sfb-edit-layout">Drag &amp; drop panels on the page</button>
            <button type="button" class="small danger-btn" id="sfb-reset-layout">Reset layout</button>
          </div>
          <div class="sfb-ref-note">Click any panel header to collapse it. Use the list below to reorder, move between columns, or hide panels.</div>
          <div class="field"><label>Control column side</label>
            <select id="sfb-side">
              <option value="right">Right</option>
              <option value="left">Left</option>
            </select>
          </div>
          <div class="field"><label>Control column width <span id="sfb-sidew-val"></span></label>
            <input type="range" id="sfb-sidew" min="300" max="760" step="10" style="width:150px;" />
          </div>
          <div class="field" id="sfb-dockw-row"><label>Extra dock width <span id="sfb-dockw-val"></span></label>
            <input type="range" id="sfb-dockw" min="240" max="640" step="10" style="width:150px;" />
          </div>
          <div id="sfb-layout-lists"></div>
        </div>

        <div class="sfb-drawer-pane" data-pane="share">
          <h4>Your Interface Profile</h4>
          <div class="sfb-ref-note">Copy this JSON to move your skin choice, colors and layouts to another browser, or paste one in and apply it.</div>
          <textarea id="sfb-prefs-json" class="code" spellcheck="false" style="min-height:260px;"></textarea>
          <div class="row mt-6">
            <button type="button" class="small" id="sfb-copy-prefs">Copy</button>
            <button type="button" class="small primary" id="sfb-apply-prefs">Apply pasted profile</button>
            <button type="button" class="small danger-btn" id="sfb-reset-all">Factory reset</button>
          </div>
          <div id="sfb-prefs-msg" class="msg-ok"></div>
        </div>
      </div>`;
    document.body.append(backdrop, drawer);

    backdrop.addEventListener("click", closeCustomizer);
    drawer.querySelector("[data-close]").addEventListener("click", closeCustomizer);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && drawer.classList.contains("open")) closeCustomizer();
      if (e.key === "Escape" && editing) setEditing(false);
    });

    drawer.querySelectorAll(".sfb-drawer-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        drawer.querySelectorAll(".sfb-drawer-tab").forEach((t) => t.classList.toggle("active", t === tab));
        drawer.querySelectorAll(".sfb-drawer-pane").forEach((p) => p.classList.toggle("active", p.dataset.pane === tab.dataset.pane));
        if (tab.dataset.pane === "share") renderSharePane();
      });
    });

    // Skins
    const auto = drawer.querySelector("#sfb-auto-faction");
    auto.checked = Boolean(prefs.autoFaction);
    auto.addEventListener("change", () => { prefs.autoFaction = auto.checked; savePrefs(); applyTheme(); renderSkinTiles(); });

    // Text & density
    const fontSel = drawer.querySelector("#sfb-font-select");
    fontSel.innerHTML = `<option value="">Skin default</option>` +
      Object.entries(FONTS).map(([k, f]) => `<option value="${k}">${esc(f.label)}</option>`).join("");
    fontSel.value = prefs.font || "";
    fontSel.addEventListener("change", () => { prefs.font = fontSel.value; savePrefs(); applyTheme(); });

    const scale = drawer.querySelector("#sfb-scale");
    const scaleVal = drawer.querySelector("#sfb-scale-val");
    scale.value = String(prefs.scale || 1);
    scaleVal.textContent = `${Math.round((prefs.scale || 1) * 100)}%`;
    scale.addEventListener("input", () => {
      prefs.scale = Number(scale.value);
      scaleVal.textContent = `${Math.round(prefs.scale * 100)}%`;
      savePrefs(); applyTheme();
    });

    const density = drawer.querySelector("#sfb-density");
    density.value = String(prefs.density || 1);
    density.addEventListener("change", () => { prefs.density = Number(density.value); savePrefs(); applyTheme(); });

    drawer.querySelector("#sfb-clear-overrides").addEventListener("click", () => {
      prefs.overrides = {};
      savePrefs(); applyTheme(); renderTokenList();
    });

    // Layout
    drawer.querySelector("#sfb-edit-layout").addEventListener("click", () => { closeCustomizer(); setEditing(true); });
    drawer.querySelector("#sfb-reset-layout").addEventListener("click", resetLayout);
    const side = drawer.querySelector("#sfb-side");
    side.addEventListener("change", () => { pageLayout().side = side.value; savePrefs(); applyTheme(); });
    const sideW = drawer.querySelector("#sfb-sidew");
    sideW.addEventListener("input", () => {
      pageLayout().sideW = Number(sideW.value);
      drawer.querySelector("#sfb-sidew-val").textContent = `${sideW.value}px`;
      savePrefs(); applyTheme();
    });
    const dockW = drawer.querySelector("#sfb-dockw");
    dockW.addEventListener("input", () => {
      pageLayout().dockW = Number(dockW.value);
      drawer.querySelector("#sfb-dockw-val").textContent = `${dockW.value}px`;
      savePrefs(); applyTheme();
    });

    drawer.querySelector("#sfb-layout-lists").addEventListener("click", onLayoutListClick);
    drawer.querySelector("#sfb-layout-lists").addEventListener("change", onLayoutListChange);

    // Share
    drawer.querySelector("#sfb-copy-prefs").addEventListener("click", async () => {
      const ta = drawer.querySelector("#sfb-prefs-json");
      try { await navigator.clipboard.writeText(ta.value); setShareMsg("Copied to clipboard."); }
      catch (_) { ta.select(); setShareMsg("Select-all done - press Ctrl+C to copy."); }
    });
    drawer.querySelector("#sfb-apply-prefs").addEventListener("click", () => {
      try {
        const parsed = JSON.parse(drawer.querySelector("#sfb-prefs-json").value);
        prefs = { ...DEFAULT_PREFS, ...parsed };
        savePrefs(); applyTheme(); restoreLayout(); syncControls();
        setShareMsg("Profile applied.");
      } catch (err) {
        setShareMsg(`Invalid JSON: ${err.message}`, true);
      }
    });
    drawer.querySelector("#sfb-reset-all").addEventListener("click", () => {
      if (!confirm("Reset skin, colors and every page layout to factory defaults?")) return;
      prefs = JSON.parse(JSON.stringify(DEFAULT_PREFS));
      savePrefs();
      resetLayout();
      applyTheme(); syncControls();
      setShareMsg("Interface reset to defaults.");
    });
  }

  function setShareMsg(text, isErr = false) {
    const el = drawer.querySelector("#sfb-prefs-msg");
    el.className = isErr ? "msg-err" : "msg-ok";
    el.textContent = text;
  }

  function syncControls() {
    if (!drawer) return;
    drawer.querySelector("#sfb-auto-faction").checked = Boolean(prefs.autoFaction);
    drawer.querySelector("#sfb-font-select").value = prefs.font || "";
    drawer.querySelector("#sfb-scale").value = String(prefs.scale || 1);
    drawer.querySelector("#sfb-scale-val").textContent = `${Math.round((prefs.scale || 1) * 100)}%`;
    drawer.querySelector("#sfb-density").value = String(prefs.density || 1);
    renderSkinTiles();
    renderTokenList();
    renderLayoutPane();
  }

  function renderSkinTiles() {
    const grid = drawer?.querySelector("#sfb-skin-grid");
    if (!grid) return;
    const active = resolveSkin().skin_id;
    const list = Object.values(skins).sort((a, b) =>
      (a.skin_id === "default" ? -1 : b.skin_id === "default" ? 1 : a.name.localeCompare(b.name)));
    grid.innerHTML = list.map((s) => {
      const c = s.colors;
      const sw = ["bg", "card", "accent", "ok", "warn", "danger"].map((k) => `<span style="background:${c[k]}"></span>`).join("");
      return `<button type="button" class="skin-tile${s.skin_id === active ? " active" : ""}" data-skin="${esc(s.skin_id)}"
                style="font-family:${esc(FONTS[s.font]?.stack || "inherit")};">
                <div class="swatches">${sw}</div>
                <div class="meta"><strong>${esc(s.name)}</strong><small>${esc(s.species || "")}${s.source === "custom" ? " &middot; custom" : ""}</small></div>
              </button>`;
    }).join("");
    grid.querySelectorAll("[data-skin]").forEach((btn) => {
      btn.addEventListener("click", () => {
        prefs.skin = btn.dataset.skin;
        if (prefs.autoFaction && PAGE === "tactical" && findFactionSkin(factionRole)) {
          prefs.autoFaction = false;
          drawer.querySelector("#sfb-auto-faction").checked = false;
        }
        draftSkin = null;
        savePrefs(); applyTheme(); renderSkinTiles(); renderTokenList();
      });
    });
  }

  function renderTokenList() {
    const box = drawer?.querySelector("#sfb-token-list");
    if (!box) return;
    const skin = resolveSkin();
    const groups = {};
    TOKENS.forEach((t) => { (groups[t.group] = groups[t.group] || []).push(t); });
    box.innerHTML = Object.entries(groups).map(([g, list]) => (
      `<h4>${esc(g)}</h4>` + list.map((t) => {
        const over = prefs.overrides[t.key];
        const val = over || skin.colors[t.key];
        return `<div class="token-row${over ? " overridden" : ""}" data-token="${t.key}">
          <label title="--${t.key}">${esc(t.label)}</label>
          <input type="color" value="${val}" />
          <input type="text" value="${val}" maxlength="7" spellcheck="false" />
          <button type="button" class="small ghost" title="Revert to skin color" ${over ? "" : "disabled"}>&#8634;</button>
        </div>`;
      }).join("")
    )).join("");

    box.querySelectorAll(".token-row").forEach((row) => {
      const key = row.dataset.token;
      const color = row.querySelector('input[type="color"]');
      const text = row.querySelector('input[type="text"]');
      const revert = row.querySelector("button");
      const set = (v) => {
        prefs.overrides[key] = v.toLowerCase();
        color.value = v; text.value = v;
        row.classList.add("overridden"); revert.disabled = false;
        savePrefs(); applyTheme();
      };
      color.addEventListener("input", () => set(color.value));
      text.addEventListener("change", () => {
        const v = text.value.trim().startsWith("#") ? text.value.trim() : `#${text.value.trim()}`;
        if (HEX_RE.test(v)) set(v); else text.value = color.value;
      });
      revert.addEventListener("click", () => {
        delete prefs.overrides[key];
        savePrefs(); applyTheme(); renderTokenList();
      });
    });
  }

  function renderLayoutPane() {
    if (!drawer) return;
    const lay = pageLayout();
    drawer.querySelector("#sfb-side").value = lay.side === "left" ? "left" : "right";
    const sw = clampNum(lay.sideW, 300, 760, PAGE_DEFAULT_SIDE_W[PAGE] || 430);
    drawer.querySelector("#sfb-sidew").value = String(sw);
    drawer.querySelector("#sfb-sidew-val").textContent = `${sw}px`;
    const dw = clampNum(lay.dockW, 240, 640, 360);
    drawer.querySelector("#sfb-dockw").value = String(dw);
    drawer.querySelector("#sfb-dockw-val").textContent = `${dw}px`;
    drawer.querySelector("#sfb-dockw-row").classList.toggle("hidden", !document.querySelector(".dock[data-zone]"));

    const zs = zones();
    const lists = drawer.querySelector("#sfb-layout-lists");
    if (!zs.length) {
      lists.innerHTML = `<div class="sfb-ref-note">This page has no movable panels.</div>`;
      return;
    }
    const zoneOpts = (cur) => zs.map((z) =>
      `<option value="${esc(z.dataset.zone)}"${z.dataset.zone === cur ? " selected" : ""}>${esc(z.dataset.zoneLabel || z.dataset.zone)}</option>`).join("");
    lists.innerHTML = zs.map((z) => {
      const ps = directPanels(z);
      return `<h4>${esc(z.dataset.zoneLabel || z.dataset.zone)}</h4>` +
        (ps.length ? `<ul class="layout-list">` + ps.map((p, i) => {
          const hid = p.classList.contains("panel-user-hidden");
          const col = p.classList.contains("panel-collapsed");
          return `<li class="${hid ? "is-hidden" : ""}" data-id="${esc(p.dataset.panel)}">
            <span class="name">${esc(panelTitle(p))}</span>
            <label title="Visible"><input type="checkbox" data-act="show" ${hid ? "" : "checked"} /> show</label>
            <label title="Collapsed"><input type="checkbox" data-act="collapse" ${col ? "checked" : ""} /> fold</label>
            ${zs.length > 1 ? `<select data-act="zone" style="font-size:10px;padding:2px 4px;">${zoneOpts(z.dataset.zone)}</select>` : ""}
            <button type="button" class="small" data-act="up" ${i === 0 ? "disabled" : ""}>&uarr;</button>
            <button type="button" class="small" data-act="down" ${i === ps.length - 1 ? "disabled" : ""}>&darr;</button>
          </li>`;
        }).join("") + `</ul>` : `<div class="sfb-ref-note">(empty)</div>`);
    }).join("");
  }

  function onLayoutListClick(e) {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const p = panelById(btn.closest("li").dataset.id);
    if (!p) return;
    const sibs = directPanels(p.parentElement);
    const i = sibs.indexOf(p);
    if (btn.dataset.act === "up" && i > 0) p.parentElement.insertBefore(p, sibs[i - 1]);
    if (btn.dataset.act === "down" && i < sibs.length - 1) p.parentElement.insertBefore(sibs[i + 1], p);
    captureLayout();
    renderLayoutPane();
  }

  function onLayoutListChange(e) {
    const el = e.target.closest("[data-act]");
    if (!el) return;
    const p = panelById(el.closest("li").dataset.id);
    if (!p) return;
    if (el.dataset.act === "show") p.classList.toggle("panel-user-hidden", !el.checked);
    if (el.dataset.act === "collapse") p.classList.toggle("panel-collapsed", el.checked);
    if (el.dataset.act === "zone") { const z = zoneById(el.value); if (z) z.appendChild(p); }
    captureLayout();
    renderLayoutPane();
  }

  function renderSharePane() {
    const ta = drawer.querySelector("#sfb-prefs-json");
    ta.value = JSON.stringify(prefs, null, 2);
    setShareMsg("");
  }

  function openCustomizer() {
    if (!drawer) return;
    syncControls();
    drawer.classList.add("open");
    backdrop.classList.add("open");
    drawer.setAttribute("aria-hidden", "false");
  }
  function closeCustomizer() {
    if (!drawer) return;
    drawer.classList.remove("open");
    backdrop.classList.remove("open");
    drawer.setAttribute("aria-hidden", "true");
  }

  // ------------------------------------------------------------------------
  // Draft-skin preview (opened from the Skin Designer)
  // ------------------------------------------------------------------------
  function initPreviewMode() {
    if (!PREVIEW_MODE) return;
    const banner = document.createElement("div");
    banner.className = "preview-banner";
    const label = () => `Previewing draft skin: ${draftSkin?.name || "(none)"} - live from Skin Designer`;
    banner.textContent = label();
    document.body.appendChild(banner);
    window.addEventListener("storage", (e) => {
      if (e.key !== LS_DRAFT) return;
      draftSkin = readJson(LS_DRAFT, null);
      banner.textContent = label();
      applyTheme();
    });
  }

  // ------------------------------------------------------------------------
  // Boot
  // ------------------------------------------------------------------------
  function boot() {
    initNav();
    initPanels();
    buildCustomizer();
    initPreviewMode();
    refreshSkins();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();

  // ------------------------------------------------------------------------
  // Public API
  // ------------------------------------------------------------------------
  window.SFBTheme = {
    TOKENS, FONTS, HEADER_STYLES, PATTERNS, DEFAULT_SKIN, LS_DRAFT, PAGE,
    normalizeSkin, skinToVars, applySkinTo, contrastRatio, luminance,
    getSkins: () => ({ ...skins }),
    getActiveSkin: resolveSkin,
    refreshSkins,
    openCustomizer,
    setLayoutEditing: setEditing,
    /** Called by the tactical client whenever the player's role changes. */
    setFaction(role) {
      if (role === factionRole) return;
      factionRole = role;
      if (prefs.autoFaction) applyTheme();
    },
    /** Read the live value of a theme token (e.g. "accent"). */
    token(key) {
      return getComputedStyle(root).getPropertyValue(`--${key}`).trim();
    },
  };
})();
