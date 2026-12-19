() => {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const HEX_R = 20;
  const SQRT3 = Math.sqrt(3);
  const FACING_ANGLES = { A: -90, B: -30, C: 30, D: 90, E: 150, F: -150 };
  const PLASMA_TYPES = new Set(["PLASMA_F", "PLASMA_G", "PLASMA_S", "PLASMA_R"]);
  const HEAVY_TYPES = new Set(["PHOTON", "DISRUPTOR", "PLASMA_F", "PLASMA_G", "PLASMA_S", "PLASMA_R"]);
  const ADD_TARGETS = new Set(["DRONE", "SHUTTLE_SUICIDE", "SHUTTLE_ADMIN", "SCATTER_PACK"]);

  // --- DOM Elements ---
  const hexMap = document.getElementById("hex-map");
  const connDot = document.getElementById("conn-dot");
  const matchTitle = document.getElementById("match-title");
  const roleSelect = document.getElementById("role-select");
  const activeUnitSelect = document.getElementById("active-unit-select");
  const turnInfo = document.getElementById("turn-info");

  // Lobby
  const lobbyPanel = document.getElementById("lobby-panel");
  const lobbyMatchSelect = document.getElementById("lobby-match-select");
  const lobbyNewId = document.getElementById("lobby-new-id");
  const lobbyScenSelect = document.getElementById("lobby-scen-select");
  const lobbyMsg = document.getElementById("lobby-msg");

  // Phase Cards
  const eafCard = document.getElementById("eaf-card");
  const eafBudget = document.getElementById("eaf-budget");
  const eafHeavyWeapons = document.getElementById("eaf-heavy-weapons");
  const eafStatus = document.getElementById("eaf-status");
  const eafCloakRow = document.getElementById("eaf-cloak-row");
  const eafCloakLabel = document.getElementById("eaf-cloak-label");
  const eafCloak = document.getElementById("eaf-cloak");
  const eafTrcLabel = document.getElementById("eaf-trc-label");
  const eafDcLabel = document.getElementById("eaf-dc-label");

  const moveCard = document.getElementById("move-card");
  const moveMeta = document.getElementById("move-meta");
  const hetFacing = document.getElementById("het-facing");

  const activityCard = document.getElementById("activity-card");
  const rackList = document.getElementById("rack-list");
  const activityStatus = document.getElementById("activity-status");

  const fireCard = document.getElementById("fire-card");
  const weaponList = document.getElementById("weapon-list");
  const autopassRange = document.getElementById("autopass-range");
  const barrierStatus = document.getElementById("barrier-status");

  // Tactical Controls
  const tacticalCard = document.getElementById("tactical-card");
  const reserveReadout = document.getElementById("reserve-readout");
  const btnEmDecel = document.getElementById("btn-em-decel");
  const btnErratic = document.getElementById("btn-erratic");
  const btnDecloak = document.getElementById("btn-decloak");
  const midturnSpeedInput = document.getElementById("midturn-speed-input");
  const btnChangeSpeed = document.getElementById("btn-change-speed");

  const tractorStatus = document.getElementById("tractor-status");
  const tractorLockRow = document.getElementById("tractor-lock-row");
  const tractorTargetSelect = document.getElementById("tractor-target-select");
  const tractorPowerInput = document.getElementById("tractor-power-input");
  const tractorReleaseRow = document.getElementById("tractor-release-row");
  const tractorBreakRow = document.getElementById("tractor-break-row");
  const tractorBreakPower = document.getElementById("tractor-break-power");

  const shuttleStatus = document.getElementById("shuttle-status");
  const shuttleLaunchRow = document.getElementById("shuttle-launch-row");
  const shuttleTypeSelect = document.getElementById("shuttle-type-select");
  const shuttleTargetSelect = document.getElementById("shuttle-target-select");
  const weaselCancelRow = document.getElementById("weasel-cancel-row");

  const transporterStatus = document.getElementById("transporter-status");
  const hnrTargetSelect = document.getElementById("hnr-target-select");
  const hnrSystemSelect = document.getElementById("hnr-system-select");
  const tbombHexInput = document.getElementById("tbomb-hex-input");

  const labStatus = document.getElementById("lab-status");
  const labTargetSelect = document.getElementById("lab-target-select");

  const shieldToggles = document.getElementById("shield-toggles");
  const repairSection = document.getElementById("repair-section");
  const repairTargetSelect = document.getElementById("repair-target-select");

  // SSD, Shot Preview & Log
  const ssdUnitSelect = document.getElementById("ssd-unit-select");
  const ssdSvg = document.getElementById("ssd-svg");
  const arcSelect = document.getElementById("arc-select");
  const shotReadout = document.getElementById("shot-readout");
  const eventLog = document.getElementById("event-log");

  // --- Client State ---
  const urlParams = new URLSearchParams(window.location.search);
  let matchId = urlParams.get("match_id") || "cadet-01";
  let currentRole = (urlParams.get("role") || "FED").toUpperCase();
  let activeUnitId = null;
  let ssdUnitId = null;
  let selectedTargetId = null;

  let ws = null;
  let reconnectTimer = null;
  let latestState = null;
  let fullLogEvents = null;
  let logFilter = "ALL";

  let lofHexes = new Set();
  let lofBlockedByPlanet = false;
  let lofAsteroidHexes = new Set();

  // Pan & Zoom State
  let viewBox = { x: 0, y: 0, w: 1100, h: 720 };
  let mapInitialized = false;
  let isPanning = false;
  let panStart = { x: 0, y: 0, vx: 0, vy: 0 };

  // --- SVG & Geometry Helpers ---
  function createSvgEl(tag, attrs = {}) {
    const el = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, String(v)));
    return el;
  }

  function formatHex(col, row) {
    return `${String(col).padStart(2, "0")}${String(row).padStart(2, "0")}`;
  }

  function hexCenter(col, row) {
    const padX = HEX_R + 12;
    const padY = HEX_R + 12;
    const h = SQRT3 * HEX_R;
    const x = padX + (col - 1) * (1.5 * HEX_R);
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

  function hexDistance(aCol, aRow, bCol, bRow) {
    // SFB even-column-down odd-q offset -> cube coordinates
    const toCube = (col, row) => {
      const q = col;
      const r = row - Math.floor(col / 2);
      return { q, r, s: -q - r };
    };
    const a = toCube(aCol, aRow);
    const b = toCube(bCol, bRow);
    return Math.max(Math.abs(a.q - b.q), Math.abs(a.r - b.r), Math.abs(a.s - b.s));
  }

  function getMyUnits() {
    if (!latestState) return [];
    return (latestState.units || []).filter((u) => u.owner === currentRole && !u.destroyed && !u.disengaged);
  }

  function getActiveUnit() {
    const mine = getMyUnits();
    if (!mine.length) return null;
    const found = mine.find((u) => u.unit_id === activeUnitId);
    if (found) return found;
    activeUnitId = mine[0].unit_id;
    return mine[0];
  }

  function getEnemyUnits() {
    if (!latestState) return [];
    return (latestState.units || []).filter((u) => u.owner !== currentRole && !u.destroyed && !u.disengaged);
  }

  function getActiveSeeking() {
    if (!latestState) return [];
    return (latestState.seeking_weapons || []).filter((d) => !d.destroyed);
  }

  function sendWs(payload) {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      showError("WebSocket is not connected.");
      return false;
    }
    ws.send(JSON.stringify(payload));
    return true;
  }

  function showError(msg) {
    eafStatus.textContent = msg;
    if (latestState?.phase === "6D_DIRECT_FIRE") {
      barrierStatus.style.color = "var(--danger)";
      barrierStatus.textContent = msg;
    } else if (latestState?.phase === "6B_IMPULSE_ACTIVITY") {
      activityStatus.style.color = "var(--danger)";
      activityStatus.textContent = msg;
    } else {
      shotReadout.innerHTML = `<span style="color:var(--danger);">${escapeHtml(msg)}</span>`;
    }
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // --- Offer Draw / End Game button ---

  const endGameBtn = document.getElementById("btn-end-game");
if (endGameBtn) {
  endGameBtn.addEventListener("click", () => {
    if (!latestState || latestState.phase === "GAME_OVER") return;
    const proposals = latestState.end_game_proposals || [];
    const iProposed = proposals.includes(currentRole);
    sendMessage({
      type: "END_GAME_PROPOSAL",
      action: iProposed ? "CANCEL" : "PROPOSE",
    });
  });
}

  // --- P2.0 Terrain Tooltips, Legend & Shot Preview Helpers ---
  const TERRAIN_INFO = {
    PLANET: {
      title: "PLANET (P2.1)",
      accent: "#93c5fd",
      summary: "Impassable terrain — blocks movement and Line of Fire.",
      detail: "Ships cannot voluntarily enter; trapped ships with no escape suffer planetary impact.",
    },
    ASTEROID: {
      title: "ASTEROID HEX (P2.2)",
      accent: "#d6d3d1",
      summary: "Hazard on entry: 1d6 (5–6 = 4 dmg to S#1 / drones / plasma / shuttles).",
      detail: "Obscuration: +1 die-roll shift on direct fire into or through this hex.",
    },
  };

  let terrainTooltipEl = null;
  let terrainLegendEl = null;

  function ensureTerrainHud() {
    const container = document.getElementById("map-container");
    if (!container) return;

    if (!terrainTooltipEl) {
      terrainTooltipEl = document.createElement("div");
      terrainTooltipEl.id = "terrain-tooltip";
      Object.assign(terrainTooltipEl.style, {
        position: "absolute",
        display: "none",
        pointerEvents: "none",
        zIndex: "25",
        maxWidth: "270px",
        padding: "7px 9px",
        borderRadius: "6px",
        background: "rgba(15, 23, 42, 0.96)",
        border: "1px solid #334155",
        boxShadow: "0 6px 18px rgba(0, 0, 0, 0.55)",
        color: "#e2e8f0",
        fontSize: "11px",
        lineHeight: "1.4",
      });
      container.appendChild(terrainTooltipEl);
    }

    if (!terrainLegendEl) {
      terrainLegendEl = document.createElement("div");
      terrainLegendEl.id = "terrain-legend";
      Object.assign(terrainLegendEl.style, {
        position: "absolute",
        left: "12px",
        bottom: "12px",
        zIndex: "20",
        display: "none",
        padding: "8px 10px",
        borderRadius: "6px",
        background: "rgba(15, 23, 42, 0.9)",
        border: "1px solid #1e293b",
        boxShadow: "0 4px 14px rgba(0, 0, 0, 0.45)",
        color: "#e2e8f0",
        fontSize: "10px",
        lineHeight: "1.45",
        pointerEvents: "none",
      });
      container.appendChild(terrainLegendEl);
    }
  }

  function positionTerrainTooltip(evt) {
    if (!terrainTooltipEl) return;
    const container = document.getElementById("map-container");
    if (!container) return;

    const rect = container.getBoundingClientRect();
    const offsetX = 14;
    const offsetY = 14;
    let left = evt.clientX - rect.left + offsetX;
    let top = evt.clientY - rect.top + offsetY;

    const tipW = terrainTooltipEl.offsetWidth || 250;
    const tipH = terrainTooltipEl.offsetHeight || 72;
    if (left + tipW > rect.width - 8) left = Math.max(8, evt.clientX - rect.left - tipW - offsetX);
    if (top + tipH > rect.height - 8) top = Math.max(8, evt.clientY - rect.top - tipH - offsetY);

    terrainTooltipEl.style.left = `${left}px`;
    terrainTooltipEl.style.top = `${top}px`;
  }

  function showTerrainTooltip(code, tType, evt) {
    ensureTerrainHud();
    const info = TERRAIN_INFO[tType];
    if (!info || !terrainTooltipEl) return;

    terrainTooltipEl.innerHTML =
      `<div style="font-weight:bold;color:${info.accent};margin-bottom:3px;">Hex ${code} · ${info.title}</div>` +
      `<div>${info.summary}</div>` +
      `<div style="color:#94a3b8;margin-top:2px;font-size:10px;">${info.detail}</div>`;
    terrainTooltipEl.style.display = "block";
    positionTerrainTooltip(evt);
  }

  function hideTerrainTooltip() {
    if (terrainTooltipEl) terrainTooltipEl.style.display = "none";
  }

  function updateTerrainLegend(terrainMap) {
    ensureTerrainHud();
    if (!terrainLegendEl) return;

    const entries = Object.values(terrainMap || {});
    const planetCount = entries.filter((t) => t === "PLANET").length;
    const asteroidCount = entries.filter((t) => t === "ASTEROID").length;

    if (planetCount === 0 && asteroidCount === 0) {
      terrainLegendEl.style.display = "none";
      return;
    }

    const rows = [];
    if (planetCount > 0) {
      rows.push(
        `<div style="display:flex;align-items:center;gap:7px;margin-top:4px;">` +
          `<svg width="18" height="18" viewBox="0 0 18 18" style="flex:0 0 auto;">` +
            `<circle cx="9" cy="9" r="7" fill="#1d4ed8" stroke="#93c5fd" stroke-width="1.5" />` +
          `</svg>` +
          `<span><strong style="color:#93c5fd;">Planet (${planetCount})</strong> · Blocks move &amp; LoF (P2.1)</span>` +
        `</div>`
      );
    }
    if (asteroidCount > 0) {
      rows.push(
        `<div style="display:flex;align-items:center;gap:7px;margin-top:4px;">` +
          `<svg width="18" height="18" viewBox="0 0 18 18" style="flex:0 0 auto;">` +
            `<circle cx="5" cy="6" r="2.1" fill="#78716c" stroke="#d6d3d1" stroke-width="0.6" />` +
            `<circle cx="13" cy="6.5" r="2.1" fill="#78716c" stroke="#d6d3d1" stroke-width="0.6" />` +
            `<circle cx="9" cy="12" r="2.8" fill="#78716c" stroke="#d6d3d1" stroke-width="0.6" />` +
          `</svg>` +
          `<span><strong style="color:#d6d3d1;">Asteroid (${asteroidCount})</strong> · d6 5–6: 4dmg · +1 shift (P2.2)</span>` +
        `</div>`
      );
    }

    terrainLegendEl.innerHTML =
      `<div style="font-size:9px;text-transform:uppercase;letter-spacing:0.08em;color:#38bdf8;font-weight:bold;">Map Terrain (P2.0)</div>` +
      rows.join("");
    terrainLegendEl.style.display = "block";
  }

  function clearShotPreview() {
    lofHexes.clear();
    lofBlockedByPlanet = false;
    lofAsteroidHexes.clear();
  }

  function renderShotPreview(msg) {
    if (!shotReadout) return;

    const lofList = Array.isArray(msg.lof_hexes) ? msg.lof_hexes : [];
    const terrain = latestState?.terrain || {};

    const planetHexes = [...new Set(lofList.filter((h) => terrain[h] === "PLANET"))];
    const asteroidHexes = [...new Set(lofList.filter((h) => terrain[h] === "ASTEROID"))];

    const blocked = Boolean(msg.blocked_by_planet) || planetHexes.length > 0;
    const totalShift = Number(msg.ew_shift || 0);
    const asteroidShift =
      typeof msg.asteroid_shift === "number"
        ? msg.asteroid_shift
        : (asteroidHexes.length > 0 ? Math.min(totalShift || 1, asteroidHexes.length) : 0);
    const otherShift = Math.max(0, totalShift - asteroidShift);

    lofBlockedByPlanet = blocked;
    lofAsteroidHexes = new Set(asteroidHexes);

    const banners = [];
    if (blocked) {
      const hexNote = planetHexes.length ? ` (${planetHexes.join(", ")})` : "";
      banners.push(
        `<div style="margin-bottom:5px;padding:4px 6px;border-radius:4px;` +
        `background:rgba(127,29,29,0.55);border:1px solid #f87171;color:#fecaca;font-weight:bold;">` +
        `BLOCKED BY PLANET (P2.1)${hexNote} — Direct fire illegal` +
        `</div>`
      );
    }

    if (asteroidShift > 0) {
      const hexNote = asteroidHexes.length ? ` via ${asteroidHexes.join(", ")}` : "";
      banners.push(
        `<div style="margin-bottom:5px;padding:4px 6px;border-radius:4px;` +
        `background:rgba(120,53,15,0.45);border:1px solid #fbbf24;color:#fef3c7;">` +
        `<strong>+${asteroidShift} Asteroid Shift (P2.2)</strong>${hexNote}` +
        `</div>`
      );
    }

    const rangeText =
      msg.effective_range != null && msg.effective_range !== msg.range
        ? `R${msg.range} (Eff R${msg.effective_range}${msg.target_cloaked ? " Cloak" : ""})`
        : `R${msg.range}`;

    const arcBadge = msg.in_arc
      ? `<span style="color:#34d399;font-weight:bold;">IN ${escapeHtml(msg.arc)} ARC</span>`
      : `<span style="color:#f87171;font-weight:bold;">OUT OF ${escapeHtml(msg.arc)} ARC</span>`;

    const shieldText =
      msg.shield_hit != null
        ? `S#${msg.shield_hit} (${escapeHtml(msg.shield_rule || "D3.0")})`
        : escapeHtml(msg.shield_rule || "No Shields");

    const shiftParts = [];
    if (otherShift > 0) shiftParts.push(`EW/Erratic +${otherShift}`);
    if (asteroidShift > 0) shiftParts.push(`Asteroid +${asteroidShift}`);
    const shiftLine =
      totalShift > 0
        ? `<div>Total Shift: <strong style="color:#fbbf24;">+${totalShift}</strong> (${shiftParts.join(", ")})</div>`
        : `<div>Total Shift: <span style="color:#94a3b8;">0</span></div>`;

    shotReadout.innerHTML =
      banners.join("") +
      `<div><strong>${rangeText}</strong> · ${arcBadge}</div>` +
      `<div>Shield: <strong>${shieldText}</strong></div>` +
      shiftLine;
  }

  // --- Map Rendering ---
  function applyViewBox() {
    hexMap.setAttribute("viewBox", `${viewBox.x} ${viewBox.y} ${viewBox.w} ${viewBox.h}`);
  }

  function renderMap() {
    if (!latestState) return;
    hideTerrainTooltip();
    updateTerrainLegend(latestState.terrain);

    const cols = latestState.map?.cols || 28;
    const rows = latestState.map?.rows || 18;
    const h = SQRT3 * HEX_R;
    const totalW = Math.ceil((cols - 1) * (1.5 * HEX_R) + 2 * HEX_R + 28);
    const totalH = Math.ceil(rows * h + h / 2 + 28);

    if (!mapInitialized) {
      viewBox = { x: 0, y: 0, w: totalW, h: totalH };
      mapInitialized = true;
    }
    applyViewBox();
    hexMap.innerHTML = "";

    const gridG = createSvgEl("g");
    const beamG = createSvgEl("g");
    const seekerG = createSvgEl("g");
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

        if (lofHexes.has(code)) {
          poly.classList.add("lof");
          if (lofBlockedByPlanet) {
            poly.style.fill = "rgba(248, 113, 113, 0.30)";
            poly.style.stroke = "#f87171";
          } else if (lofAsteroidHexes.has(code)) {
            poly.style.fill = "rgba(251, 191, 36, 0.32)";
            poly.style.stroke = "#fbbf24";
          }
        }

        poly.addEventListener("click", () => {
          if (tbombHexInput) tbombHexInput.value = code;
        });

        gridG.appendChild(poly);

        const tType = latestState.terrain?.[code];
        if (tType === "PLANET") {
          gridG.appendChild(createSvgEl("circle", {
            cx: x, cy: y, r: HEX_R * 0.56,
            fill: "#1d4ed8", stroke: "#93c5fd", "stroke-width": 1.6,
            "pointer-events": "none",
          }));
          const pLbl = createSvgEl("text", {
            x, y: y + 3, fill: "#eff6ff", "font-size": "7.5",
            "text-anchor": "middle", "font-weight": "bold", "pointer-events": "none",
          });
          pLbl.textContent = "PLANET";
          gridG.appendChild(pLbl);
        } else if (tType === "ASTEROID") {
          const offsets = [[-6, -4], [6, -3], [0, 5], [-7, 4], [7, 4]];
          offsets.forEach(([ox, oy], idx) => {
            gridG.appendChild(createSvgEl("circle", {
              cx: x + ox, cy: y + oy, r: idx === 2 ? 3.2 : 2.3,
              fill: "#78716c", stroke: "#d6d3d1", "stroke-width": 0.7,
              "pointer-events": "none",
            }));
          });
        }

        if (tType && TERRAIN_INFO[tType]) {
          poly.addEventListener("mouseenter", (evt) => showTerrainTooltip(code, tType, evt));
          poly.addEventListener("mousemove", positionTerrainTooltip);
          poly.addEventListener("mouseleave", hideTerrainTooltip);
        }

        const lbl = createSvgEl("text", {
          x, y: y + HEX_R * 0.72, class: "hex-label",
        });
        lbl.textContent = code;
        gridG.appendChild(lbl);
      }
    }

    // Lookup map for tractor beam lines
    const allPosById = {};
    (latestState.units || []).forEach((u) => {
      if (!u.destroyed && !u.disengaged) allPosById[u.unit_id] = hexCenter(u.col, u.row);
    });
    getActiveSeeking().forEach((d) => {
      allPosById[d.unit_id] = hexCenter(d.col, d.row);
    });

    // Draw Tractor Beams (G7.0)
    (latestState.units || []).forEach((u) => {
      if (u.destroyed || u.disengaged || !u.tractor_target_id) return;
      const from = allPosById[u.unit_id];
      const to = allPosById[u.tractor_target_id];
      if (!from || !to) return;
      beamG.appendChild(createSvgEl("line", {
        x1: from.x, y1: from.y, x2: to.x, y2: to.y,
        stroke: "#38bdf8", "stroke-width": 2, "stroke-dasharray": "4 3", opacity: 0.85,
      }));
    });

    // Group counters per hex to offset overlapping icons slightly
    const hexCounts = {};
    const nextOffset = (code) => {
      const idx = hexCounts[code] || 0;
      hexCounts[code] = idx + 1;
      if (idx === 0) return { dx: 0, dy: 0 };
      const ang = (idx * 2.1);
      return { dx: Math.cos(ang) * 7, dy: Math.sin(ang) * 7 };
    };

    // Draw Seeking Weapons, Shuttles & T-Bombs
    getActiveSeeking().forEach((d) => {
      const base = hexCenter(d.col, d.row);
      const { dx, dy } = nextOffset(d.hex);
      const x = base.x + dx;
      const y = base.y + dy;
      const angle = FACING_ANGLES[d.facing] ?? -90;

      const g = createSvgEl("g", {
        transform: `translate(${x.toFixed(1)}, ${y.toFixed(1)})`,
        style: "cursor:pointer;",
      });

      if (d.unit_id === selectedTargetId) {
        g.appendChild(createSvgEl("circle", {
          cx: 0, cy: 0, r: 10, fill: "none", stroke: "#facc15", "stroke-width": 1.4,
        }));
      }

      if (d.weapon_type === "TBOMB") {
        g.appendChild(createSvgEl("polygon", {
          points: "0,-6 6,0 0,6 -6,0",
          fill: "#fbbf24", stroke: "#78350f", "stroke-width": 1.2,
        }));
      } else if (d.weapon_type === "WILD_WEASEL") {
        g.appendChild(createSvgEl("circle", {
          cx: 0, cy: 0, r: 5.5, fill: "#c084fc", stroke: "#f3e8ff", "stroke-width": 1.1,
        }));
      } else if (PLASMA_TYPES.has(d.weapon_type)) {
        g.appendChild(createSvgEl("circle", {
          cx: 0, cy: 0, r: 6.2,
          fill: d.is_pseudo ? "#94a3b8" : "#f97316",
          stroke: "#fef3c7", "stroke-width": 1.2,
          "stroke-dasharray": d.is_pseudo ? "2 2" : "",
        }));
      } else {
        g.appendChild(createSvgEl("polygon", {
          points: "7,0 -5,-4 -2,0 -5,4",
          fill: d.color || "#fbbf24",
          stroke: "#0f172a", "stroke-width": 0.9,
          transform: `rotate(${angle})`,
        }));
      }

      const tag = createSvgEl("text", {
        x: 0, y: -8, fill: "#fef3c7", "font-size": "7",
        "text-anchor": "middle", "pointer-events": "none",
      });
      const shortLbl =
        d.weapon_type === "TBOMB" ? "TB"
        : d.weapon_type === "WILD_WEASEL" ? "WW"
        : d.weapon_type === "SCATTER_PACK" ? "SP"
        : PLASMA_TYPES.has(d.weapon_type) ? `${d.weapon_type.replace("PLASMA_", "P-")}${d.is_pseudo ? "?" : ""}`
        : d.name.split(" ").pop();
      tag.textContent = shortLbl;
      g.appendChild(tag);

      g.addEventListener("click", (evt) => {
        evt.stopPropagation();
        selectedTargetId = d.unit_id;
        requestShotPreview(d.unit_id);
        renderMap();
      });

      seekerG.appendChild(g);
    });

    // Draw Ships
    (latestState.units || []).forEach((u) => {
      if (u.destroyed || u.disengaged) return;
      const base = hexCenter(u.col, u.row);
      const { dx, dy } = nextOffset(u.hex);
      const x = base.x + dx;
      const y = base.y + dy;
      const angle = FACING_ANGLES[u.facing] ?? -90;
      const isActiveMover = (latestState.active_movers || []).includes(u.unit_id);
      const isSelected = u.unit_id === selectedTargetId;
      const isMineActive = u.unit_id === activeUnitId;

      const g = createSvgEl("g", {
        transform: `translate(${x.toFixed(1)}, ${y.toFixed(1)})`,
        opacity: u.cloaked ? 0.45 : 1,
        style: "cursor:pointer;",
      });

      if (isActiveMover) {
        g.appendChild(createSvgEl("circle", {
          cx: 0, cy: 0, r: 14, fill: "none",
          stroke: "#34d399", "stroke-width": 1.8, "stroke-dasharray": "4 2",
        }));
      }
      if (isSelected) {
        g.appendChild(createSvgEl("circle", {
          cx: 0, cy: 0, r: 16, fill: "none", stroke: "#facc15", "stroke-width": 1.6,
        }));
      } else if (isMineActive) {
        g.appendChild(createSvgEl("circle", {
          cx: 0, cy: 0, r: 15.5, fill: "none", stroke: "#38bdf8", "stroke-width": 1.2, opacity: 0.75,
        }));
      }

      g.appendChild(createSvgEl("polygon", {
        points: "11,0 -7,-6 -4,0 -7,6",
        fill: u.color || "#38bdf8",
        stroke: u.erratic_maneuvers ? "#fbbf24" : "#0f172a",
        "stroke-width": u.erratic_maneuvers ? 1.8 : 1.1,
        transform: `rotate(${angle})`,
      }));

      const lbl = createSvgEl("text", {
        x: 0, y: -11, fill: "#f8fafc", "font-size": "8",
        "text-anchor": "middle", "font-weight": "bold", "pointer-events": "none",
      });
      lbl.textContent = `${u.unit_id} (S${u.speed})`;
      g.appendChild(lbl);

      g.addEventListener("click", (evt) => {
        evt.stopPropagation();
        ssdUnitId = u.unit_id;
        if (ssdUnitSelect) ssdUnitSelect.value = u.unit_id;
        renderSSD();

        if (u.owner === currentRole) {
          activeUnitId = u.unit_id;
          if (activeUnitSelect) activeUnitSelect.value = u.unit_id;
          renderAllPanels();
        } else {
          selectedTargetId = u.unit_id;
          requestShotPreview(u.unit_id);
          renderMap();
        }
      });

      unitG.appendChild(g);
    });

    hexMap.append(gridG, beamG, seekerG, unitG);
  }

  // --- Pan & Zoom Handlers ---
  hexMap.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    hideTerrainTooltip();
    isPanning = true;
    panStart = { x: e.clientX, y: e.clientY, vx: viewBox.x, vy: viewBox.y };
  });

  window.addEventListener("mousemove", (e) => {
    if (!isPanning) return;
    const rect = hexMap.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const scaleX = viewBox.w / rect.width;
    const scaleY = viewBox.h / rect.height;
    viewBox.x = panStart.vx - (e.clientX - panStart.x) * scaleX;
    viewBox.y = panStart.vy - (e.clientY - panStart.y) * scaleY;
    applyViewBox();
  });

  window.addEventListener("mouseup", () => {
    isPanning = false;
  });

  hexMap.addEventListener("wheel", (e) => {
    e.preventDefault();
    hideTerrainTooltip();
    const factor = e.deltaY > 0 ? 1.1 : 0.9;
    const rect = hexMap.getBoundingClientRect();
    const mx = ((e.clientX - rect.left) / rect.width) * viewBox.w + viewBox.x;
    const my = ((e.clientY - rect.top) / rect.height) * viewBox.h + viewBox.y;
    viewBox.w = Math.max(260, Math.min(3500, viewBox.w * factor));
    viewBox.h = Math.max(180, Math.min(2400, viewBox.h * factor));
    viewBox.x = mx - ((e.clientX - rect.left) / rect.width) * viewBox.w;
    viewBox.y = my - ((e.clientY - rect.top) / rect.height) * viewBox.h;
    applyViewBox();
  }, { passive: false });

  // --- Shot Preview Request ---
  function requestShotPreview(targetId = selectedTargetId) {
    const shooter = getActiveUnit();
    if (!shooter || !targetId || targetId === shooter.unit_id) return;
    sendWs({
      type: "PREVIEW_SHOT",
      shooter_id: shooter.unit_id,
      target_id: targetId,
      arc: arcSelect.value || "FA",
    });
  }

  // --- Session & Role Controls ---
  function renderSessionHeader() {
    if (!latestState) return;
    matchTitle.textContent = `${latestState.match_id} (${latestState.role})`;
    turnInfo.textContent = `Turn ${latestState.turn} · Imp ${latestState.impulse} · ${latestState.phase}`;

    const factions = [...(latestState.factions || ["FED", "KLINGON"]), "TABLE"];
    const curOpts = [...roleSelect.options].map((o) => o.value).join(",");
    if (curOpts !== factions.join(",")) {
      roleSelect.innerHTML = factions.map((r) => `<option value="${escapeHtml(r)}">${escapeHtml(r)}</option>`).join("");
    }
    roleSelect.value = currentRole;
    syncInviteRoleOptions();
    
    const mine = getMyUnits();
    if (mine.length > 1) {
      activeUnitSelect.classList.remove("hidden");
      activeUnitSelect.innerHTML = mine
        .map((u) => `<option value="${escapeHtml(u.unit_id)}">${escapeHtml(u.name)} (${escapeHtml(u.unit_id)})</option>`)
        .join("");
      const active = getActiveUnit();
      if (active) activeUnitSelect.value = active.unit_id;
    } else {
      activeUnitSelect.classList.add("hidden");
      if (mine.length === 1) activeUnitId = mine[0].unit_id;
    }

    const allUnits = latestState.units || [];
    ssdUnitSelect.innerHTML = allUnits
      .map((u) => `<option value="${escapeHtml(u.unit_id)}">${escapeHtml(u.name)}${u.destroyed ? " [X]" : u.disengaged ? " [RET]" : ""}</option>`)
      .join("");
    if (!ssdUnitId || !allUnits.some((u) => u.unit_id === ssdUnitId)) {
      ssdUnitId = activeUnitId || allUnits[0]?.unit_id || null;
    }
    if (ssdUnitId) ssdUnitSelect.value = ssdUnitId;
  }

  // --- Phase 1: EAF Panel ---
  function renderEafPanel() {
    const ship = getActiveUnit();
    if (!latestState || latestState.phase !== "1_ENERGY_ALLOCATION" || !ship || currentRole === "TABLE") {
      eafCard.classList.add("hidden");
      return;
    }
    eafCard.classList.remove("hidden");

    const warpTotal = Object.values(ship.warp_engines || {}).reduce((a, b) => a + b, 0);
    const totalGen = warpTotal + (ship.impulse_boxes || 0) + (ship.reactor_boxes || 0);
    const priv = ship.private || {};
    const locked = (latestState.eaf_locked_units || []).includes(ship.unit_id);

    eafBudget.textContent =
      `${ship.name} · Gen: ${totalGen} (Warp ${warpTotal}, Imp ${ship.impulse_boxes}, React ${ship.reactor_boxes}) · ` +
      `Bat: ${priv.charged_batteries ?? ship.battery_boxes} · Cap: ${priv.capacitor_energy ?? 0}/${priv.max_capacitor ?? 0}` +
      (locked ? " · [LOCKED]" : "");

    eafTrcLabel.textContent = `Tractor Beam (G7.0 · ${ship.systems?.tractors ?? 0} box)`;
    eafDcLabel.textContent = `Damage Control (G17.0 · max ${ship.damage_control_rating ?? 0})`;
    document.getElementById("eaf-dc").max = String(ship.damage_control_rating ?? 0);

    if ((ship.cloak_cost || 0) > 0) {
      eafCloakRow.classList.remove("hidden");
      eafCloakLabel.textContent = `Engage Cloak (G13.0 · ${ship.cloak_cost} pwr)`;
    } else {
      eafCloakRow.classList.add("hidden");
      eafCloak.checked = false;
    }

    // Build heavy weapon EAF dropdowns
    const existingChoices = {};
    eafHeavyWeapons.querySelectorAll("select[data-wid]").forEach((sel) => {
      existingChoices[sel.dataset.wid] = sel.value;
    });

    eafHeavyWeapons.innerHTML = "";
    const heavyList = (ship.weapons || []).filter((w) => !w.destroyed && HEAVY_TYPES.has(w.type));
    if (!heavyList.length) {
      eafHeavyWeapons.innerHTML = `<div style="font-size:11px;color:var(--muted);">No intact heavy weapons.</div>`;
    } else {
      heavyList.forEach((w) => {
        const wPriv = priv.weapons?.[w.weapon_id];
        const opts = wPriv?.eaf_options || [{ energy: 0, label: "Off (0)" }];
        const row = document.createElement("div");
        row.className = "wpn-row";
        const lbl = document.createElement("span");
        lbl.textContent = `${w.weapon_id} (${w.type})`;
        const sel = document.createElement("select");
        sel.dataset.wid = w.weapon_id;
        opts.forEach((o) => {
          const opt = document.createElement("option");
          opt.value = String(o.energy);
          opt.textContent = o.label;
          sel.appendChild(opt);
        });
        if (existingChoices[w.weapon_id] != null && [...sel.options].some((o) => o.value === existingChoices[w.weapon_id])) {
          sel.value = existingChoices[w.weapon_id];
        }
        row.append(lbl, sel);
        eafHeavyWeapons.appendChild(row);
      });
    }

    document.getElementById("btn-lock-eaf").disabled = locked;
  }

  // --- Phase 6A: Movement Panel ---
  function ensureTacControls() {
    if (document.getElementById("tac-controls-row")) return;
    const hetBtn = document.getElementById("btn-het");
    if (!hetBtn || !hetBtn.parentNode) return;

    const row = document.createElement("div");
    row.id = "tac-controls-row";
    row.className = "row";
    row.style.marginTop = "6px";

    const mkBtn = (id, label, direction) => {
      const btn = document.createElement("button");
      btn.id = id;
      btn.type = "button";
      btn.className = "small";
      btn.textContent = label;
      btn.addEventListener("click", () => {
        const units = latestState?.units || [];
        const ship =
          units.find((u) => u.unit_id === selectedUnitId && u.owner === currentRole && !u.destroyed && !u.disengaged) ||
          units.find((u) => u.owner === currentRole && !u.destroyed && !u.disengaged);
        if (!ship) return;
        sendWs({ type: "TACTICAL_MANEUVER", unit_id: ship.unit_id, direction });
      });
      return btn;
    };

    row.append(
      mkBtn("btn-tac-left", "TAC Left (60°)", "LEFT"),
      mkBtn("btn-tac-right", "TAC Right (60°)", "RIGHT")
    );
    hetBtn.parentNode.insertAdjacentElement("afterend", row);
  }
  
  function renderMovePanel() {
    const ship = getActiveUnit();
    if (!latestState || latestState.phase !== "6A_MOVEMENT" || !ship || currentRole === "TABLE") {
      moveCard.classList.add("hidden");
      return;
    }
    const legal = ship.legal_moves || [];
    const isMyTurn = (latestState.active_movers || []).includes(ship.unit_id);
    moveCard.classList.remove("hidden");

    moveMeta.textContent = isMyTurn
      ? `${ship.name} at ${ship.hex} (${ship.facing}) · Spd ${ship.speed} · TM ${ship.turn_mode_req ?? "-"} (moved ${ship.hexes_since_turn})`
      : `Waiting on active mover(s): ${(latestState.active_movers || []).join(", ") || "none"}`;

    moveCard.querySelectorAll("button[data-move]").forEach((btn) => {
      btn.disabled = !isMyTurn || !legal.includes(btn.dataset.move);
    });
    document.getElementById("btn-het").disabled = !isMyTurn;
    ensureTacControls();

    if (ship.het_broken_down) {
      moveMeta.textContent += " · HET BREAKDOWN (Spd 0)";
      document.getElementById("btn-het").disabled = true;
    }

    const inImpulse =
      latestState.phase !== "1_ENERGY_ALLOCATION" && latestState.phase !== "GAME_OVER";
    const tacDisabled =
      !inImpulse ||
      (ship.speed ?? 0) > 1 ||
      Boolean(ship.het_broken_down) ||
      Boolean(ship.tac_used_this_impulse) ||
      Boolean(ship.em_decel_active) ||
      Boolean(ship.erratic_maneuvers);

    const btnTacLeft = document.getElementById("btn-tac-left");
    const btnTacRight = document.getElementById("btn-tac-right");
    if (btnTacLeft) btnTacLeft.disabled = tacDisabled;
    if (btnTacRight) btnTacRight.disabled = tacDisabled;
  }

  // --- Phase 6B: Impulse Activity (Seeking Launch) Panel ---
  function renderActivityPanel() {
    if (!latestState || latestState.phase !== "6B_IMPULSE_ACTIVITY" || currentRole === "TABLE") {
      activityCard.classList.add("hidden");
      return;
    }
    activityCard.classList.remove("hidden");

    const locked = (latestState.activity_barrier?.locked_roles || []).includes(currentRole);
    const enemies = getEnemyUnits();
    rackList.innerHTML = "";

    getMyUnits().forEach((ship) => {
      const priv = ship.private?.weapons || {};
      const launchers = (ship.weapons || []).filter(
        (w) => !w.destroyed && (w.type === "DRONE_RACK" || PLASMA_TYPES.has(w.type))
      );
      if (!launchers.length) return;

      const head = document.createElement("div");
      head.className = "ship-group-head";
      head.textContent = ship.name;
      rackList.appendChild(head);

      launchers.forEach((w) => {
        const wp = priv[w.weapon_id] || {};
        const canLaunch = Boolean(wp.can_launch_now) || (PLASMA_TYPES.has(w.type) && !w.fired_this_turn && !wp.on_cooldown && !ship.cloaked);
        const row = document.createElement("div");
        row.className = "wpn-row";

        const left = document.createElement("label");
        left.style.display = "inline-flex";
        left.style.alignItems = "center";
        left.style.gap = "4px";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.className = "launch-cb";
        cb.dataset.unitId = ship.unit_id;
        cb.dataset.rackId = w.weapon_id;
        cb.disabled = locked || !canLaunch || !enemies.length;
        left.append(cb, `${w.weapon_id} [${wp.status_label || w.type}]`);

        const right = document.createElement("div");
        right.className = "row";

        if (PLASMA_TYPES.has(w.type)) {
          const pLbl = document.createElement("label");
          pLbl.style.fontSize = "10px";
          const pCb = document.createElement("input");
          pCb.type = "checkbox";
          pCb.className = "launch-pseudo";
          pCb.dataset.rackKey = `${ship.unit_id}::${w.weapon_id}`;
          pCb.checked = !wp.armed;
          pCb.disabled = locked;
          pLbl.append(pCb, "Pseudo");
          right.appendChild(pLbl);
        }

        const tgtSel = document.createElement("select");
        tgtSel.className = "launch-target";
        tgtSel.dataset.rackKey = `${ship.unit_id}::${w.weapon_id}`;
        tgtSel.disabled = locked || !enemies.length;
        enemies.forEach((e) => {
          const opt = document.createElement("option");
          opt.value = e.unit_id;
          opt.textContent = e.name;
          tgtSel.appendChild(opt);
        });
        right.appendChild(tgtSel);

        row.append(left, right);
        rackList.appendChild(row);
      });
    });

    document.getElementById("btn-launch-commit").disabled = locked;
    document.getElementById("btn-activity-pass").disabled = locked;
    activityStatus.style.color = "var(--muted)";
    activityStatus.textContent = locked
      ? "6B locked — waiting on opponent."
      : `Locked: ${(latestState.activity_barrier?.locked_roles || []).join(", ") || "none"}`;
  }

  // --- Phase 6D: Direct Fire, Plasma Bolts & ADD Panel ---
  function renderFirePanel() {
    if (!latestState || latestState.phase !== "6D_DIRECT_FIRE" || currentRole === "TABLE") {
      fireCard.classList.add("hidden");
      return;
    }
    fireCard.classList.remove("hidden");

    const locked = (latestState.fire_barrier?.locked_roles || []).includes(currentRole);
    const enemyShips = getEnemyUnits();
    const activeSeekers = getActiveSeeking();
    const allTargets = [
      ...enemyShips.map((u) => ({ id: u.unit_id, label: `${u.name} (${u.hex})`, isShip: true, type: "SHIP", col: u.col, row: u.row })),
      ...activeSeekers.map((d) => ({ id: d.unit_id, label: `${d.name} [${d.weapon_type} @ ${d.hex}]`, isShip: false, type: d.weapon_type, col: d.col, row: d.row })),
    ];

    weaponList.innerHTML = "";
    getMyUnits().forEach((ship) => {
      const priv = ship.private?.weapons || {};
      const fireables = (ship.weapons || []).filter((w) => !w.destroyed && w.type !== "DRONE_RACK");
      if (!fireables.length) return;

      const head = document.createElement("div");
      head.className = "ship-group-head";
      head.textContent = `${ship.name} · Cap ${ship.private?.capacitor_energy ?? 0}/${ship.private?.max_capacitor ?? 0}`;
      weaponList.appendChild(head);

      fireables.forEach((w) => {
        const wp = priv[w.weapon_id] || {};
        const isAdd = w.type === "ADD";
        const validTargets = isAdd
          ? allTargets.filter((t) => ADD_TARGETS.has(t.type) && hexDistance(ship.col, ship.row, t.col, t.row) <= 5)
          : allTargets;

        const row = document.createElement("div");
        row.className = "wpn-row";

        const left = document.createElement("label");
        left.style.display = "inline-flex";
        left.style.alignItems = "center";
        left.style.gap = "4px";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.className = "fire-cb";
        cb.dataset.unitId = ship.unit_id;
        cb.dataset.weaponId = w.weapon_id;
        cb.disabled = locked || !wp.can_fire_now || !validTargets.length;
        left.append(cb, `${w.weapon_id} [${wp.status_label || w.type}]`);

        const right = document.createElement("div");
        right.className = "row";

        if (w.type === "PHOTON" && wp.armed && !wp.is_overloaded) {
          const pLbl = document.createElement("label");
          pLbl.style.fontSize = "10px";
          const pCb = document.createElement("input");
          pCb.type = "checkbox";
          pCb.className = "fire-prox";
          pCb.dataset.wpnKey = `${ship.unit_id}::${w.weapon_id}`;
          pCb.disabled = locked;
          pLbl.append(pCb, "Prox");
          right.appendChild(pLbl);
        }

        if (w.type === "DISRUPTOR" && wp.armed && ship.has_uim && !ship.uim_burned_out) {
          const uLbl = document.createElement("label");
          uLbl.style.fontSize = "10px";
          const uCb = document.createElement("input");
          uCb.type = "checkbox";
          uCb.className = "fire-uim";
          uCb.dataset.wpnKey = `${ship.unit_id}::${w.weapon_id}`;
          uCb.disabled = locked;
          uLbl.append(uCb, "UIM");
          right.appendChild(uLbl);
        }

        const tgtSel = document.createElement("select");
        tgtSel.className = "fire-target";
        tgtSel.dataset.wpnKey = `${ship.unit_id}::${w.weapon_id}`;
        tgtSel.disabled = locked || !validTargets.length;
        if (!validTargets.length) {
          const opt = document.createElement("option");
          opt.value = "";
          opt.textContent = isAdd ? "No Drone/Shuttle <=R5" : "No Targets";
          tgtSel.appendChild(opt);
        } else {
          validTargets.forEach((t) => {
            const opt = document.createElement("option");
            opt.value = t.id;
            opt.textContent = t.label;
            if (t.id === selectedTargetId) opt.selected = true;
            tgtSel.appendChild(opt);
          });
        }
        right.appendChild(tgtSel);

        row.append(left, right);
        weaponList.appendChild(row);
      });
    });

    document.getElementById("btn-fire-commit").disabled = locked;
    document.getElementById("btn-pass-commit").disabled = locked;
    autopassRange.value = latestState.auto_pass_above_range ?? "";
    barrierStatus.style.color = "var(--muted)";
    barrierStatus.textContent = locked
      ? "6D locked — waiting on opponent."
      : `Locked: ${(latestState.fire_barrier?.locked_roles || []).join(", ") || "none"}`;
  }

  // --- Tactical Controls Panel ---
  function populateHnrSystems() {
    const tid = hnrTargetSelect.value;
    const tgt = (latestState?.units || []).find((u) => u.unit_id === tid);
    hnrSystemSelect.innerHTML = "";
    if (!tgt) return;

    const opts = [];
    Object.entries(tgt.warp_engines || {}).forEach(([k, v]) => {
      if (v > 0) opts.push({ value: k, label: `${k} (${v})` });
    });
    if (tgt.impulse_boxes > 0) opts.push({ value: "impulse", label: `impulse (${tgt.impulse_boxes})` });
    if (tgt.reactor_boxes > 0) opts.push({ value: "reactors", label: `reactors (${tgt.reactor_boxes})` });
    if (tgt.battery_boxes > 0) opts.push({ value: "batteries", label: `batteries (${tgt.battery_boxes})` });
    Object.entries(tgt.systems || {}).forEach(([k, v]) => {
      if (v > 0 && k !== "excess_damage") opts.push({ value: k, label: `${k} (${v})` });
    });
    (tgt.weapons || []).forEach((w) => {
      if (!w.destroyed) opts.push({ value: `weapon:${w.weapon_id}`, label: `${w.weapon_id} (${w.type})` });
    });

    opts.forEach((o) => {
      const opt = document.createElement("option");
      opt.value = o.value;
      opt.textContent = o.label;
      hnrSystemSelect.appendChild(opt);
    });
  }

  function ensureBoardingControls() {
    if (document.getElementById("boarding-controls-row")) return;
    const anchor =
      document.getElementById("btn-hnr-raid")?.parentNode ||
      document.getElementById("btn-erratic")?.parentNode;
    if (!anchor) return;

    const row = document.createElement("div");
    row.id = "boarding-controls-row";
    row.className = "row";
    row.style.marginTop = "6px";

    const countInput = document.createElement("input");
    countInput.id = "boarding-count-input";
    countInput.type = "number";
    countInput.min = "1";
    countInput.max = "10";
    countInput.value = "1";
    countInput.style.width = "54px";

    const btnBoard = document.createElement("button");
    btnBoard.id = "btn-boarding-party";
    btnBoard.type = "button";
    btnBoard.className = "small";
    btnBoard.textContent = "Beam Boarding Party (D7.0)";
    btnBoard.addEventListener("click", () => {
      const units = latestState?.units || [];
      const ship =
        units.find((u) => u.unit_id === selectedUnitId && u.owner === currentRole && !u.destroyed && !u.disengaged) ||
        units.find((u) => u.owner === currentRole && !u.destroyed && !u.disengaged);
      const targetId = hnrTargetSelect?.value;
      const count = Math.max(1, Number(countInput.value || 1));
      if (!ship || !targetId) return;
      sendWs({ type: "BOARDING_PARTY", unit_id: ship.unit_id, target_id: targetId, count });
    });

    const statusSpan = document.createElement("span");
    statusSpan.id = "boarding-status-text";
    statusSpan.style.fontSize = "0.85em";
    statusSpan.style.marginLeft = "6px";

    row.append(countInput, btnBoard, statusSpan);
    anchor.insertAdjacentElement("afterend", row);
  }

  function ensureSelfDestructControls() {
    if (document.getElementById("self-destruct-row")) return;
      const anchor =
        document.getElementById("boarding-controls-row") ||
        document.getElementById("btn-hnr-raid")?.parentNode ||
        document.getElementById("btn-erratic")?.parentNode;
    if (!anchor) return;

    const row = document.createElement("div");
    row.id = "self-destruct-row";
    row.className = "row";
    row.style.marginTop = "6px";

    const btnSD = document.createElement("button");
    btnSD.id = "btn-self-destruct";
    btnSD.type = "button";
    btnSD.className = "small";
    btnSD.style.background = "#991b1b";
    btnSD.style.color = "#fff";
    btnSD.textContent = "Arm Self-Destruct (G14.0)";
    btnSD.addEventListener("click", () => {
      const units = latestState?.units || [];
      const ship =
        units.find((u) => u.unit_id === selectedUnitId && u.owner === currentRole && !u.destroyed && !u.disengaged) ||
        units.find((u) => u.owner === currentRole && !u.destroyed && !u.disengaged);
      if (!ship) return;
      const cancel = ship.self_destruct_tick != null;
      sendWs({ type: "SELF_DESTRUCT", unit_id: ship.unit_id, cancel });
    });

    const sdStatus = document.createElement("span");
    sdStatus.id = "self-destruct-status";
    sdStatus.style.fontSize = "0.85em";
    sdStatus.style.marginLeft = "6px";

    row.append(btnSD, sdStatus);
    anchor.insertAdjacentElement("afterend", row);
  }

  function renderTacticalPanel() {
    const ship = getActiveUnit();
    if (!latestState || !ship || currentRole === "TABLE" || latestState.phase === "GAME_OVER") {
      tacticalCard.classList.add("hidden");
      return;
    }
    tacticalCard.classList.remove("hidden");

    const priv = ship.private || {};
    const inImpulse = ["6A_MOVEMENT", "6B_IMPULSE_ACTIVITY", "6D_DIRECT_FIRE"].includes(latestState.phase);
    reserveReadout.textContent =
      `Reserve: ${priv.reserve_power ?? 0} · Bat: ${priv.charged_batteries ?? 0} · ` +
      `Tractor: ${priv.tractor_energy ?? 0} · Repair Pts: ${priv.repair_points ?? 0}`;

    btnEmDecel.disabled = !inImpulse || ship.speed <= 0;
    btnErratic.disabled = !inImpulse || (!ship.erratic_maneuvers && ship.speed <= 0);
    btnErratic.textContent = ship.erratic_maneuvers ? "Cancel Erratic (C10.0)" : "Erratic (C10.0)";
    btnDecloak.classList.toggle("hidden", !ship.cloaked);
    btnDecloak.disabled = !inImpulse;
    btnChangeSpeed.disabled = !inImpulse || ship.mid_turn_speed_changed;
    
    ensureBoardingControls();
    const btnBoard = document.getElementById("btn-boarding-party");
    const statusSpan = document.getElementById("boarding-status-text");
    const canBoard =
      (latestState.phase === "6B_IMPULSE_ACTIVITY" || latestState.phase === "6D_DIRECT_FIRE") &&
      !ship.cloaked &&
      (ship.boarding_parties ?? 0) > 0;
    if (btnBoard) btnBoard.disabled = !canBoard;
    if (statusSpan) {
      const hostile = Object.entries(ship.enemy_boarding_parties || {})
        .filter(([, n]) => n > 0)
        .map(([f, n]) => `${f}:${n}`)
        .join(", ");
      statusSpan.textContent = `Marines: ${ship.boarding_parties ?? 0}` + (hostile ? ` · Boarders: ${hostile}` : "");
    }

    const abandonHtml = `
    <div class="tactical-block" style="margin-top:8px; padding-top:8px; border-top:1px solid #334155;">
      <button id="btn-abandon-ship" type="button" style="background:#991b1b; color:#fff;">
        Abandon Ship (G16.0)
      </button>
    </div>
  `;

    const abandonBtn = document.getElementById("btn-abandon-ship");
    if (abandonBtn) {
      abandonBtn.addEventListener("click", () => {
        if (!ws || !confirm(`Evacuate and abandon ${ship.name}? This cannot be undone.`)) return;
          ws.send(JSON.stringify({
            type: "ABANDON_SHIP",
            unit_id: ship.unit_id,
        }));
      });
    }

    // ... existing btnChangeSpeed.disabled = ... and ensureBoardingControls() block ...

    ensureSelfDestructControls();
    const btnSD = document.getElementById("btn-self-destruct");
    const sdStatus = document.getElementById("self-destruct-status");
    const canToggleSD =
      latestState.phase === "6B_IMPULSE_ACTIVITY" || latestState.phase === "6D_DIRECT_FIRE";
    const armed = ship.self_destruct_tick != null;

    if (btnSD) {
      btnSD.disabled = !canToggleSD;
      btnSD.textContent = armed ? "Cancel Self-Destruct (G14.0)" : "Arm Self-Destruct (G14.0)";
    }
    if (sdStatus) {
      sdStatus.textContent = armed ? `ARMED (Detonates tick ${ship.self_destruct_tick})` : "";
    }
    const probeTargets = [
    ...(latestState.units || [])
      .filter((u) => !u.destroyed && !u.disengaged && u.unit_id !== ship.unit_id)
      .map((u) => ({ id: u.unit_id, label: `${u.name} (Ship)` })),
    ...(latestState.seeking_weapons || [])
      .filter((d) => !d.destroyed)
      .map((d) => ({ id: d.weapon_id, label: `${d.weapon_id} (${d.weapon_type})` })),
  ];

  const probesLeft = ship.private?.probes_remaining ?? 5;
  const probeFired = Boolean(ship.private?.probe_fired_this_turn);

  const probeHtml = `
    <div class="tactical-block" style="margin-top:8px; padding-top:8px; border-top:1px solid #334155;">
      <div style="font-weight:600; margin-bottom:4px;">
        Probe Launcher (G5.0) — ${probesLeft} left ${probeFired ? "[FIRED]" : ""}
      </div>
      <div style="display:flex; gap:6px; flex-wrap:wrap; align-items:center;">
        <select id="probe-mode-select">
          <option value="INFO">Info (Rng 20, 1 Res)</option>
          <option value="WEAPON">Weapon (Rng 5, 2 Res)</option>
        </select>
        <select id="probe-target-select">
          ${probeTargets.map((t) => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.label)}</option>`).join("")}
        </select>
        <button id="btn-launch-probe" type="button" ${probeFired || probesLeft <= 0 || !probeTargets.length ? "disabled" : ""}>
          Launch Probe
        </button>
      </div>
    </div>
  `;

    // Tractor Section (G7.0)
    const tractorTargets = [
      ...(latestState.units || []).filter((u) => !u.destroyed && !u.disengaged && u.unit_id !== ship.unit_id),
      ...getActiveSeeking(),
    ].filter((t) => hexDistance(ship.col, ship.row, t.col, t.row) <= 3);
  
    const launchProbeBtn = document.getElementById("btn-launch-probe");
    if (launchProbeBtn) {
      launchProbeBtn.addEventListener("click", () => {
        const mode = document.getElementById("probe-mode-select")?.value || "INFO";
        const targetId = document.getElementById("probe-target-select")?.value || "";
        if (!targetId || !ws) return;
        ws.send(JSON.stringify({
          type: "LAUNCH_PROBE",
          unit_id: ship.unit_id,
          mode,
          target_id: targetId,
        }));
      });
    }
  }

    tractorTargetSelect.innerHTML = tractorTargets.length
      ? tractorTargets.map((t) => `<option value="${escapeHtml(t.unit_id)}">${escapeHtml(t.name)} (R${hexDistance(ship.col, ship.row, t.col, t.row)})</option>`).join("")
      : `<option value="">No target <= R3</option>`;

    tractorStatus.textContent = ship.tractor_target_id
      ? `Holding ${ship.tractor_target_id} (${ship.tractor_power_committed} pwr)`
      : ship.tractored_by_id
      ? `TRACTORED by ${ship.tractored_by_id}`
      : `Tractors intact: ${ship.systems?.tractors ?? 0}`;

    tractorLockRow.classList.toggle("hidden", Boolean(ship.tractor_target_id));
    tractorReleaseRow.classList.toggle("hidden", !ship.tractor_target_id);
    tractorBreakRow.classList.toggle("hidden", !ship.tractored_by_id);
    document.getElementById("btn-tractor-lock").disabled = !inImpulse || !tractorTargets.length;

    // Shuttle Bay & Wild Weasel (J1.0 / J3.0)
    shuttleStatus.textContent =
      `Shuttles: ${ship.shuttles_available ?? 0}` +
      (ship.active_weasel_id ? ` · ACTIVE WILD WEASEL (${ship.active_weasel_id})` : "");
    weaselCancelRow.classList.toggle("hidden", !ship.active_weasel_id);

    const enemies = getEnemyUnits();
    shuttleTargetSelect.innerHTML = enemies.map((e) => `<option value="${escapeHtml(e.unit_id)}">${escapeHtml(e.name)}</option>`).join("");
    shuttleTargetSelect.classList.toggle("hidden", shuttleTypeSelect.value !== "SUICIDE");
    document.getElementById("btn-launch-shuttle").disabled = !inImpulse || (ship.shuttles_available ?? 0) <= 0;

    const needsTarget = shuttleTypeSelect.value === "SUICIDE" || shuttleTypeSelect.value === "SCATTER_PACK";
    shuttleTargetSelect.classList.toggle("hidden", !needsTarget);

    // Transporters: Hit-and-Run & T-Bombs (G8.0 / D7.8 / M2.0)
    transporterStatus.textContent =
      `Transporters left: ${priv.transporters_remaining ?? 0} · BP: ${priv.boarding_parties ?? 0} · T-Bombs: ${priv.t_bombs_available ?? 0}`;
    const prevHnrTarget = hnrTargetSelect.value;
    hnrTargetSelect.innerHTML = enemies.map((e) => `<option value="${escapeHtml(e.unit_id)}">${escapeHtml(e.name)} (R${hexDistance(ship.col, ship.row, e.col, e.row)})</option>`).join("");
    if (prevHnrTarget && enemies.some((e) => e.unit_id === prevHnrTarget)) hnrTargetSelect.value = prevHnrTarget;
    populateHnrSystems();
    const canTrans = inImpulse && (priv.transporters_remaining ?? 0) > 0;
    document.getElementById("btn-hnr-raid").disabled = !canTrans || !enemies.length || (priv.boarding_parties ?? 0) <= 0;
    document.getElementById("btn-lay-tbomb").disabled = !canTrans || (priv.t_bombs_available ?? 0) <= 0;

    // Labs: Plasma ID (G4.0)
    const enemyPlasmas = getActiveSeeking().filter((d) => d.owner !== currentRole && PLASMA_TYPES.has(d.weapon_type) && !d.identified);
    labStatus.textContent = `Labs left: ${priv.labs_remaining ?? 0}`;
    labTargetSelect.innerHTML = enemyPlasmas.length
      ? enemyPlasmas.map((d) => `<option value="${escapeHtml(d.unit_id)}">${escapeHtml(d.name)} (R${hexDistance(ship.col, ship.row, d.col, d.row)})</option>`).join("")
      : `<option value="">No unidentified plasma</option>`;
    document.getElementById("btn-lab-scan").disabled = !inImpulse || (priv.labs_remaining ?? 0) <= 0 || !enemyPlasmas.length;

    // Voluntary Shield Drop / Raise (D3.5)
    shieldToggles.innerHTML = "";
    const droppedSet = new Set(ship.dropped_shields || []);
    for (let s = 1; s <= 6; s++) {
      const isDropped = droppedSet.has(s);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `sh-btn${isDropped ? " dropped" : ""}`;
      btn.textContent = `S#${s}:${ship.shields?.[s] ?? 0}`;
      btn.title = isDropped ? `Raise Shield #${s}` : `Drop Shield #${s}`;
      btn.addEventListener("click", () => {
        sendWs({ type: "DROP_SHIELD", unit_id: ship.unit_id, shield: s, drop: !isDropped });
      });
      shieldToggles.appendChild(btn);
    }

    // Damage Control Repair (G17.3)
    const repairables = priv.repairable_targets || [];
    if (repairables.length > 0 && (priv.repair_points ?? 0) > 0) {
      repairSection.classList.remove("hidden");
      repairTargetSelect.innerHTML = repairables
        .map((r) => `<option value="${escapeHtml(r.target)}">${escapeHtml(r.label)} (${r.cost} pts)</option>`)
        .join("");
    } else {
      repairSection.classList.add("hidden");
    }
  }

  // --- Visual SSD Renderer ---
  function renderSSD() {
    if (!latestState) return;
      const ship = (latestState.units || []).find((u) => u.unit_id === ssdUnitId) || latestState.units?.[0];
      ssdSvg.innerHTML = "";
    if (!ship) return;

    const addText = (x, y, text, fill = "#e2e8f0", size = 10, bold = false) => {
      const el = createSvgEl("text", { x, y, fill, "font-size": size });
      if (bold) el.setAttribute("font-weight", "bold");
      el.textContent = text;
      ssdSvg.appendChild(el);
    };

    const drawBoxRow = (label, x, y, cur, max, fill) => {
      addText(x, y + 9, label, "#94a3b8", 9);
      const startX = x + 68;
      for (let i = 0; i < Math.min(max, 24); i++) {
        const intact = i < cur;
        ssdSvg.appendChild(createSvgEl("rect", {
          x: startX + i * 11, y, width: 9, height: 10, rx: 1.5,
          fill: intact ? fill : "#1e293b",
          stroke: intact ? "#0f172a" : "#475569",
          "stroke-width": 0.8,
        }));
      }
      addText(startX + Math.min(max, 24) * 11 + 5, y + 9, `${cur}/${max}`, "#cbd5e1", 8.5);
    };

    addText(8, 16, `${ship.name} · ${ship.hex} (${ship.facing}) · Spd ${ship.speed}`, ship.color || "#38bdf8", 11, true);
    addText(
      8, 30,
      `Shields (${ship.shield_level}): ` + [1, 2, 3, 4, 5, 6].map((s) => `#${s}:${ship.shields?.[s] ?? 0}`).join(" "),
      "#93c5fd", 9
    );

    let y = 42;
    Object.entries(ship.max_warp_engines || {}).forEach(([k, mx]) => {
      drawBoxRow(k.replace("_", " "), 8, y, ship.warp_engines?.[k] ?? 0, mx, "#38bdf8");
      y += 14;
    });
    drawBoxRow("Impulse", 8, y, ship.impulse_boxes ?? 0, ship.max_impulse_boxes ?? 0, "#fbbf24");
    y += 14;
    if ((ship.max_battery_boxes ?? 0) > 0) {
      drawBoxRow("Batteries", 8, y, ship.battery_boxes ?? 0, ship.max_battery_boxes ?? 0, "#34d399");
      y += 14;
    }
    drawBoxRow("Fwd Hull", 8, y, ship.systems?.fwd_hull ?? 0, ship.max_systems?.fwd_hull ?? 0, "#94a3b8");
    y += 14;
    drawBoxRow("Aft Hull", 8, y, ship.systems?.aft_hull ?? 0, ship.max_systems?.aft_hull ?? 0, "#94a3b8");
    y += 16;

    addText(8, y + 8, "Weapons:", "#38bdf8", 9.5, true);
    y += 14;
    const wpns = ship.weapons || [];
    wpns.forEach((w, idx) => {
      const col = idx % 2;
      const row = Math.floor(idx / 2);
      const wx = 8 + col * 184;
      const wy = y + row * 13;
      const color = w.destroyed ? "#f87171" : w.fired_this_turn ? "#64748b" : "#34d399";
      addText(wx, wy + 8, `${w.weapon_id} (${w.type}) ${w.destroyed ? "[X]" : w.arcs.join("/")}`, color, 8.5);
    });

    const totalH = Math.max(220, y + Math.ceil(wpns.length / 2) * 13 + 16);
    ssdSvg.setAttribute("viewBox", `0 0 380 ${totalH}`);
  }

  // --- Combat Log ---
  function matchesLogFilter(ev) {
    if (logFilter === "ALL") return true;
    if (logFilter === "COMBAT") {
      return ["FIRE_SHOT", "FIRE_LOCK", "DAMAGE", "DRONE_LAUNCH", "DRONE_IMPACT", "SHIELD", "TRANSPORTER", "LAB"].includes(ev.category);
    }
    if (logFilter === "MOVE") {
      return ["MOVE", "DRONE_MOVE", "MANEUVER", "TRACTOR", "SHUTTLE"].includes(ev.category);
    }
    if (logFilter === "SYS") {
      return ["EAF", "SPEED", "SYSTEM", "TURN", "GAME_OVER", "REPAIR", "ACTIVITY_LOCK", "DRONE_INERT"].includes(ev.category);
    }
    return true;
  }

  function renderLog() {
    const events = fullLogEvents || latestState?.recent_events || [];
    const filtered = events.filter(matchesLogFilter);
    eventLog.innerHTML = filtered
      .slice()
      .reverse()
      .map((ev) => (
        `<div class="log-row">` +
        `<span class="log-ts">T${ev.turn}.${ev.impulse}</span>` +
        `<span class="log-badge b-${escapeHtml(ev.category)}">${escapeHtml(ev.category)}</span>` +
        `${escapeHtml(ev.text)}` +
        `</div>`
      ))
      .join("");
  }

  function updateEndGameButton() {
  const btn = document.getElementById("btn-end-game");
  if (!btn || !latestState) return;

  if (latestState.phase === "GAME_OVER") {
    btn.style.display = "none";
    return;
  }

  btn.style.display = "";
  const proposals = latestState.end_game_proposals || [];
  const iProposed = proposals.includes(currentRole);
  const othersProposed = proposals.some((r) => r !== currentRole);

  if (iProposed) {
    btn.textContent = "Cancel End-Game Offer";
    btn.style.backgroundColor = "#b45309";
  } else if (othersProposed) {
    btn.textContent = "Accept End Game";
    btn.style.backgroundColor = "#dc2626";
  } else {
    btn.textContent = "Propose End Game";
    btn.style.backgroundColor = "";
  }
}

  function renderAllPanels() {
    renderSessionHeader();
    renderEafPanel();
    renderMovePanel();
    renderActivityPanel();
    renderFirePanel();
    renderTacticalPanel();
    renderSSD();
    renderLog();
    renderMap();
    updateEndGameButton();
  }

  // --- Shareable Invite Link (Lobby) ---
  function ensureInviteControls() {
    if (!lobbyPanel || document.getElementById("lobby-invite-row")) return;

    const row = document.createElement("div");
    row.id = "lobby-invite-row";
    row.className = "row";
    row.style.marginTop = "6px";

    const roleSel = document.createElement("select");
    roleSel.id = "lobby-invite-role";
    roleSel.title = "Faction or spectator role for the invite link";
    roleSel.style.fontSize = "11px";

    const copyBtn = document.createElement("button");
    copyBtn.id = "btn-copy-invite";
    copyBtn.type = "button";
    copyBtn.className = "small primary";
    copyBtn.textContent = "Copy Invite Link";
    copyBtn.addEventListener("click", copyInviteLink);

    row.append(roleSel, copyBtn);

    if (lobbyMsg && lobbyMsg.parentNode === lobbyPanel) {
      lobbyPanel.insertBefore(row, lobbyMsg);
    } else {
      lobbyPanel.appendChild(row);
    }
  }

  function syncInviteRoleOptions() {
    ensureInviteControls();
    const roleSel = document.getElementById("lobby-invite-role");
    if (!roleSel) return;

    const factions = latestState?.factions || ["FED", "KLINGON"];
    const roles = [...factions, "TABLE"];
    const prev = roleSel.value;

    roleSel.innerHTML = roles
      .map((r) => `<option value="${escapeHtml(r)}">Invite: ${escapeHtml(r)}</option>`)
      .join("");

    if (prev && roles.includes(prev) && prev !== currentRole) {
      roleSel.value = prev;
    } else {
      const opponent = factions.find((f) => f !== currentRole) || "TABLE";
      roleSel.value = opponent;
    }
  }

  async function copyInviteLink() {
    const roleSel = document.getElementById("lobby-invite-role");
    const copyBtn = document.getElementById("btn-copy-invite");
    const inviteRole = roleSel?.value || (currentRole === "FED" ? "KLINGON" : "FED");

    const url = new URL(window.location.pathname, window.location.origin);
    url.searchParams.set("match_id", matchId);
    url.searchParams.set("role", inviteRole);
    const inviteUrl = url.toString();

    let copied = false;
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(inviteUrl);
        copied = true;
      } catch {
        copied = false;
      }
    }

    if (!copied) {
      const ta = document.createElement("textarea");
      ta.value = inviteUrl;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {
        copied = document.execCommand("copy");
      } catch {
        copied = false;
      }
      document.body.removeChild(ta);
    }

    lobbyMsg.style.color = copied ? "var(--ok)" : "var(--warn)";
    lobbyMsg.textContent = copied
      ? `Copied ${inviteRole} invite link: ${inviteUrl}`
      : `Copy manually (${inviteRole}): ${inviteUrl}`;

    if (copied && copyBtn) {
      const original = copyBtn.textContent;
      copyBtn.textContent = "Copied!";
      setTimeout(() => {
        copyBtn.textContent = original;
      }, 1800);
    }
  }

  // --- Lobby & REST API ---
  async function refreshLobby() {
    lobbyMsg.textContent = "";
    try {
      const [mRes, sRes] = await Promise.all([fetch("/api/matches"), fetch("/api/scenarios")]);
      if (mRes.ok) {
        const mData = await mRes.json();
        const matches = Array.isArray(mData) ? mData : (mData.matches || []);
        lobbyMatchSelect.innerHTML = matches
          .map((m) => `<option value="${escapeHtml(m.match_id || m)}">${escapeHtml(m.match_id || m)}${m.turn ? ` (T${m.turn}.${m.impulse})` : ""}</option>`)
          .join("");
      }
      if (sRes.ok) {
        const sData = await sRes.json();
        const scens = Array.isArray(sData) ? sData : (sData.scenarios || []);
        lobbyScenSelect.innerHTML = scens
          .map((s) => `<option value="${escapeHtml(s.scenario_id)}">${escapeHtml(s.title || s.scenario_id)}</option>`)
          .join("");
      }
    } catch (err) {
      lobbyMsg.textContent = `Lobby refresh failed: ${err.message}`;
    }
  }

  async function fetchFullLog() {
    const res = await fetch(`/api/matches/${encodeURIComponent(matchId)}/log?role=${encodeURIComponent(currentRole)}`);
    if (!res.ok) return;
    const data = await res.json();
    fullLogEvents = Array.isArray(data) ? data : (data.events || []);
    renderLog();
  }

  async function downloadLogTxt() {
    await fetchFullLog();
    const lines = (fullLogEvents || latestState?.recent_events || []).map(
      (ev) => `[T${ev.turn}.${ev.impulse} ${ev.phase}] (${ev.category}) ${ev.text}`
    );
    const blob = new Blob([lines.join("\n") + "\n"], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${matchId}-${currentRole}-log.txt`;
    a.click();
    URL.revokeObjectURL(url);
  }

  // --- Session Token Persistence (localStorage) ---
  function tokenStorageKey(mId, role) {
    return `sfb_token:${mId}:${String(role || "FED").toUpperCase()}`;
  }

  function getStoredToken(mId, role) {
    try {
      return window.localStorage.getItem(tokenStorageKey(mId, role));
    } catch {
      return null;
    }
  }

  function saveStoredToken(mId, role, token) {
    if (!token) return;
    try {
      window.localStorage.setItem(tokenStorageKey(mId, role), token);
    } catch {
      // Ignore storage quota or private-mode restrictions
    }
  }

  function clearMatchTokens(mId) {
    try {
      const prefix = `sfb_token:${mId}:`;
      for (let i = window.localStorage.length - 1; i >= 0; i--) {
        const key = window.localStorage.key(i);
        if (key && key.startsWith(prefix)) window.localStorage.removeItem(key);
      }
    } catch {
      // Ignore storage restrictions
    }
  }

  // Seed localStorage if a session token was passed in the initial URL (?token=...)
  const initialUrlToken = urlParams.get("token");
  if (initialUrlToken) {
    saveStoredToken(matchId, currentRole, initialUrlToken);
  }

  // --- WebSocket Lifecycle ---
  function connectWebSocket() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (ws) {
      ws.onclose = null;
      ws.close();
    }

    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const params = new URLSearchParams({ role: currentRole });
    const savedToken = getStoredToken(matchId, currentRole);
    if (savedToken) {
      params.set("token", savedToken);
    }

    const wsUrl = `${proto}://${window.location.host}/ws/${encodeURIComponent(matchId)}?${params.toString()}`;
    connDot.classList.remove("connected");
    turnInfo.textContent = `Connecting to ${matchId} as ${currentRole}...`;

    const pageUrl = new URL(window.location.href);
    pageUrl.searchParams.set("match_id", matchId);
    pageUrl.searchParams.set("role", currentRole);
    pageUrl.searchParams.delete("token");
    window.history.replaceState({}, "", pageUrl.toString());

    ws = new WebSocket(wsUrl);
    ws.onopen = () => {
      connDot.classList.add("connected");
    };

    ws.onmessage = (evt) => {
      let msg;
      try {
        msg = JSON.parse(evt.data);
      } catch {
        return;
      }

      if (msg.type === "WELCOME") {
        if (msg.token) {
          saveStoredToken(msg.match_id || matchId, msg.role || currentRole, msg.token);
        }
        return;
      }
      if (msg.type === "STATE_SNAPSHOT") {
        latestState = msg;
        fullLogEvents = null;
        eafStatus.textContent = "";
        renderAllPanels();
        return;
      }
      if (msg.type === "SHOT_PREVIEW") {
        lofHexes = new Set(msg.lof_hexes || []);
        renderShotPreview(msg);
        renderMap();
        return;
      }
      if (msg.type === "EAF_INVALID") {
        eafStatus.textContent = (msg.errors || []).join(" | ");
        return;
      }
      if (msg.type === "ERROR") {
        showError(msg.message || "Command rejected.");
      }
    };

    ws.onclose = () => {
      connDot.classList.remove("connected");
      reconnectTimer = setTimeout(connectWebSocket, 2500);
    };
  }

  // --- UI Event Bindings ---
  document.getElementById("btn-toggle-lobby").addEventListener("click", () => {
    lobbyPanel.classList.toggle("hidden");
    if (!lobbyPanel.classList.contains("hidden")) refreshLobby();
  });

  document.getElementById("btn-join-match").addEventListener("click", () => {
    const id = lobbyMatchSelect.value;
    if (!id) return;
    matchId = id;
    mapInitialized = false;
    clearShotPreview();
    connectWebSocket();
  });

  document.getElementById("btn-create-match").addEventListener("click", async () => {
    const newId = lobbyNewId.value.trim() || `match-${Date.now().toString().slice(-4)}`;
    const scenarioId = lobbyScenSelect.value;
    lobbyMsg.textContent = "";
    const res = await fetch("/api/matches", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ match_id: newId, scenario_id: scenarioId }),
    });
    const data = await res.json();
    if (!res.ok) {
      lobbyMsg.textContent = data.detail || "Failed to create match.";
      return;
    }
    matchId = data.match_id || newId;
    mapInitialized = false;
    clearShotPreview();
    await refreshLobby();
    connectWebSocket();
  });

  document.getElementById("btn-reset-match").addEventListener("click", async () => {
    clearMatchTokens(matchId);
    await fetch(`/api/matches/${encodeURIComponent(matchId)}/reset`, { method: "POST" });
    clearShotPreview();
  });

  roleSelect.addEventListener("change", () => {
    currentRole = roleSelect.value;
    activeUnitId = null;
    clearShotPreview();
    connectWebSocket();
  });

  activeUnitSelect.addEventListener("change", () => {
    activeUnitId = activeUnitSelect.value;
    renderAllPanels();
  });

  ssdUnitSelect.addEventListener("change", () => {
    ssdUnitId = ssdUnitSelect.value;
    renderSSD();
  });

  // Phase 1 EAF Commit
  document.getElementById("btn-lock-eaf").addEventListener("click", () => {
    const ship = getActiveUnit();
    if (!ship) return;
    const heavyWeapons = [];
    eafHeavyWeapons.querySelectorAll("select[data-wid]").forEach((sel) => {
      heavyWeapons.push({ weapon_id: sel.dataset.wid, energy: sel.value });
    });

    const sh1 = document.getElementById("eaf-sh1").value || "0";
    sendWs({
      type: "SUBMIT_EAF",
      unit_id: ship.unit_id,
      life_support: "1",
      warp_movement: document.getElementById("eaf-warp").value || "0",
      impulse_movement: document.getElementById("eaf-imp").value || "0",
      phasers: document.getElementById("eaf-ph").value || "0",
      ecm: document.getElementById("eaf-ecm").value || "0",
      eccm: document.getElementById("eaf-eccm").value || "0",
      reserve_power: document.getElementById("eaf-res").value || "0",
      tractor: document.getElementById("eaf-trc").value || "0",
      damage_control: document.getElementById("eaf-dc").value || "0",
      general_reinforcement: document.getElementById("eaf-gen").value || "0",
      specific_reinforcement: Number(sh1) > 0 ? { "1": sh1 } : {},
      shield_level: document.getElementById("eaf-shlvl").value || "FULL",
      cloak: Boolean(eafCloak.checked),
      heavy_weapons: heavyWeapons,
    });
  });

  // Phase 6A Movement
  moveCard.querySelectorAll("button[data-move]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ship = getActiveUnit();
      if (!ship) return;
      sendWs({ type: "SUBMIT_MOVE", unit_id: ship.unit_id, action: btn.dataset.move });
    });
  });

  document.getElementById("btn-het").addEventListener("click", () => {
    const ship = getActiveUnit();
    if (!ship) return;
    sendWs({ type: "SUBMIT_MOVE", unit_id: ship.unit_id, action: "HET", new_facing: hetFacing.value });
  });

  // Phase 6B Activity
  document.getElementById("btn-launch-commit").addEventListener("click", () => {
    const launches = [];
    rackList.querySelectorAll(".launch-cb:checked").forEach((cb) => {
      const key = `${cb.dataset.unitId}::${cb.dataset.rackId}`;
      const tgt = rackList.querySelector(`.launch-target[data-rack-key="${key}"]`);
      const pseudo = rackList.querySelector(`.launch-pseudo[data-rack-key="${key}"]`);
      if (tgt && tgt.value) {
        launches.push({
          unit_id: cb.dataset.unitId,
          rack_id: cb.dataset.rackId,
          target_id: tgt.value,
          pseudo: Boolean(pseudo?.checked),
        });
      }
    });
    sendWs({ type: "COMMIT_ACTIVITY", launches });
  });

  document.getElementById("btn-activity-pass").addEventListener("click", () => {
    sendWs({ type: "COMMIT_ACTIVITY", launches: [] });
  });

  // Phase 6D Direct Fire
  document.getElementById("btn-fire-commit").addEventListener("click", () => {
    const orders = [];
    weaponList.querySelectorAll(".fire-cb:checked").forEach((cb) => {
      const key = `${cb.dataset.unitId}::${cb.dataset.weaponId}`;
      const tgt = weaponList.querySelector(`.fire-target[data-wpn-key="${key}"]`);
      const prox = weaponList.querySelector(`.fire-prox[data-wpn-key="${key}"]`);
      const uim = weaponList.querySelector(`.fire-uim[data-wpn-key="${key}"]`);
      if (tgt && tgt.value) {
        orders.push({
          unit_id: cb.dataset.unitId,
          weapon_id: cb.dataset.weaponId,
          target_id: tgt.value,
          proximity: Boolean(prox?.checked),
          use_uim: Boolean(uim?.checked),
        });
      }
    });
    sendWs({ type: "COMMIT_FIRE", orders });
  });

  document.getElementById("btn-pass-commit").addEventListener("click", () => {
    sendWs({ type: "COMMIT_FIRE", orders: [] });
  });

  autopassRange.addEventListener("change", () => {
    const raw = autopassRange.value.trim();
    sendWs({ type: "SET_AUTO_PASS", max_range: raw === "" ? null : Number(raw) });
  });

  // Tactical Controls
  btnEmDecel.addEventListener("click", () => {
    const ship = getActiveUnit();
    if (ship) sendWs({ type: "EMERGENCY_DECEL", unit_id: ship.unit_id });
  });

  btnErratic.addEventListener("click", () => {
    const ship = getActiveUnit();
    if (ship) sendWs({ type: "ERRATIC_MANEUVER", unit_id: ship.unit_id, active: !ship.erratic_maneuvers });
  });

  btnDecloak.addEventListener("click", () => {
    const ship = getActiveUnit();
    if (ship) sendWs({ type: "DECLOAK", unit_id: ship.unit_id });
  });

  btnChangeSpeed.addEventListener("click", () => {
    const ship = getActiveUnit();
    if (!ship || midturnSpeedInput.value.trim() === "") return;
    sendWs({ type: "CHANGE_SPEED", unit_id: ship.unit_id, new_speed: Number(midturnSpeedInput.value) });
  });

  document.getElementById("btn-tractor-lock").addEventListener("click", () => {
    const ship = getActiveUnit();
    if (!ship || !tractorTargetSelect.value) return;
    sendWs({
      type: "ESTABLISH_TRACTOR",
      unit_id: ship.unit_id,
      target_id: tractorTargetSelect.value,
      power: Number(tractorPowerInput.value || 1),
    });
  });

  document.getElementById("btn-tractor-release").addEventListener("click", () => {
    const ship = getActiveUnit();
    if (ship) sendWs({ type: "RELEASE_TRACTOR", unit_id: ship.unit_id, break_free: false });
  });

  document.getElementById("btn-tractor-break").addEventListener("click", () => {
    const ship = getActiveUnit();
    if (ship) {
      sendWs({
        type: "RELEASE_TRACTOR",
        unit_id: ship.unit_id,
        break_free: true,
        power: Number(tractorBreakPower.value || 2),
      });
    }
  });

  shuttleTypeSelect.addEventListener("change", () => {
  const needsTarget = shuttleTypeSelect.value === "SUICIDE" || shuttleTypeSelect.value === "SCATTER_PACK";
  shuttleTargetSelect.classList.toggle("hidden", !needsTarget);
});

document.getElementById("btn-launch-shuttle").addEventListener("click", () => {
  const ship = getActiveUnit();
  if (!ship) return;
  const needsTarget = shuttleTypeSelect.value === "SUICIDE" || shuttleTypeSelect.value === "SCATTER_PACK";
  sendWs({
    type: "LAUNCH_SHUTTLE",
    unit_id: ship.unit_id,
    shuttle_type: shuttleTypeSelect.value,
    target_id: needsTarget ? shuttleTargetSelect.value : undefined,
  });
});

  document.getElementById("btn-cancel-weasel").addEventListener("click", () => {
    const ship = getActiveUnit();
    if (ship) sendWs({ type: "CANCEL_WEASEL", unit_id: ship.unit_id });
  });

  hnrTargetSelect.addEventListener("change", populateHnrSystems);

  document.getElementById("btn-hnr-raid").addEventListener("click", () => {
    const ship = getActiveUnit();
    if (!ship || !hnrTargetSelect.value || !hnrSystemSelect.value) return;
    sendWs({
      type: "HIT_AND_RUN",
      unit_id: ship.unit_id,
      target_id: hnrTargetSelect.value,
      target_system: hnrSystemSelect.value,
    });
  });

  document.getElementById("btn-lay-tbomb").addEventListener("click", () => {
    const ship = getActiveUnit();
    const hex = tbombHexInput.value.trim();
    if (!ship || !hex) return;
    sendWs({ type: "LAY_TBOMB", unit_id: ship.unit_id, hex });
  });

  document.getElementById("btn-lab-scan").addEventListener("click", () => {
    const ship = getActiveUnit();
    if (!ship || !labTargetSelect.value) return;
    sendWs({ type: "IDENTIFY_SEEKING", unit_id: ship.unit_id, target_id: labTargetSelect.value });
  });

  document.getElementById("btn-repair").addEventListener("click", () => {
    const ship = getActiveUnit();
    if (!ship || !repairTargetSelect.value) return;
    sendWs({ type: "REPAIR_SYSTEM", unit_id: ship.unit_id, target: repairTargetSelect.value });
  });

  document.getElementById("btn-preview").addEventListener("click", () => requestShotPreview());

  document.getElementById("btn-full-log").addEventListener("click", fetchFullLog);
  document.getElementById("btn-download-log").addEventListener("click", downloadLogTxt);

  document.querySelectorAll("#log-filters .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      logFilter = chip.dataset.filter;
      document.querySelectorAll("#log-filters .chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      renderLog();
    });
  });

  // Boot
  ensureTerrainHud();
  ensureInviteControls();
  connectWebSocket();

  function updateEndGameButton() {
  const btn = document.getElementById("btn-end-game");
  if (!btn || !latestState) return;

  if (latestState.phase === "GAME_OVER") {
    btn.style.display = "none";
    return;
  }

  btn.style.display = "";
  const proposals = latestState.end_game_proposals || [];
  const iProposed = proposals.includes(currentRole);
  const othersProposed = proposals.some((r) => r !== currentRole);

  if (iProposed) {
    btn.textContent = "Cancel End-Game Offer";
    btn.style.backgroundColor = "#b45309";
  } else if (othersProposed) {
    btn.textContent = "Accept End Game";
    btn.style.backgroundColor = "#dc2626";
  } else {
    btn.textContent = "Propose End Game";
    btn.style.backgroundColor = "";
  }
};