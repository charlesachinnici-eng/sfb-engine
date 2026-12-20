(() => {
  if (window.__sfbHelpDrawerInit) return;
  window.__sfbHelpDrawerInit = true;

  // Remember the active tactical match query string across pages
  const isTacticalPage = window.location.pathname === "/" || window.location.pathname.endsWith("/index.html");
  if (isTacticalPage && window.location.search) {
    try {
      sessionStorage.setItem("sfb_last_match", window.location.search);
    } catch (_) {}
  }

  // Inject self-contained styles
  const style = document.createElement("style");
  style.id = "sfb-help-drawer-styles";
  style.textContent = `
    #sfb-help-backdrop {
      position: fixed; inset: 0; background: rgba(2, 6, 23, 0.65);
      z-index: 9900; opacity: 0; pointer-events: none; transition: opacity 0.2s ease;
    }
    #sfb-help-backdrop.open { opacity: 1; pointer-events: auto; }
    #sfb-help-drawer {
      position: fixed; top: 0; right: 0; height: 100vh; width: min(560px, 95vw);
      background: #111827; color: #e2e8f0; border-left: 1px solid #38bdf8;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      z-index: 9910; display: flex; flex-direction: column;
      transform: translateX(100%); transition: transform 0.22s ease;
      box-shadow: -8px 0 28px rgba(0, 0, 0, 0.55);
      box-sizing: border-box;
    }
    #sfb-help-drawer * { box-sizing: border-box; }
    #sfb-help-drawer.open { transform: translateX(0); }
    .sfb-help-head {
      padding: 12px 14px; border-bottom: 1px solid #1e293b;
      display: flex; justify-content: space-between; align-items: center; gap: 8px;
      background: #0f172a;
    }
    .sfb-help-head h2 {
      margin: 0; font-size: 13px; text-transform: uppercase;
      letter-spacing: 0.08em; color: #38bdf8;
    }
    .sfb-help-close {
      background: #1e293b; color: #e2e8f0; border: 1px solid #334155;
      border-radius: 4px; padding: 4px 8px; font-family: inherit; font-size: 11px; cursor: pointer;
    }
    .sfb-help-close:hover { border-color: #38bdf8; }
    .sfb-help-tabs {
      display: flex; gap: 6px; padding: 8px 14px;
      border-bottom: 1px solid #1e293b; background: #0b1120; flex-wrap: wrap;
    }
    .sfb-help-tab {
      font-size: 11px; padding: 4px 10px; border-radius: 4px; font-family: inherit;
      background: #1e293b; color: #94a3b8; border: 1px solid #334155; cursor: pointer;
    }
    .sfb-help-tab.active { background: #0369a1; border-color: #38bdf8; color: #f8fafc; }
    .sfb-help-body { padding: 14px; overflow-y: auto; flex: 1; font-size: 12px; line-height: 1.55; }
    .sfb-help-pane { display: none; }
    .sfb-help-pane.active { display: block; }
    .sfb-help-pane h4 {
      margin: 12px 0 6px 0; font-size: 11px; text-transform: uppercase;
      color: #fbbf24; letter-spacing: 0.06em; border-bottom: 1px solid #1e293b; padding-bottom: 3px;
    }
    .sfb-help-pane h4:first-child { margin-top: 0; }
    .sfb-help-pane ul { margin: 4px 0 8px 0; padding-left: 18px; color: #e2e8f0; }
    .sfb-help-pane li { margin-bottom: 4px; }
    .sfb-ref-table {
      width: 100%; border-collapse: collapse; margin: 6px 0 12px 0; font-size: 11px;
    }
    .sfb-ref-table th, .sfb-ref-table td {
      border: 1px solid #1e293b; padding: 4px 6px; text-align: center;
    }
    .sfb-ref-table th { background: #0f172a; color: #38bdf8; font-weight: bold; }
    .sfb-ref-table td:first-child { text-align: left; color: #94a3b8; font-weight: bold; }
    .sfb-ref-table tr:nth-child(even) td { background: rgba(15, 23, 42, 0.45); }
    .sfb-ref-note { font-size: 11px; color: #94a3b8; margin: 4px 0 10px 0; }
    #sfb-floating-nav {
      position: fixed; bottom: 14px; right: 14px; z-index: 9800;
      display: flex; gap: 8px; align-items: center;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    }
    .sfb-float-btn {
      background: #0369a1; color: #f8fafc; border: 1px solid #38bdf8;
      border-radius: 999px; padding: 7px 12px; font-size: 11px; font-family: inherit;
      text-decoration: none; cursor: pointer; box-shadow: 0 4px 14px rgba(0, 0, 0, 0.45);
    }
    .sfb-float-btn.secondary { background: #1e293b; border-color: #475569; color: #e2e8f0; }
    .sfb-float-btn:hover { filter: brightness(1.12); }
  `;
  document.head.appendChild(style);

  // Inject backdrop + drawer DOM
  const wrapper = document.createElement("div");
  wrapper.innerHTML = `
    <div id="sfb-help-backdrop"></div>
    <section id="sfb-help-drawer" aria-hidden="true">
      <div class="sfb-help-head">
        <h2>Help &amp; Tactical Quick-Reference</h2>
        <button id="sfb-btn-close-help" class="sfb-help-close" type="button">Close (Esc)</button>
      </div>
      <div class="sfb-help-tabs">
        <button class="sfb-help-tab active" data-pane="sfb-pane-ui" type="button">UI Guide</button>
        <button class="sfb-help-tab" data-pane="sfb-pane-phasers" type="button">Phasers</button>
        <button class="sfb-help-tab" data-pane="sfb-pane-heavy" type="button">Photon &amp; Disruptor</button>
        <button class="sfb-help-tab" data-pane="sfb-pane-plasma" type="button">Plasma</button>
        <button class="sfb-help-tab" data-pane="sfb-pane-sop" type="button">SOP &amp; EW</button>
        <button class="sfb-help-tab" data-pane="sfb-pane-dac" type="button">DAC</button>
      </div>

      <div class="sfb-help-body">
        <div id="sfb-pane-ui" class="sfb-help-pane active">
          <h4>Map &amp; Session</h4>
          <ul>
            <li><strong>Pan / Zoom:</strong> Drag anywhere on the hex map to pan; scroll wheel or pinch to zoom.</li>
            <li><strong>Start or Join:</strong> Click <strong>Lobby</strong> to launch a new scenario match or rejoin a saved match. Share the URL or match ID with your opponent.</li>
            <li><strong>Claim Side:</strong> Pick your empire in the <strong>Role</strong> dropdown. In multi-ship games, switch ships with the <strong>Active Unit</strong> dropdown.</li>
          </ul>
          <h4>Turn Phases</h4>
          <ul>
            <li><strong>Phase 1 &middot; Energy Allocation (B3.1):</strong> Set Warp/Impulse movement, Phaser Capacitor, EW (max 6), Reserve, Tractor, DC, Shield Reinforcement, and Heavy/Plasma arming, then click <strong>Lock Energy Allocation</strong>.</li>
            <li><strong>6A &middot; Movement &amp; HET:</strong> Use <strong>Turn L / Fwd / Turn R / Slip L / Slip R</strong>, or pick a facing and click <strong>Execute HET (5)</strong>.</li>
            <li><strong>6B &middot; Seeking Launch:</strong> Select ready drone racks or armed plasma torpedoes and click <strong>Lock Launches</strong>, or <strong>Pass 6B</strong>.</li>
            <li><strong>6D &middot; Direct-Fire &amp; PD:</strong> Select weapons + targets and click <strong>Lock Selected Fire</strong>, or <strong>Lock Pass</strong>. Set <strong>Auto-Pass Range &gt;</strong> to skip empty long-range impulses.</li>
          </ul>
          <h4>Tactical Controls, SSD &amp; Log</h4>
          <ul>
            <li><strong>Maneuvers:</strong> Emergency Decel, Erratic Maneuvers (C10.0), Decloak (G13.2), and Mid-Turn Speed Change (C12.0).</li>
            <li><strong>Systems:</strong> Tractor Beams (max R3), Shuttles / Wild Weasels / Scatter-Packs, Transporters (Raids &amp; T-Bombs, max R5), Labs (Plasma ID), Voluntary Shield Drop, and Damage Control Repair.</li>
            <li><strong>Arc Preview &amp; Log:</strong> Click any unit on the map and press <strong>Check Shot</strong> to inspect range, arc, and facing shield. Filter the Combat Log or export it as <strong>.TXT</strong>.</li>
          </ul>
        </div>

        <div id="sfb-pane-phasers" class="sfb-help-pane">
          <div id="sfb-phaser-note" class="sfb-ref-note">Loading live phaser tables...</div>
          <div id="sfb-phaser-mount"></div>
        </div>

        <div id="sfb-pane-heavy" class="sfb-help-pane">
          <h4>Photon Torpedo (E4.0)</h4>
          <div class="sfb-ref-note">Standard: 2+2 energy, 8 dmg (hold 1) &middot; Overload: +4 energy, 16 dmg (max R8, hold 2) &middot; Proximity: 4 dmg (R9&ndash;30).</div>
          <table class="sfb-ref-table">
            <thead><tr><th>Range</th><th>0&ndash;1</th><th>2</th><th>3&ndash;4</th><th>5&ndash;8</th><th>9&ndash;12</th><th>13&ndash;30</th></tr></thead>
            <tbody>
              <tr><td>Std / Ovl Hit</td><td>1&ndash;6</td><td>1&ndash;5</td><td>1&ndash;4</td><td>1&ndash;3</td><td>1&ndash;2*</td><td>1*</td></tr>
              <tr><td>Proximity Hit</td><td>&mdash;</td><td>&mdash;</td><td>&mdash;</td><td>&mdash;</td><td>1&ndash;4</td><td>1&ndash;3</td></tr>
            </tbody>
          </table>
          <div class="sfb-ref-note">*Overloads cannot fire beyond Range 8.</div>

          <h4>Disruptor Bolt (E3.0)</h4>
          <div class="sfb-ref-note">Standard: 2 energy (1-turn arm) &middot; Overload: 4 energy (max R8). Klingon UIM shifts die roll by &minus;1.</div>
          <table class="sfb-ref-table">
            <thead><tr><th>Range</th><th>0&ndash;1</th><th>2</th><th>3&ndash;4</th><th>5&ndash;8</th><th>9&ndash;15</th><th>16&ndash;22</th><th>23&ndash;30</th></tr></thead>
            <tbody>
              <tr><td>Hit Roll</td><td>1&ndash;5</td><td>1&ndash;5</td><td>1&ndash;5</td><td>1&ndash;4</td><td>1&ndash;4</td><td>1&ndash;3</td><td>1&ndash;2</td></tr>
              <tr><td>Std Damage</td><td>5</td><td>4</td><td>4</td><td>3</td><td>3</td><td>2</td><td>2</td></tr>
              <tr><td>Ovl Damage</td><td>10</td><td>8</td><td>8</td><td>6</td><td>&mdash;</td><td>&mdash;</td><td>&mdash;</td></tr>
            </tbody>
          </table>
        </div>

        <div id="sfb-pane-plasma" class="sfb-help-pane">
          <h4>Plasma Torpedo Warhead Decay (FP1.0)</h4>
          <div class="sfb-ref-note">Damage by hexes traveled after launch (Speed 32). Pseudo-plasmas deal 0 damage (scan with Labs, G4.0).</div>
          <table class="sfb-ref-table">
            <thead><tr><th>Hexes</th><th>0&ndash;5</th><th>6&ndash;10</th><th>11&ndash;12</th><th>13&ndash;15</th><th>16&ndash;18</th><th>19&ndash;20</th><th>21&ndash;25</th><th>26&ndash;30</th></tr></thead>
            <tbody>
              <tr><td>Plasma-F</td><td>20</td><td>15</td><td>10</td><td>5</td><td>&mdash;</td><td>&mdash;</td><td>&mdash;</td><td>&mdash;</td></tr>
              <tr><td>Plasma-G</td><td>20</td><td>20</td><td>15</td><td>15</td><td>10</td><td>5</td><td>&mdash;</td><td>&mdash;</td></tr>
              <tr><td>Plasma-S</td><td>30</td><td>30</td><td>20</td><td>20</td><td>15</td><td>15</td><td>10</td><td>&mdash;</td></tr>
              <tr><td>Plasma-R</td><td>50</td><td>50</td><td>40</td><td>40</td><td>30</td><td>30</td><td>20</td><td>10</td></tr>
            </tbody>
          </table>

          <h4>Plasma Bolt &mdash; Direct Fire (FP5.0)</h4>
          <div class="sfb-ref-note">Deals half the seeking warhead damage for the range bracket.</div>
          <table class="sfb-ref-table">
            <thead><tr><th>Range</th><th>0&ndash;5</th><th>6&ndash;10</th><th>11&ndash;15</th></tr></thead>
            <tbody>
              <tr><td>Hit Roll</td><td>1&ndash;4</td><td>1&ndash;3</td><td>1&ndash;2</td></tr>
            </tbody>
          </table>
        </div>

        <div id="sfb-pane-sop" class="sfb-help-pane">
          <h4>Impulse Sequence of Play (B2.0)</h4>
          <ul>
            <li><strong>Phase 1:</strong> Energy Allocation (secret, simultaneous lock).</li>
            <li><strong>6A:</strong> Ship Movement, HETs, Tactical Maneuvers, and Mid-Turn Speed Changes.</li>
            <li><strong>6B:</strong> Seeking Weapon Launches (Drones, Plasma, Shuttles, Probes).</li>
            <li><strong>6C:</strong> Seeking Weapon &amp; Shuttle Movement, Tractor Locks, and Impacts.</li>
            <li><strong>6D:</strong> Direct-Fire Weapons, Plasma Bolts, and ADD Point Defense.</li>
            <li><strong>6E:</strong> Transporters (Hit-and-Run Raids, T-Bombs), Lab Scans, and Damage Control.</li>
          </ul>
          <h4>Electronic Warfare Shifts (D6.0)</h4>
          <div class="sfb-ref-note">Net ECM = Target ECM &minus; Firer ECCM (max 6 EW per ship). Shifts apply to direct-fire die rolls.</div>
          <table class="sfb-ref-table">
            <thead><tr><th>Net ECM</th><th>0</th><th>1&ndash;2</th><th>3&ndash;5</th><th>6</th></tr></thead>
            <tbody>
              <tr><td>Die Roll Shift</td><td>0</td><td>+1</td><td>+2</td><td>+3</td></tr>
            </tbody>
          </table>
        </div>

        <div id="sfb-pane-dac" class="sfb-help-pane">
          <h4>Damage Allocation Chart (D4.0)</h4>
          <div id="sfb-dac-note" class="sfb-ref-note">Loading live DAC table...</div>
          <div id="sfb-dac-mount"></div>
        </div>
      </div>
    </section>
  `;
  document.body.appendChild(wrapper);

  // Add floating navigation on builder pages (or if no #btn-open-help exists)
  const existingHelpBtn = document.getElementById("btn-open-help");
  if (!isTacticalPage || !existingHelpBtn) {
    const floatNav = document.createElement("div");
    floatNav.id = "sfb-floating-nav";
    if (!isTacticalPage) {
      let backHref = "/";
      try {
        const saved = sessionStorage.getItem("sfb_last_match");
        if (saved) backHref = "/" + saved;
      } catch (_) {}
      const backLink = document.createElement("a");
      backLink.href = backHref;
      backLink.className = "sfb-float-btn secondary";
      backLink.textContent = "← Tactical Map";
      floatNav.appendChild(backLink);
    }
    if (!existingHelpBtn) {
      const floatHelp = document.createElement("button");
      floatHelp.type = "button";
      floatHelp.id = "sfb-float-help-btn";
      floatHelp.className = "sfb-float-btn";
      floatHelp.textContent = "? Help";
      floatNav.appendChild(floatHelp);
    }
    document.body.appendChild(floatNav);
  }

  const drawer = document.getElementById("sfb-help-drawer");
  const backdrop = document.getElementById("sfb-help-backdrop");
  const closeBtn = document.getElementById("sfb-btn-close-help");
  const tabs = drawer.querySelectorAll(".sfb-help-tab");
  const panes = drawer.querySelectorAll(".sfb-help-pane");

  const FALLBACK_PHASERS = {
    PH1: [
      { max_range: 0, damage_by_roll: [9,8,7,6,5,4] }, { max_range: 1, damage_by_roll: [8,7,5,4,4,4] },
      { max_range: 2, damage_by_roll: [7,6,5,4,4,3] }, { max_range: 3, damage_by_roll: [6,5,4,4,4,3] },
      { max_range: 4, damage_by_roll: [5,5,4,4,3,2] }, { max_range: 5, damage_by_roll: [5,4,4,3,3,2] },
      { max_range: 8, damage_by_roll: [4,3,3,2,1,0] }, { max_range: 15, damage_by_roll: [3,2,1,0,0,0] },
      { max_range: 25, damage_by_roll: [2,1,0,0,0,0] }, { max_range: 50, damage_by_roll: [1,1,0,0,0,0] },
      { max_range: 75, damage_by_roll: [1,0,0,0,0,0] }
    ],
    PH2: [
      { max_range: 0, damage_by_roll: [6,6,6,5,5,5] }, { max_range: 1, damage_by_roll: [5,5,4,4,4,3] },
      { max_range: 2, damage_by_roll: [5,4,4,4,3,3] }, { max_range: 3, damage_by_roll: [4,4,4,3,3,3] },
      { max_range: 8, damage_by_roll: [3,2,1,1,0,0] }, { max_range: 15, damage_by_roll: [2,1,1,0,0,0] },
      { max_range: 30, damage_by_roll: [1,1,0,0,0,0] }, { max_range: 50, damage_by_roll: [1,0,0,0,0,0] }
    ],
    PH3: [
      { max_range: 0, damage_by_roll: [4,4,4,4,4,3] }, { max_range: 1, damage_by_roll: [4,4,4,4,3,3] },
      { max_range: 2, damage_by_roll: [4,4,4,3,2,1] }, { max_range: 3, damage_by_roll: [3,2,1,0,0,0] },
      { max_range: 8, damage_by_roll: [1,1,0,0,0,0] }, { max_range: 15, damage_by_roll: [1,0,0,0,0,0] }
    ],
    PH4: [
      { max_range: 3, damage_by_roll: [20,20,20,20,15,15] }, { max_range: 5, damage_by_roll: [20,20,15,15,12,10] },
      { max_range: 6, damage_by_roll: [20,15,12,11,10,9] }, { max_range: 7, damage_by_roll: [15,12,11,10,9,8] },
      { max_range: 8, damage_by_roll: [12,11,10,9,8,7] }, { max_range: 9, damage_by_roll: [10,9,8,8,7,6] },
      { max_range: 10, damage_by_roll: [8,8,7,6,5,5] }, { max_range: 13, damage_by_roll: [6,6,5,4,3,3] },
      { max_range: 17, damage_by_roll: [5,4,4,3,3,2] }, { max_range: 25, damage_by_roll: [4,3,2,1,1,0] },
      { max_range: 40, damage_by_roll: [3,2,1,0,0,0] }, { max_range: 70, damage_by_roll: [2,1,0,0,0,0] },
      { max_range: 100, damage_by_roll: [1,0,0,0,0,0] }
    ]
  };

  function renderPhaserTables(phasersObj, isLive) {
    const mount = document.getElementById("sfb-phaser-mount");
    const note = document.getElementById("sfb-phaser-note");
    note.textContent = isLive
      ? "Live tables loaded from engine data/weapons/phasers.json (Die rolls 1-6)."
      : "Built-in Captain's Basic Set phaser tables (Die rolls 1-6).";

    const titles = {
      PH1: "Type I Phaser (PH-1 · 1 Energy)",
      PH2: "Type II Phaser (PH-2 · 1 Energy)",
      PH3: "Type III Phaser (PH-3 · 0.5 Energy)",
      PH4: "Type IV Phaser (PH-4 · Base Heavy)"
    };

    let html = "";
    for (const key of ["PH1", "PH2", "PH3", "PH4"]) {
      const rows = phasersObj[key];
      if (!Array.isArray(rows)) continue;
      html += `<h4>${titles[key] || key}</h4><table class="sfb-ref-table"><thead><tr><th>Range</th>`;
      let prev = 0;
      const labels = rows.map((r, i) => {
        const label = i === 0
          ? (r.max_range === 0 ? "0" : `0-${r.max_range}`)
          : (r.max_range === prev ? `${r.max_range}` : `${prev}-${r.max_range}`);
        prev = r.max_range + 1;
        return label;
      });
      labels.forEach(l => { html += `<th>${l}</th>`; });
      html += `</tr></thead><tbody>`;
      for (let die = 0; die < 6; die++) {
        html += `<tr><td>Roll ${die + 1}</td>`;
        rows.forEach(r => {
          const dmg = r.damage_by_roll[die];
          html += `<td>${dmg === 0 ? "&mdash;" : dmg}</td>`;
        });
        html += `</tr>`;
      }
      html += `</tbody></table>`;
    }
    mount.innerHTML = html;
  }

  function formatDacSystem(item) {
    if (typeof item === "string") return item.replace(/_/g, " ").toUpperCase();
    if (item && typeof item === "object") {
      return String(item.system || item.type || item.name || JSON.stringify(item))
        .replace(/_/g, " ")
        .toUpperCase();
    }
    return String(item);
  }

  function renderDacTable(dacRaw) {
    const mount = document.getElementById("sfb-dac-mount");
    const note = document.getElementById("sfb-dac-note");
    if (!dacRaw) {
      note.textContent = "Could not load data/dac.json from /api/reference.";
      return;
    }

    const source = dacRaw.rolls || dacRaw.table || dacRaw.dac || dacRaw;
    let entries = [];
    if (Array.isArray(source)) {
      entries = source.map(row => [
        String(row.roll ?? row.die ?? ""),
        row.order || row.systems || row.targets || []
      ]);
    } else if (source && typeof source === "object") {
      entries = Object.entries(source)
        .filter(([k]) => /^\d+$/.test(k))
        .sort((a, b) => Number(a[0]) - Number(b[0]));
    }

    if (!entries.length) {
      note.textContent = "Loaded data/dac.json:";
      mount.innerHTML = `<pre style="font-size:10px;white-space:pre-wrap;color:#94a3b8;">${JSON.stringify(dacRaw, null, 2)}</pre>`;
      return;
    }

    note.textContent = "Live chart loaded from engine data/dac.json (2d6 roll, left-to-right allocation order).";
    let html = `<table class="sfb-ref-table"><thead><tr><th style="width:52px;">2d6</th><th style="text-align:left;">Allocation Order</th></tr></thead><tbody>`;
    for (const [roll, list] of entries) {
      const chain = Array.isArray(list) ? list.map(formatDacSystem).join(" &rarr; ") : String(list);
      html += `<tr><td>${roll}</td><td style="text-align:left;line-height:1.45;">${chain}</td></tr>`;
    }
    html += `</tbody></table>`;
    mount.innerHTML = html;
  }

  let loaded = false;
  async function loadReference() {
    if (loaded) return;
    loaded = true;
    try {
      const res = await fetch("/api/reference");
      if (res.ok) {
        const data = await res.json();
        renderPhaserTables(data && data.phasers ? data.phasers : FALLBACK_PHASERS, Boolean(data && data.phasers));
        renderDacTable(data ? data.dac : null);
        return;
      }
    } catch (_) {}
    renderPhaserTables(FALLBACK_PHASERS, false);
    renderDacTable(null);
  }

  function setOpen(show) {
    drawer.classList.toggle("open", show);
    backdrop.classList.toggle("open", show);
    drawer.setAttribute("aria-hidden", show ? "false" : "true");
    if (show) loadReference();
  }

  document.getElementById("btn-open-help")?.addEventListener("click", () => setOpen(true));
  document.getElementById("sfb-float-help-btn")?.addEventListener("click", () => setOpen(true));
  closeBtn.addEventListener("click", () => setOpen(false));
  backdrop.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && drawer.classList.contains("open")) setOpen(false);
  });

  tabs.forEach(tab => {
    tab.addEventListener("click", () => {
      tabs.forEach(t => t.classList.remove("active"));
      panes.forEach(p => p.classList.remove("active"));
      tab.classList.add("active");
      document.getElementById(tab.dataset.pane)?.classList.add("active");
    });
  });
})();