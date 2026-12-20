(() => {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const FACINGS = ["A", "B", "C", "D", "E", "F"];
  const FACING_ANGLES = { A: -90, B: -30, C: 30, D: 90, E: 150, F: -150 };
  const HEX_R = 16;
  const SQRT3 = Math.sqrt(3);

  const scenarioSelect = document.getElementById("scenario-select");
  const scenarioMap = document.getElementById("scenario-map");
  const mapHint = document.getElementById("map-hint");
  const terrainCounts = document.getElementById("terrain-counts");
  const terrainChips = document.getElementById("terrain-chips");
  const unitsList = document.getElementById("units-list");
  const jsonPreview = document.getElementById("json-preview");
  const statusMsg = document.getElementById("status-msg");

  const inputs = {
    id: document.getElementById("scen-id"),
    title: document.getElementById("scen-title"),
    desc: document.getElementById("scen-desc"),
    cols: document.getElementById("scen-cols"),
    rows: document.getElementById("scen-rows"),
    turnLimit: document.getElementById("scen-turnlimit"),
    seeking: document.getElementById("scen-seeking"),
    manualHex: document.getElementById("manual-terrain-hex"),
    manualType: document.getElementById("manual-terrain-type"),
  };

  let shipCatalog = [
    { ship_id: "fed_ca_cadet", name: "Federation Heavy Cruiser (CA)" },
    { ship_id: "klingon_d7_cadet", name: "Klingon D7 Battlecruiser" },
  ];

  let paintMode = "PLANET"; // "PLANET" | "ASTEROID" | "ERASE" | "UNIT"
  let selectedUnitIdx = 0;
  let isDragging = false;
  let dragLastHex = null;

  let state = {
    schema_version: "1.0",
    scenario_id: "terrain_skirmish",
    title: "Planetary Skirmish",
    description: "Cruiser duel around planetary and asteroid terrain.",
    map_cols: 24,
    map_rows: 16,
    rules: {
      enable_seeking_weapons: true,
      turn_limit: null,
    },
    terrain: {
      "1208": "PLANET",
      "1007": "ASTEROID",
      "1109": "ASTEROID",
      "1307": "ASTEROID",
      "1409": "ASTEROID",
    },
    units: [
      {
        unit_id: "fed_1",
        ship_id: "fed_ca_cadet",
        owner: "FED",
        name: "USS Enterprise",
        color: "#38bdf8",
        hex: "0608",
        facing: "B",
        initial_speed: 0,
        initial_direction: "FORWARD",
      },
      {
        unit_id: "kli_1",
        ship_id: "klingon_d7_cadet",
        owner: "KLINGON",
        name: "IKV Devisor",
        color: "#f87171",
        hex: "1808",
        facing: "E",
        initial_speed: 0,
        initial_direction: "FORWARD",
      },
    ],
  };

  function createSvgEl(tag, attrs = {}) {
    const el = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, String(v)));
    return el;
  }

  function formatHex(col, row) {
    return `${String(col).padStart(2, "0")}${String(row).padStart(2, "0")}`;
  }

  function parseHex(code) {
    const clean = String(code || "").trim().padStart(4, "0");
    if (!/^\d{4}$/.test(clean)) return null;
    const col = Number(clean.slice(0, 2));
    const row = Number(clean.slice(2, 4));
    if (col < 1 || row < 1) return null;
    return { col, row, code: clean };
  }

  function inBounds(col, row) {
    return col >= 1 && col <= state.map_cols && row >= 1 && row <= state.map_rows;
  }

  function unitHexSet() {
    return new Set((state.units || []).map((u) => String(u.hex || "").trim().padStart(4, "0")));
  }

  function hexCenter(col, row) {
    const padX = HEX_R + 8;
    const padY = HEX_R + 8;
    const h = SQRT3 * HEX_R;
    const x = padX + (col - 1) * (1.5 * HEX_R);
    // SFB flat-top hex layout: even columns shifted down by half a hex height
    const y = padY + (row - 1) * h + (col % 2 === 0 ? h / 2 : 0);
    return { x, y };
  }

  function hexPolygonPoints(cx, cy, r) {
    const pts = [];
    for (let i = 0; i < 6; i++) {
      const ang = (Math.PI / 180) * (60 * i);
      pts.push(`${(cx + r * Math.cos(ang)).toFixed(1)},${(cy + r * Math.sin(ang)).toFixed(1)}`);
    }
    return pts.join(" ");
  }

  function setStatus(msg, isError = false) {
    statusMsg.className = isError ? "msg-err" : "msg-ok";
    statusMsg.textContent = msg;
  }

  function setHint(msg, isWarn = false) {
    mapHint.style.color = isWarn ? "var(--warn)" : "var(--muted)";
    mapHint.textContent = msg;
  }

  function pruneOutOfBoundsTerrain() {
    const next = {};
    Object.entries(state.terrain || {}).forEach(([rawCode, ttype]) => {
      const parsed = parseHex(rawCode);
      if (parsed && inBounds(parsed.col, parsed.row) && (ttype === "PLANET" || ttype === "ASTEROID")) {
        next[parsed.code] = ttype;
      }
    });
    state.terrain = next;
  }

  function sortedTerrainObject() {
    const out = {};
    Object.keys(state.terrain || {})
      .sort()
      .forEach((k) => {
        out[k] = state.terrain[k];
      });
    return out;
  }

  function readPayloadFromState() {
    const turnRaw = inputs.turnLimit.value.trim();
    const turnLimit = turnRaw === "" ? null : Math.max(1, Number(turnRaw));

    return {
      schema_version: "1.0",
      scenario_id: inputs.id.value.trim() || "custom_scenario",
      title: inputs.title.value.trim() || "Custom Scenario",
      description: inputs.desc.value.trim(),
      map_cols: Math.min(80, Math.max(6, Number(inputs.cols.value || 24))),
      map_rows: Math.min(80, Math.max(6, Number(inputs.rows.value || 16))),
      rules: {
        enable_seeking_weapons: Boolean(inputs.seeking.checked),
        turn_limit: turnLimit,
      },
      terrain: sortedTerrainObject(),
      units: (state.units || []).map((u) => {
        const entry = {
          unit_id: String(u.unit_id || "").trim(),
          ship_id: String(u.ship_id || shipCatalog[0].ship_id).trim(),
          owner: String(u.owner || "FED").trim(),
          color: String(u.color || "#38bdf8").trim(),
          hex: String(u.hex || "0608").trim().padStart(4, "0"),
          facing: String(u.facing || "A").toUpperCase(),
          initial_speed: Math.min(31, Math.max(0, Number(u.initial_speed || 0))),
          initial_direction: u.initial_direction === "REVERSE" ? "REVERSE" : "FORWARD",
        };
        if (u.name && String(u.name).trim()) entry.name = String(u.name).trim();
        return entry;
      }),
    };
  }

  function syncAll() {
    state.map_cols = Math.min(80, Math.max(6, Number(inputs.cols.value || 24)));
    state.map_rows = Math.min(80, Math.max(6, Number(inputs.rows.value || 16)));
    pruneOutOfBoundsTerrain();
    const payload = readPayloadFromState();
    jsonPreview.value = JSON.stringify(payload, null, 2);
    renderTerrainChips();
    renderMap();
  }

  function applyScenarioToForm(raw) {
    const scen = raw.scenario || raw;
    state = {
      schema_version: "1.0",
      scenario_id: scen.scenario_id || "custom_scenario",
      title: scen.title || "Custom Scenario",
      description: scen.description || "",
      map_cols: Number(scen.map_cols || 28),
      map_rows: Number(scen.map_rows || 18),
      rules: {
        enable_seeking_weapons: Boolean(scen.rules?.enable_seeking_weapons),
        turn_limit: scen.rules?.turn_limit ?? null,
      },
      terrain: { ...(scen.terrain || {}) },
      units: (scen.units || []).map((u) => ({
        unit_id: u.unit_id || "unit_1",
        ship_id: u.ship_id || shipCatalog[0].ship_id,
        owner: u.owner || "FED",
        name: u.name || "",
        color: u.color || "#38bdf8",
        hex: String(u.hex || "0608").padStart(4, "0"),
        facing: String(u.facing || "A").toUpperCase(),
        initial_speed: Number(u.initial_speed || 0),
        initial_direction: u.initial_direction || "FORWARD",
      })),
    };

    selectedUnitIdx = Math.min(selectedUnitIdx, Math.max(0, state.units.length - 1));
    inputs.id.value = state.scenario_id;
    inputs.title.value = state.title;
    inputs.desc.value = state.description;
    inputs.cols.value = state.map_cols;
    inputs.rows.value = state.map_rows;
    inputs.turnLimit.value = state.rules.turn_limit ?? "";
    inputs.seeking.checked = state.rules.enable_seeking_weapons;

    renderUnits();
    syncAll();
  }

  function applyHexClick(code, isDragAction = false) {
    const occupied = unitHexSet();

    if (paintMode === "UNIT") {
      if (isDragAction) return;
      const unit = state.units[selectedUnitIdx];
      if (!unit) {
        setHint("Select or add a unit first before placing on the map.", true);
        return;
      }
      if (state.terrain[code] === "PLANET") {
        setHint(`Hex ${code} contains a Planet (P2.1) — erase the planet before placing ${unit.unit_id}.`, true);
        return;
      }
      unit.hex = code;
      renderUnits();
      syncAll();
      setHint(`Moved ${unit.unit_id} to hex ${code}.`);
      return;
    }

    if (paintMode === "ERASE") {
      if (state.terrain[code]) {
        delete state.terrain[code];
        syncAll();
        setHint(`Cleared terrain at hex ${code}.`);
      }
      return;
    }

    if (paintMode === "PLANET") {
      if (occupied.has(code)) {
        setHint(`Hex ${code} is occupied by a starting unit — move the unit before placing a Planet.`, true);
        return;
      }
      if (!isDragAction && state.terrain[code] === "PLANET") {
        delete state.terrain[code];
        setHint(`Removed Planet at hex ${code}.`);
      } else {
        state.terrain[code] = "PLANET";
        setHint(`Placed PLANET at hex ${code}.`);
      }
      syncAll();
      return;
    }

    if (paintMode === "ASTEROID") {
      if (!isDragAction && state.terrain[code] === "ASTEROID") {
        delete state.terrain[code];
        setHint(`Removed Asteroid at hex ${code}.`);
      } else {
        state.terrain[code] = "ASTEROID";
        setHint(`Placed ASTEROID at hex ${code}.`);
      }
      syncAll();
    }
  }

  function renderMap() {
    const cols = state.map_cols;
    const rows = state.map_rows;
    const h = SQRT3 * HEX_R;
    const width = Math.ceil((cols - 1) * (1.5 * HEX_R) + 2 * HEX_R + 18);
    const height = Math.ceil(rows * h + h / 2 + 18);

    scenarioMap.setAttribute("viewBox", `0 0 ${width} ${height}`);
    scenarioMap.innerHTML = "";

    const gridG = createSvgEl("g");
    const unitG = createSvgEl("g");

    for (let col = 1; col <= cols; col++) {
      for (let row = 1; row <= rows; row++) {
        const code = formatHex(col, row);
        const { x, y } = hexCenter(col, row);

        const poly = createSvgEl("polygon", {
          points: hexPolygonPoints(x, y, HEX_R),
          class: "hex-cell",
          "data-hex": code,
        });

        poly.addEventListener("mousedown", (e) => {
          if (e.button !== 0) return;
          isDragging = true;
          dragLastHex = code;
          applyHexClick(code, false);
        });
        poly.addEventListener("mouseenter", () => {
          if (isDragging && dragLastHex !== code && paintMode !== "UNIT") {
            dragLastHex = code;
            applyHexClick(code, true);
          }
        });
        gridG.appendChild(poly);

        const tType = state.terrain[code];
        if (tType === "PLANET") {
          gridG.appendChild(createSvgEl("circle", {
            cx: x, cy: y, r: HEX_R * 0.56,
            fill: "var(--planet)", stroke: "var(--planet-edge)", "stroke-width": 1.6,
            "pointer-events": "none",
          }));
          const pLbl = createSvgEl("text", {
            x, y: y + 2.5, fill: "var(--text-strong)", "font-size": "6.5",
            "text-anchor": "middle", "font-weight": "bold", "pointer-events": "none",
          });
          pLbl.textContent = "PLANET";
          gridG.appendChild(pLbl);
        } else if (tType === "ASTEROID") {
          const offsets = [[-5, -3], [5, -2.5], [0, 4], [-5.5, 3], [5.5, 3]];
          offsets.forEach(([ox, oy], idx) => {
            gridG.appendChild(createSvgEl("circle", {
              cx: x + ox, cy: y + oy, r: idx === 2 ? 2.8 : 2.0,
              fill: "var(--asteroid)", stroke: "var(--asteroid-edge)", "stroke-width": 0.65,
              "pointer-events": "none",
            }));
          });
        }

        const lbl = createSvgEl("text", {
          x, y: y + HEX_R * 0.72, class: "hex-label",
        });
        lbl.textContent = code;
        gridG.appendChild(lbl);
      }
    }

    // Draw starting units on top of terrain
    (state.units || []).forEach((u, idx) => {
      const parsed = parseHex(u.hex);
      if (!parsed || !inBounds(parsed.col, parsed.row)) return;
      const { x, y } = hexCenter(parsed.col, parsed.row);
      const angle = FACING_ANGLES[u.facing] ?? -90;
      const isSelected = idx === selectedUnitIdx;

      const g = createSvgEl("g", {
        transform: `translate(${x.toFixed(1)}, ${y.toFixed(1)})`,
        "pointer-events": "none",
      });

      if (isSelected) {
        g.appendChild(createSvgEl("circle", {
          cx: 0, cy: 0, r: HEX_R * 0.68,
          fill: "none", stroke: "var(--highlight)", "stroke-width": 1.5, "stroke-dasharray": "3 2",
        }));
      }

      const shipPoly = createSvgEl("polygon", {
        points: "9,0 -6,-5 -3,0 -6,5",
        fill: u.color || "var(--accent)",
        stroke: "var(--bg-deep)",
        "stroke-width": 1,
        transform: `rotate(${angle})`,
      });
      g.appendChild(shipPoly);

      const tag = createSvgEl("text", {
        x: 0, y: -9, fill: "var(--text-strong)", "font-size": "7.5",
        "text-anchor": "middle", "font-weight": "bold",
      });
      tag.textContent = u.unit_id;
      g.appendChild(tag);

      unitG.appendChild(g);
    });

    scenarioMap.append(gridG, unitG);
  }

  function renderTerrainChips() {
    const entries = Object.entries(sortedTerrainObject());
    const planetCount = entries.filter(([, t]) => t === "PLANET").length;
    const asteroidCount = entries.filter(([, t]) => t === "ASTEROID").length;
    terrainCounts.textContent = `Planets: ${planetCount} · Asteroids: ${asteroidCount}`;

    terrainChips.innerHTML = "";
    if (!entries.length) {
      terrainChips.innerHTML = `<span style="font-size:11px;color:var(--muted);">Open space (no terrain hexes).</span>`;
      return;
    }

    entries.forEach(([code, ttype]) => {
      const chip = document.createElement("span");
      chip.className = `t-chip ${ttype.toLowerCase()}`;
      chip.innerHTML = `<span>${code} · ${ttype}</span>`;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.title = `Remove ${code}`;
      btn.textContent = "×";
      btn.addEventListener("click", () => {
        delete state.terrain[code];
        syncAll();
      });
      chip.appendChild(btn);
      terrainChips.appendChild(chip);
    });
  }

  function renderUnits() {
    unitsList.innerHTML = "";
    state.units.forEach((u, idx) => {
      const card = document.createElement("div");
      card.className = `unit-card${idx === selectedUnitIdx ? " selected" : ""}`;

      const row = document.createElement("div");
      row.className = "unit-grid";

      const selBtn = document.createElement("button");
      selBtn.type = "button";
      selBtn.className = `small ${idx === selectedUnitIdx ? "primary" : ""}`;
      selBtn.textContent = idx === selectedUnitIdx ? "Active" : "Select";
      selBtn.title = "Select unit for map click placement";
      selBtn.addEventListener("click", () => {
        selectedUnitIdx = idx;
        renderUnits();
        renderMap();
      });

      const idInp = document.createElement("input");
      idInp.type = "text";
      idInp.value = u.unit_id;
      idInp.placeholder = "unit_id";
      idInp.style.width = "82px";
      idInp.addEventListener("change", () => { u.unit_id = idInp.value.trim(); syncAll(); });

      const shipSel = document.createElement("select");
      shipSel.style.width = "145px";
      const idsInCatalog = new Set(shipCatalog.map((s) => s.ship_id));
      const options = [...shipCatalog];
      if (u.ship_id && !idsInCatalog.has(u.ship_id)) {
        options.unshift({ ship_id: u.ship_id, name: u.ship_id });
      }
      options.forEach((s) => {
        const opt = document.createElement("option");
        opt.value = s.ship_id;
        opt.textContent = s.name ? `${s.ship_id}` : s.ship_id;
        if (s.ship_id === u.ship_id) opt.selected = true;
        shipSel.appendChild(opt);
      });
      shipSel.addEventListener("change", () => { u.ship_id = shipSel.value; syncAll(); });

      const ownerInp = document.createElement("input");
      ownerInp.type = "text";
      ownerInp.value = u.owner;
      ownerInp.placeholder = "Owner";
      ownerInp.style.width = "76px";
      ownerInp.addEventListener("change", () => { u.owner = ownerInp.value.trim(); syncAll(); });

      const hexInp = document.createElement("input");
      hexInp.type = "text";
      hexInp.maxLength = 4;
      hexInp.value = u.hex;
      hexInp.placeholder = "Hex";
      hexInp.style.width = "54px";
      hexInp.addEventListener("change", () => {
        u.hex = hexInp.value.trim().padStart(4, "0");
        syncAll();
      });

      const faceSel = document.createElement("select");
      FACINGS.forEach((f) => {
        const opt = document.createElement("option");
        opt.value = f;
        opt.textContent = f;
        if (f === u.facing) opt.selected = true;
        faceSel.appendChild(opt);
      });
      faceSel.addEventListener("change", () => { u.facing = faceSel.value; syncAll(); });

      const spdInp = document.createElement("input");
      spdInp.type = "number";
      spdInp.min = "0";
      spdInp.max = "31";
      spdInp.value = u.initial_speed ?? 0;
      spdInp.title = "Initial Speed";
      spdInp.style.width = "52px";
      spdInp.addEventListener("change", () => { u.initial_speed = Number(spdInp.value || 0); syncAll(); });

      const colorInp = document.createElement("input");
      colorInp.type = "color";
      colorInp.value = /^#[0-9a-fA-F]{6}$/.test(u.color || "") ? u.color : "#38bdf8";
      colorInp.style.width = "32px";
      colorInp.style.padding = "1px";
      colorInp.addEventListener("change", () => { u.color = colorInp.value; syncAll(); });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "small danger-btn";
      delBtn.textContent = "Remove";
      delBtn.addEventListener("click", () => {
        state.units.splice(idx, 1);
        selectedUnitIdx = Math.max(0, Math.min(selectedUnitIdx, state.units.length - 1));
        renderUnits();
        syncAll();
      });

      row.append(selBtn, idInp, shipSel, ownerInp, hexInp, faceSel, spdInp, colorInp, delBtn);
      card.appendChild(row);
      unitsList.appendChild(card);
    });
  }

  // --- Terrain Presets (scaled to map_cols x map_rows) ---
  function placePlanetSafe(targetCol, targetRow, occupied, terrainMap) {
    const candidates = [
      [0, 0], [0, -1], [0, 1], [-1, 0], [1, 0], [-1, -1], [1, 1],
    ];
    for (const [dc, dr] of candidates) {
      const c = Math.min(state.map_cols, Math.max(1, targetCol + dc));
      const r = Math.min(state.map_rows, Math.max(1, targetRow + dr));
      const code = formatHex(c, r);
      if (!occupied.has(code) && !terrainMap[code]) {
        terrainMap[code] = "PLANET";
        return code;
      }
    }
    return null;
  }

  function applyPreset(name) {
    const cols = state.map_cols;
    const rows = state.map_rows;
    const midC = Math.ceil(cols / 2);
    const midR = Math.ceil(rows / 2);
    const occupied = unitHexSet();
    const next = {};

    if (name === "CENTER_PLANET") {
      placePlanetSafe(midC, midR, occupied, next);
      setHint("Applied Central Planet preset.");
    } else if (name === "TWIN_PLANETS") {
      placePlanetSafe(Math.max(2, Math.round(cols * 0.36)), Math.max(2, Math.round(rows * 0.36)), occupied, next);
      placePlanetSafe(Math.min(cols - 1, Math.round(cols * 0.64)), Math.min(rows - 1, Math.round(rows * 0.64)), occupied, next);
      setHint("Applied Twin Planets preset.");
    } else if (name === "ASTEROID_BELT") {
      for (let r = 2; r <= rows - 1; r++) {
        // Diagonal asteroid band across the center with navigable gaps
        const drift = Math.round((r - midR) * 0.45);
        const c1 = midC + drift;
        const c2 = c1 + (r % 2 === 0 ? 1 : -1);
        if (r % 4 !== 0 && inBounds(c1, r)) next[formatHex(c1, r)] = "ASTEROID";
        if (r % 3 !== 0 && inBounds(c2, r)) next[formatHex(c2, r)] = "ASTEROID";
      }
      setHint("Applied Asteroid Belt preset.");
    } else if (name === "PLANET_FIELD") {
      placePlanetSafe(midC, midR, occupied, next);
      const offsets = [
        [-3, -2], [-2, -2], [-2, 1], [-1, 2],
        [2, -2], [3, -1], [2, 2], [1, -3], [-3, 2], [3, 1],
      ];
      offsets.forEach(([dc, dr]) => {
        const c = midC + dc;
        const r = midR + dr;
        const code = formatHex(c, r);
        if (inBounds(c, r) && !next[code]) next[code] = "ASTEROID";
      });
      setHint("Applied Planet + Asteroid Field preset.");
    } else if (name === "CLEAR") {
      setHint("Cleared all terrain hexes.");
    }

    state.terrain = next;
    syncAll();
  }

  // --- API Integration ---
  async function loadCatalogs() {
    try {
      const shipRes = await fetch("/api/ships");
      if (shipRes.ok) {
        const data = await shipRes.json();
        const ships = Array.isArray(data) ? data : (data.ships || []);
        if (ships.length) shipCatalog = ships;
      }
    } catch {
      // Fall back to default ship list
    }

    try {
      const scenRes = await fetch("/api/scenarios");
      if (scenRes.ok) {
        const data = await scenRes.json();
        const list = Array.isArray(data) ? data : (data.scenarios || []);
        scenarioSelect.innerHTML = list
          .map((s) => `<option value="${s.scenario_id}">${s.title || s.scenario_id} (${s.scenario_id})</option>`)
          .join("");
      }
    } catch {
      // Ignore if offline
    }
  }

  async function loadSelectedScenario() {
    const id = scenarioSelect.value;
    if (!id) return;
    const res = await fetch(`/api/scenarios/${encodeURIComponent(id)}`);
    if (!res.ok) {
      setStatus(`Failed to load scenario ${id}.`, true);
      return;
    }
    applyScenarioToForm(await res.json());
    setStatus(`Loaded scenario ${id}.`);
  }

  async function validateCurrent() {
    let payload;
    try {
      payload = JSON.parse(jsonPreview.value);
    } catch (err) {
      setStatus(`Invalid JSON: ${err.message}`, true);
      return null;
    }

    try {
      const res = await fetch("/api/scenarios/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.status === 404) {
        setStatus("JSON parsed cleanly (no /api/scenarios/validate endpoint; server validates on Save).");
        return payload;
      }
      const data = await res.json();
      if (!res.ok || data.valid === false) {
        setStatus(`Validation failed: ${JSON.stringify(data.detail || data.errors || data)}`, true);
        return null;
      }
      setStatus("Scenario valid (including P2.0 terrain bounds).");
      return payload;
    } catch (err) {
      setStatus(`Validation request failed: ${err.message}`, true);
      return null;
    }
  }

  async function saveCurrent() {
    const payload = await validateCurrent();
    if (!payload) return;
    const res = await fetch("/api/scenarios", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      setStatus(`Save failed: ${JSON.stringify(data.detail || data)}`, true);
      return;
    }
    setStatus(`Saved ${payload.scenario_id} to data/scenarios/.`);
    await loadCatalogs();
  }

  // --- Event Wiring ---
  window.addEventListener("mouseup", () => {
    isDragging = false;
    dragLastHex = null;
  });

  document.querySelectorAll("#paint-modes .mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      paintMode = btn.dataset.mode;
      document.querySelectorAll("#paint-modes .mode-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const hints = {
        PLANET: "Click any empty hex to toggle a PLANET (impassable, blocks LoF).",
        ASTEROID: "Click or drag across hexes to paint ASTEROID terrain (P2.2 hazard, +1 fire shift).",
        ERASE: "Click or drag across hexes to erase terrain.",
        UNIT: "Click any non-planet hex to move the currently Active unit.",
      };
      setHint(hints[paintMode] || "");
    });
  });

  document.getElementById("preset-center-planet").addEventListener("click", () => applyPreset("CENTER_PLANET"));
  document.getElementById("preset-twin-planets").addEventListener("click", () => applyPreset("TWIN_PLANETS"));
  document.getElementById("preset-asteroid-belt").addEventListener("click", () => applyPreset("ASTEROID_BELT"));
  document.getElementById("preset-planet-field").addEventListener("click", () => applyPreset("PLANET_FIELD"));
  document.getElementById("preset-clear-terrain").addEventListener("click", () => applyPreset("CLEAR"));

  document.getElementById("btn-add-terrain").addEventListener("click", () => {
    const parsed = parseHex(inputs.manualHex.value);
    if (!parsed || !inBounds(parsed.col, parsed.row)) {
      setStatus(`Hex must be 4 digits within ${state.map_cols}x${state.map_rows} (e.g. 1208).`, true);
      return;
    }
    const ttype = inputs.manualType.value;
    if (ttype === "PLANET" && unitHexSet().has(parsed.code)) {
      setStatus(`Cannot place PLANET on occupied unit hex ${parsed.code}.`, true);
      return;
    }
    state.terrain[parsed.code] = ttype;
    inputs.manualHex.value = "";
    syncAll();
    setStatus(`Set ${parsed.code} to ${ttype}.`);
  });

  [inputs.id, inputs.title, inputs.desc, inputs.cols, inputs.rows, inputs.turnLimit, inputs.seeking].forEach((el) => {
    el.addEventListener("change", syncAll);
  });

  document.getElementById("btn-add-unit").addEventListener("click", () => {
    const n = state.units.length + 1;
    state.units.push({
      unit_id: `unit_${n}`,
      ship_id: shipCatalog[0]?.ship_id || "fed_ca_cadet",
      owner: n % 2 === 1 ? "FED" : "KLINGON",
      color: n % 2 === 1 ? "#38bdf8" : "#f87171",
      hex: formatHex(Math.min(state.map_cols, 4 + n * 2), Math.ceil(state.map_rows / 2)),
      facing: n % 2 === 1 ? "B" : "E",
      initial_speed: 0,
      initial_direction: "FORWARD",
    });
    selectedUnitIdx = state.units.length - 1;
    renderUnits();
    syncAll();
  });

  document.getElementById("btn-load-scen").addEventListener("click", loadSelectedScenario);
  document.getElementById("btn-new-scen").addEventListener("click", () => {
    applyScenarioToForm({
      schema_version: "1.0",
      scenario_id: `skirmish_${Date.now().toString().slice(-4)}`,
      title: "New Terrain Skirmish",
      description: "",
      map_cols: 24,
      map_rows: 16,
      rules: { enable_seeking_weapons: true, turn_limit: null },
      terrain: {},
      units: [
        { unit_id: "fed_1", ship_id: shipCatalog[0]?.ship_id || "fed_ca_cadet", owner: "FED", color: "#38bdf8", hex: "0608", facing: "B" },
        { unit_id: "kli_1", ship_id: shipCatalog[1]?.ship_id || "klingon_d7_cadet", owner: "KLINGON", color: "#f87171", hex: "1808", facing: "E" },
      ],
    });
    setStatus("Initialized new scenario.");
  });

  document.getElementById("btn-apply-json").addEventListener("click", () => {
    try {
      const parsed = JSON.parse(jsonPreview.value);
      applyScenarioToForm(parsed);
      setStatus("Applied JSON edits to map and form.");
    } catch (err) {
      setStatus(`Invalid JSON: ${err.message}`, true);
    }
  });

  document.getElementById("btn-validate").addEventListener("click", validateCurrent);
  document.getElementById("btn-save").addEventListener("click", saveCurrent);

  loadCatalogs().then(() => {
    applyScenarioToForm(state);
  });
})();