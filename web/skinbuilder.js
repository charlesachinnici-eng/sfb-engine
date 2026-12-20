(() => {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const HEX_RE = /^#[0-9a-fA-F]{6}$/;
  const T = window.SFBTheme;

  // DOM references
  const skinSelect = document.getElementById("skin-select");
  const skId = document.getElementById("sk-id");
  const skName = document.getElementById("sk-name");
  const skSpecies = document.getElementById("sk-species");
  const skDesc = document.getElementById("sk-desc");
  const skEmpires = document.getElementById("sk-empires");

  const skFont = document.getElementById("sk-font");
  const skHeaderStyle = document.getElementById("sk-header-style");
  const skHeaderCase = document.getElementById("sk-header-case");
  const skPattern = document.getElementById("sk-pattern");
  const skRadius = document.getElementById("sk-radius");
  const skRadiusVal = document.getElementById("sk-radius-val");
  const skBorderW = document.getElementById("sk-borderw");
  const skBorderWVal = document.getElementById("sk-borderw-val");
  const skGlow = document.getElementById("sk-glow");
  const skGlowVal = document.getElementById("sk-glow-val");

  const genBase = document.getElementById("gen-base");
  const genAccent = document.getElementById("gen-accent");
  const genWarn = document.getElementById("gen-warn");

  const contrastBar = document.getElementById("contrast-bar");
  const tokenGroups = document.getElementById("token-groups");
  const previewStage = document.getElementById("preview-stage");
  const pvSkinTitle = document.getElementById("pv-skin-title");
  const pvSpeciesTag = document.getElementById("pv-species-tag");
  const pvHexSvg = document.getElementById("pv-hex-svg");

  const btnDelete = document.getElementById("btn-delete");
  const statusMsg = document.getElementById("status-msg");
  const jsonPreview = document.getElementById("json-preview");

  let catalog = {};
  let currentSource = "custom";
  let draft = T.normalizeSkin(T.DEFAULT_SKIN);

  // ------------------------------------------------------------------------
  // Color math for the Quick Species Palette Generator
  // ------------------------------------------------------------------------
  function hexToRgb(hex) {
    const h = hex.replace("#", "");
    return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
  }
  function rgbToHex(r, g, b) {
    const c = (n) => Math.max(0, Math.min(255, Math.round(n))).toString(16).padStart(2, "0");
    return `#${c(r)}${c(g)}${c(b)}`;
  }
  function mix(hexA, hexB, weightA) {
    const [r1, g1, b1] = hexToRgb(hexA);
    const [r2, g2, b2] = hexToRgb(hexB);
    return rgbToHex(
      r1 * weightA + r2 * (1 - weightA),
      g1 * weightA + g2 * (1 - weightA),
      b1 * weightA + b2 * (1 - weightA),
    );
  }

  function generateCohesivePalette(baseHex, accentHex, warnHex) {
    const isLight = T.luminance(baseHex) > 0.4;
    const ink = isLight ? "#0b1120" : "#f8fafc";
    const deep = isLight ? "#e2e8f0" : "#000000";
    const lift = isLight ? "#ffffff" : "#ffffff";

    return {
      bg: baseHex,
      "bg-deep": mix(baseHex, deep, isLight ? 0.78 : 0.55),
      panel: isLight ? mix(baseHex, lift, 0.55) : mix(baseHex, lift, 0.95),
      card: isLight ? mix(baseHex, lift, 0.35) : mix(baseHex, lift, 0.92),
      "card-alt": isLight ? mix(baseHex, deep, 0.92) : mix(baseHex, deep, 0.85),
      control: isLight ? mix(baseHex, deep, 0.86) : mix(baseHex, lift, 0.86),
      border: isLight ? mix(baseHex, ink, 0.82) : mix(baseHex, accentHex, 0.78),
      "border-strong": isLight ? mix(baseHex, ink, 0.68) : mix(baseHex, accentHex, 0.62),
      text: mix(ink, baseHex, 0.88),
      "text-strong": ink,
      muted: mix(ink, baseHex, 0.58),
      dim: mix(ink, baseHex, 0.38),
      accent: accentHex,
      ok: isLight ? "#059669" : "#34d399",
      warn: warnHex,
      danger: isLight ? "#dc2626" : "#f87171",
      purple: isLight ? "#9333ea" : "#c084fc",
      "hex-fill": isLight ? mix(baseHex, lift, 0.6) : mix(baseHex, lift, 0.93),
      "hex-stroke": isLight ? mix(baseHex, ink, 0.82) : mix(baseHex, accentHex, 0.8),
      "hex-label": mix(ink, baseHex, 0.42),
      highlight: warnHex,
      planet: mix(accentHex, deep, 0.6),
      "planet-edge": mix(accentHex, lift, 0.55),
      asteroid: "#78716c",
      "asteroid-edge": "#d6d3d1",
      plasma: "#f97316",
    };
  }

  // ------------------------------------------------------------------------
  // Build static select options & token inputs
  // ------------------------------------------------------------------------
  function initControls() {
    skFont.innerHTML = Object.entries(T.FONTS)
      .map(([k, f]) => `<option value="${k}">${f.label}</option>`).join("");
    skHeaderStyle.innerHTML = Object.entries(T.HEADER_STYLES)
      .map(([k, label]) => `<option value="${k}">${label}</option>`).join("");
    skPattern.innerHTML = Object.entries(T.PATTERNS)
      .map(([k, label]) => `<option value="${k}">${label}</option>`).join("");

    const groups = {};
    T.TOKENS.forEach((t) => { (groups[t.group] = groups[t.group] || []).push(t); });
    tokenGroups.innerHTML = Object.entries(groups).map(([g, list]) => (
      `<div class="token-group"><h4>${g}</h4>` + list.map((t) => (
        `<div class="designer-token-row" data-token="${t.key}">` +
          `<label title="--${t.key}">${t.label}</label>` +
          `<input type="color" value="${t.def}" />` +
          `<input type="text" value="${t.def}" maxlength="7" spellcheck="false" />` +
        `</div>`
      )).join("") + `</div>`
    )).join("");

    tokenGroups.querySelectorAll(".designer-token-row").forEach((row) => {
      const key = row.dataset.token;
      const colorInp = row.querySelector('input[type="color"]');
      const textInp = row.querySelector('input[type="text"]');
      colorInp.addEventListener("input", () => {
        draft.colors[key] = colorInp.value.toLowerCase();
        textInp.value = draft.colors[key];
        syncPreviewAndJson();
      });
      textInp.addEventListener("change", () => {
        const v = textInp.value.trim().startsWith("#") ? textInp.value.trim() : `#${textInp.value.trim()}`;
        if (HEX_RE.test(v)) {
          draft.colors[key] = v.toLowerCase();
          colorInp.value = draft.colors[key];
          textInp.value = draft.colors[key];
          syncPreviewAndJson();
        } else {
          textInp.value = draft.colors[key];
        }
      });
    });

    [skId, skName, skSpecies, skDesc, skEmpires].forEach((el) => {
      el.addEventListener("input", () => { readMetaFromForm(); syncPreviewAndJson(); });
    });
    [skFont, skHeaderStyle, skHeaderCase, skPattern, skRadius, skBorderW, skGlow].forEach((el) => {
      el.addEventListener("input", () => { readMetaFromForm(); syncPreviewAndJson(); });
      el.addEventListener("change", () => { readMetaFromForm(); syncPreviewAndJson(); });
    });
  }

  // ------------------------------------------------------------------------
  // Mini tactical hex map inside the scoped live preview
  // ------------------------------------------------------------------------
  function renderPreviewMap() {
    pvHexSvg.innerHTML = "";
    const R = 18;
    const h = Math.sqrt(3) * R;
    const svgEl = (tag, attrs) => {
      const el = document.createElementNS(SVG_NS, tag);
      Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, String(v)));
      return el;
    };
    const hexPts = (cx, cy, r) => {
      const pts = [];
      for (let i = 0; i < 6; i++) {
        const a = (Math.PI / 180) * (60 * i);
        pts.push(`${(cx + r * Math.cos(a)).toFixed(1)},${(cy + r * Math.sin(a)).toFixed(1)}`);
      }
      return pts.join(" ");
    };
    const center = (col, row) => ({
      x: 24 + (col - 1) * (1.5 * R),
      y: 22 + (row - 1) * h + (col % 2 === 0 ? h / 2 : 0),
    });

    const lof = new Set(["0302", "0402", "0502", "0602"]);
    for (let col = 1; col <= 11; col++) {
      for (let row = 1; row <= 3; row++) {
        const code = `${String(col).padStart(2, "0")}${String(row).padStart(2, "0")}`;
        const { x, y } = center(col, row);
        const cls = lof.has(code) ? (code === "0502" ? "hex-cell lof obscured" : "hex-cell lof") : "hex-cell";
        pvHexSvg.appendChild(svgEl("polygon", { points: hexPts(x, y, R), class: cls }));
        const lbl = svgEl("text", { x, y: y + R * 0.72, class: "hex-label" });
        lbl.textContent = code;
        pvHexSvg.appendChild(lbl);
      }
    }

    // Planet at 0802
    const p = center(8, 2);
    pvHexSvg.appendChild(svgEl("circle", { cx: p.x, cy: p.y, r: R * 0.54, fill: "var(--planet)", stroke: "var(--planet-edge)", "stroke-width": 1.5 }));
    // Asteroids at 0502
    const a = center(5, 2);
    [[-5, -3], [5, -2], [0, 4], [-5, 3]].forEach(([ox, oy]) => {
      pvHexSvg.appendChild(svgEl("circle", { cx: a.x + ox, cy: a.y + oy, r: 2.3, fill: "var(--asteroid)", stroke: "var(--asteroid-edge)", "stroke-width": 0.7 }));
    });
    // Friendly ship at 0202
    const s1 = center(2, 2);
    pvHexSvg.appendChild(svgEl("circle", { cx: s1.x, cy: s1.y, r: 12, fill: "none", stroke: "var(--ok)", "stroke-width": 1.4, "stroke-dasharray": "3 2" }));
    pvHexSvg.appendChild(svgEl("polygon", { points: "9,0 -6,-5 -3,0 -6,5", fill: "var(--accent)", stroke: "var(--bg-deep)", "stroke-width": 1, transform: `translate(${s1.x},${s1.y}) rotate(-30)` }));
    // Target ship at 0602
    const s2 = center(6, 2);
    pvHexSvg.appendChild(svgEl("circle", { cx: s2.x, cy: s2.y, r: 13, fill: "none", stroke: "var(--highlight)", "stroke-width": 1.4 }));
    pvHexSvg.appendChild(svgEl("polygon", { points: "9,0 -6,-5 -3,0 -6,5", fill: "var(--danger)", stroke: "var(--bg-deep)", "stroke-width": 1, transform: `translate(${s2.x},${s2.y}) rotate(150)` }));
    // Plasma at 0401
    const pl = center(4, 1);
    pvHexSvg.appendChild(svgEl("circle", { cx: pl.x, cy: pl.y, r: 5.5, fill: "var(--plasma)", stroke: "var(--text-strong)", "stroke-width": 1.1 }));
  }

  // ------------------------------------------------------------------------
  // Form <-> Draft state synchronization
  // ------------------------------------------------------------------------
  function readMetaFromForm() {
    draft.skin_id = skId.value.trim().toLowerCase();
    draft.name = skName.value.trim();
    draft.species = skSpecies.value.trim() || "Generic";
    draft.description = skDesc.value.trim();
    draft.empires = skEmpires.value.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean);
    draft.font = skFont.value;
    draft.header_style = skHeaderStyle.value;
    draft.header_case = skHeaderCase.value;
    draft.pattern = skPattern.value;
    draft.radius = Number(skRadius.value);
    draft.border_width = Number(skBorderW.value);
    draft.glow = Number(skGlow.value);
  }

  function applyDraftToForm(skinObj, source = "custom") {
    draft = T.normalizeSkin(skinObj);
    currentSource = source;

    skId.value = draft.skin_id;
    skName.value = draft.name;
    skSpecies.value = draft.species;
    skDesc.value = draft.description;
    skEmpires.value = (draft.empires || []).join(", ");

    skFont.value = draft.font;
    skHeaderStyle.value = draft.header_style;
    skHeaderCase.value = draft.header_case;
    skPattern.value = draft.pattern;
    skRadius.value = String(draft.radius);
    skBorderW.value = String(draft.border_width);
    skGlow.value = String(draft.glow);

    genBase.value = draft.colors.bg;
    genAccent.value = draft.colors.accent;
    genWarn.value = draft.colors.warn;

    tokenGroups.querySelectorAll(".designer-token-row").forEach((row) => {
      const key = row.dataset.token;
      const val = draft.colors[key];
      row.querySelector('input[type="color"]').value = val;
      row.querySelector('input[type="text"]').value = val;
    });

    btnDelete.classList.toggle("hidden", currentSource !== "custom");
    syncPreviewAndJson();
  }

  function renderContrastChecks() {
    const checks = [
      { label: "Text / Card", a: draft.colors.text, b: draft.colors.card, min: 4.5 },
      { label: "Muted / Card", a: draft.colors.muted, b: draft.colors.card, min: 3.0 },
      { label: "Accent / Card", a: draft.colors.accent, b: draft.colors.card, min: 3.0 },
      { label: "Text / Control", a: draft.colors.text, b: draft.colors.control, min: 4.5 },
    ];
    contrastBar.innerHTML = checks.map((c) => {
      const ratio = T.contrastRatio(c.a, c.b);
      const cls = ratio >= c.min ? "pass" : ratio >= c.min * 0.75 ? "warn" : "fail";
      return `<span class="contrast-pill ${cls}" title="WCAG contrast ratio (target >= ${c.min}:1)">${c.label}: ${ratio.toFixed(1)}:1</span>`;
    }).join("");
  }

  function cleanDraftPayload() {
    return {
      skin_id: draft.skin_id,
      name: draft.name,
      species: draft.species,
      description: draft.description,
      empires: draft.empires,
      colors: { ...draft.colors },
      font: draft.font,
      radius: draft.radius,
      border_width: draft.border_width,
      glow: draft.glow,
      header_style: draft.header_style,
      header_case: draft.header_case,
      pattern: draft.pattern,
    };
  }

  function syncPreviewAndJson() {
    skRadiusVal.textContent = `${draft.radius}px`;
    skBorderWVal.textContent = `${draft.border_width}px`;
    skGlowVal.textContent = `${draft.glow}px`;

    pvSkinTitle.textContent = draft.name || draft.skin_id || "Untitled Skin";
    pvSpeciesTag.textContent = draft.species || "Generic";

    T.applySkinTo(previewStage, draft);
    renderContrastChecks();

    const payload = cleanDraftPayload();
    jsonPreview.value = JSON.stringify(payload, null, 2);
    try { localStorage.setItem(T.LS_DRAFT, JSON.stringify(payload)); } catch (_) {}
  }

  function setStatus(text, isErr = false) {
    statusMsg.className = isErr ? "msg-err" : "msg-ok";
    statusMsg.textContent = text;
  }

  // ------------------------------------------------------------------------
  // Server API actions
  // ------------------------------------------------------------------------
  async function refreshCatalog(selectId = null) {
    const res = await fetch("/api/skins", { cache: "no-store" });
    if (!res.ok) return;
    const list = (await res.json()).skins || [];
    catalog = {};
    list.forEach((s) => { catalog[s.skin_id] = s; });
    const sorted = list.slice().sort((a, b) =>
      (a.skin_id === "default" ? -1 : b.skin_id === "default" ? 1 : a.name.localeCompare(b.name)));
    skinSelect.innerHTML = sorted
      .map((s) => `<option value="${s.skin_id}">${s.name} (${s.species}${s.source === "custom" ? " · custom" : ""})</option>`)
      .join("");
    if (selectId && catalog[selectId]) skinSelect.value = selectId;
  }

  function loadSelectedSkin() {
    const id = skinSelect.value;
    if (!id || !catalog[id]) return;
    applyDraftToForm(catalog[id], catalog[id].source || "builtin");
    setStatus(`Loaded ${catalog[id].name} (${id}).`);
  }

  async function validateCurrent() {
    let payload;
    try { payload = JSON.parse(jsonPreview.value); }
    catch (err) { setStatus(`JSON parse error: ${err.message}`, true); return false; }

    const res = await fetch("/api/skins/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.valid) {
      setStatus(`Valid skin: ${data.name} (${data.skin_id}) · ${data.species}`);
      return true;
    }
    const detail = (data.errors || []).map((e) => `${(e.loc || []).join(".")}: ${e.msg}`).join("; ");
    setStatus(`Validation failed: ${detail}`, true);
    return false;
  }

  async function saveCurrent(activateAfter = false) {
    let payload;
    try { payload = JSON.parse(jsonPreview.value); }
    catch (err) { setStatus(`JSON parse error: ${err.message}`, true); return; }

    const res = await fetch("/api/skins", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      const detail = Array.isArray(data.detail)
        ? data.detail.map((e) => `${(e.loc || []).join(".")}: ${e.msg}`).join("; ")
        : String(data.detail || "Save failed");
      setStatus(`Save failed: ${detail}`, true);
      return;
    }

    await refreshCatalog(data.skin_id);
    await T.refreshSkins();
    currentSource = "custom";
    btnDelete.classList.remove("hidden");
    setStatus(`Saved ${data.skin_id} to data/skins/custom/.`);

    if (activateAfter) {
      try {
        const raw = localStorage.getItem("sfb_ui_prefs_v1");
        const p = raw ? JSON.parse(raw) : {};
        p.skin = data.skin_id;
        p.overrides = {};
        localStorage.setItem("sfb_ui_prefs_v1", JSON.stringify(p));
      } catch (_) {}
      window.location.reload();
    }
  }

  async function deleteCurrent() {
    const id = draft.skin_id;
    if (!id || !confirm(`Delete custom skin "${id}"? (If it overrides a built-in skin, the built-in version will be restored.)`)) return;
    const res = await fetch(`/api/skins/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      setStatus(data.detail || "Could not delete skin.", true);
      return;
    }
    await refreshCatalog();
    await T.refreshSkins();
    loadSelectedSkin();
    setStatus(`Deleted custom skin "${id}".`);
  }

  // ------------------------------------------------------------------------
  // Wire buttons
  // ------------------------------------------------------------------------
  document.getElementById("btn-load-skin").addEventListener("click", loadSelectedSkin);
  document.getElementById("btn-new-skin").addEventListener("click", () => {
    applyDraftToForm({
      ...T.DEFAULT_SKIN,
      skin_id: "new_species",
      name: "New Species Bridge",
      species: "Custom",
      description: "Custom alien species tactical UI skin.",
      empires: [],
    }, "custom");
    setStatus("Started a new skin draft.");
  });
  document.getElementById("btn-clone-skin").addEventListener("click", () => {
    const clone = cleanDraftPayload();
    clone.skin_id = `${clone.skin_id}_v2`;
    clone.name = `${clone.name} (Copy)`;
    applyDraftToForm(clone, "custom");
    setStatus(`Cloned to ${clone.skin_id}. Edit the Skin ID and save.`);
  });

  document.getElementById("btn-gen-palette").addEventListener("click", () => {
    draft.colors = generateCohesivePalette(genBase.value, genAccent.value, genWarn.value);
    applyDraftToForm(draft, currentSource);
    setStatus("Generated cohesive palette from your base & accent colors.");
  });
  document.getElementById("btn-reset-tokens").addEventListener("click", () => {
    draft.colors = { ...T.DEFAULT_SKIN.colors };
    applyDraftToForm(draft, currentSource);
    setStatus("Reset colors to Star Fleet Standard.");
  });

  document.getElementById("btn-live-tactical").addEventListener("click", () => {
    syncPreviewAndJson();
    window.open("/?skin_preview=1", "_blank", "noopener");
  });
  document.getElementById("btn-validate").addEventListener("click", validateCurrent);
  document.getElementById("btn-save").addEventListener("click", () => saveCurrent(false));
  document.getElementById("btn-use-now").addEventListener("click", () => saveCurrent(true));
  btnDelete.addEventListener("click", deleteCurrent);

  document.getElementById("btn-apply-json").addEventListener("click", () => {
    try {
      const parsed = JSON.parse(jsonPreview.value);
      applyDraftToForm(parsed, currentSource);
      setStatus("Applied manual JSON edits.");
    } catch (err) {
      setStatus(`Invalid JSON: ${err.message}`, true);
    }
  });
  document.getElementById("btn-download-json").addEventListener("click", () => {
    const blob = new Blob([jsonPreview.value + "\n"], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${draft.skin_id || "skin"}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  });

  // Boot
  initControls();
  renderPreviewMap();
  refreshCatalog().then(() => {
    if (catalog.klingon) {
      skinSelect.value = "klingon";
      loadSelectedSkin();
    } else if (skinSelect.options.length) {
      loadSelectedSkin();
    } else {
      applyDraftToForm(T.DEFAULT_SKIN, "custom");
    }
  });
})();
