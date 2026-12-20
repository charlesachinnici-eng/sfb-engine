(() => {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const ALL_ARCS = ["FA", "FX", "LS", "RS", "RA", "L", "R", "LF", "RF", "LR", "RR", "360"];
  const WEAPON_TYPES = ["PH1", "PH2", "PH3", "PHOTON", "DISRUPTOR", "DRONE_RACK", "ADD", "PLASMA_F", "PLASMA_G", "PLASMA_S", "PLASMA_R"];

  const templateSelect = document.getElementById("template-select");
  const weaponsList = document.getElementById("weapons-list");
  const jsonPreview = document.getElementById("json-preview");
  const statusMsg = document.getElementById("status-msg");
  const ssdPreview = document.getElementById("ssd-preview");

  const inputs = {
    id: document.getElementById("ship-id"),
    name: document.getElementById("ship-name"),
    empire: document.getElementById("ship-empire"),
    size_class: document.getElementById("ship-size"),
    move_cost: document.getElementById("ship-movecost"),
    turn_mode: document.getElementById("ship-turnmode"),
    breakdown: document.getElementById("ship-breakdown"),
    armor: document.getElementById("ship-armor"),
    lwarp: document.getElementById("pwr-lwarp"),
    cwarp: document.getElementById("pwr-cwarp"),
    rwarp: document.getElementById("pwr-rwarp"),
    imp: document.getElementById("pwr-imp"),
    react: document.getElementById("pwr-react"),
    bat: document.getElementById("pwr-bat"),
    cloak: document.getElementById("trk-cloak"),
    bp: document.getElementById("trk-bp"),
    tbomb: document.getElementById("trk-tbomb"),
    sh1: document.getElementById("sh-1"),
    sh2: document.getElementById("sh-2"),
    sh3: document.getElementById("sh-3"),
    sh4: document.getElementById("sh-4"),
    sh5: document.getElementById("sh-5"),
    sh6: document.getElementById("sh-6"),
    fhull: document.getElementById("sys-fhull"),
    ahull: document.getElementById("sys-ahull"),
    bridge: document.getElementById("sys-bridge"),
    aux: document.getElementById("sys-aux"),
    ebridge: document.getElementById("sys-ebridge"),
    trans: document.getElementById("sys-trans"),
    trac: document.getElementById("sys-trac"),
    labs: document.getElementById("sys-labs"),
    shut: document.getElementById("sys-shut"),
    excess: document.getElementById("sys-excess"),
  };

  let state = {
    schema_version: "1.0",
    ship_id: "custom_ship",
    name: "Custom Cruiser",
    empire: "Federation",
    size_class: 3,
    move_cost: "1",
    turn_mode: "C",
    breakdown_rating: 5,
    armor_boxes: 0,
    power: { warp_engines: { left_warp: 12, right_warp: 12 }, impulse: 4, reactors: 0, batteries: 4 },
    shields: { 1: 24, 2: 20, 3: 16, 4: 18, 5: 16, 6: 20 },
    systems: {
      fwd_hull: 10, aft_hull: 6, bridge: 2, aux_con: 2, emer_bridge: 1,
      transporters: 3, tractors: 2, labs: 6, shuttles: 2, excess_damage: 6,
      damage_control_track: [4, 4, 2, 2, 2, 0],
    },
    weapons: [],
    secret_tracks: { boarding_parties: 10, t_bombs: 4 },
  };

  function defaultAmmoForType(type) {
    if (type === "ADD") return 6;
    if (type === "DRONE_RACK") return 4;
    return null;
  }

  function normalizeWeapon(raw, index = 0) {
    const type = WEAPON_TYPES.includes(raw.type) ? raw.type : "PH1";
    const arcs = Array.isArray(raw.arcs) && raw.arcs.length
      ? raw.arcs
      : (type === "ADD" ? ["360"] : ["FA"]);
    const ammoCapacity = raw.ammo_capacity != null
      ? Number(raw.ammo_capacity)
      : defaultAmmoForType(type);

    return {
      id: raw.id || `${type.toLowerCase()}_${index + 1}`,
      type,
      arcs,
      requires_warp_power: Boolean(raw.requires_warp_power),
      ...(ammoCapacity != null ? { ammo_capacity: ammoCapacity } : {}),
    };
  }

  function applyToForm(tpl) {
    state = {
      ...tpl,
      power: {
        warp_engines: { ...(tpl.power?.warp_engines || {}) },
        impulse: tpl.power?.impulse ?? 0,
        reactors: tpl.power?.reactors ?? 0,
        batteries: tpl.power?.batteries ?? 0,
      },
      shields: { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0, ...(tpl.shields || {}) },
      systems: { ...(tpl.systems || {}) },
      weapons: (tpl.weapons || []).map((w, i) => normalizeWeapon(w, i)),
      secret_tracks: { ...(tpl.secret_tracks || {}) },
    };

    inputs.id.value = state.ship_id || "";
    inputs.name.value = state.name || "";
    inputs.empire.value = state.empire || "";
    inputs.size_class.value = state.size_class ?? 3;
    inputs.move_cost.value = String(state.move_cost ?? "1");
    inputs.turn_mode.value = state.turn_mode || state.turn_mode_category || "C";
    inputs.breakdown.value = state.breakdown_rating ?? 5;
    inputs.armor.value = state.armor_boxes ?? 0;

    const we = state.power.warp_engines;
    inputs.lwarp.value = we.left_warp ?? 0;
    inputs.cwarp.value = we.center_warp ?? 0;
    inputs.rwarp.value = we.right_warp ?? 0;
    inputs.imp.value = state.power.impulse ?? 0;
    inputs.react.value = state.power.reactors ?? 0;
    inputs.bat.value = state.power.batteries ?? 0;

    inputs.cloak.value = state.secret_tracks.cloak_cost ?? 0;
    inputs.bp.value = state.secret_tracks.boarding_parties ?? 10;
    inputs.tbomb.value = state.secret_tracks.t_bombs ?? 4;

    for (let s = 1; s <= 6; s++) inputs[`sh${s}`].value = state.shields[s] ?? 0;

    const sys = state.systems;
    inputs.fhull.value = sys.fwd_hull ?? 0;
    inputs.ahull.value = sys.aft_hull ?? 0;
    inputs.bridge.value = sys.bridge ?? 0;
    inputs.aux.value = sys.aux_con ?? 0;
    inputs.ebridge.value = sys.emer_bridge ?? 0;
    inputs.trans.value = sys.transporters ?? 0;
    inputs.trac.value = sys.tractors ?? 0;
    inputs.labs.value = sys.labs ?? 0;
    inputs.shut.value = sys.shuttles ?? 0;
    inputs.excess.value = sys.excess_damage ?? 0;

    renderWeapons();
    syncJsonAndPreview();
  }

  function readFromForm() {
    const warpEngines = {};
    const lw = Number(inputs.lwarp.value || 0);
    const cw = Number(inputs.cwarp.value || 0);
    const rw = Number(inputs.rwarp.value || 0);
    if (lw > 0) warpEngines.left_warp = lw;
    if (cw > 0) warpEngines.center_warp = cw;
    if (rw > 0) warpEngines.right_warp = rw;

    const secretTracks = { ...(state.secret_tracks || {}) };
    const cloakCost = Number(inputs.cloak.value || 0);
    if (cloakCost > 0) secretTracks.cloak_cost = cloakCost;
    else delete secretTracks.cloak_cost;
    secretTracks.boarding_parties = Number(inputs.bp.value ?? 10);
    secretTracks.t_bombs = Number(inputs.tbomb.value ?? 4);

    const sys = { ...(state.systems || {}) };
    sys.fwd_hull = Number(inputs.fhull.value || 0);
    sys.aft_hull = Number(inputs.ahull.value || 0);
    sys.bridge = Number(inputs.bridge.value || 0);
    sys.aux_con = Number(inputs.aux.value || 0);
    sys.emer_bridge = Number(inputs.ebridge.value || 0);
    sys.transporters = Number(inputs.trans.value || 0);
    sys.tractors = Number(inputs.trac.value || 0);
    sys.labs = Number(inputs.labs.value || 0);
    sys.shuttles = Number(inputs.shut.value || 0);
    sys.excess_damage = Number(inputs.excess.value || 0);

    return {
      schema_version: "1.0",
      ship_id: inputs.id.value.trim(),
      name: inputs.name.value.trim(),
      empire: inputs.empire.value.trim(),
      size_class: Number(inputs.size_class.value || 3),
      move_cost: inputs.move_cost.value.trim() || "1",
      turn_mode: inputs.turn_mode.value.trim().toUpperCase() || "C",
      breakdown_rating: Number(inputs.breakdown.value || 5),
      armor_boxes: Number(inputs.armor.value || 0),
      power: {
        warp_engines: warpEngines,
        impulse: Number(inputs.imp.value || 0),
        reactors: Number(inputs.react.value || 0),
        batteries: Number(inputs.bat.value || 0),
      },
      shields: {
        1: Number(inputs.sh1.value || 0),
        2: Number(inputs.sh2.value || 0),
        3: Number(inputs.sh3.value || 0),
        4: Number(inputs.sh4.value || 0),
        5: Number(inputs.sh5.value || 0),
        6: Number(inputs.sh6.value || 0),
      },
      systems: sys,
      weapons: state.weapons.map((w, i) => normalizeWeapon(w, i)),
      secret_tracks: secretTracks,
    };
  }

  function renderWeapons() {
    weaponsList.innerHTML = "";
    state.weapons.forEach((w, idx) => {
      const card = document.createElement("div");
      card.className = "wpn-card";

      const top = document.createElement("div");
      top.className = "wpn-top";

      const idInp = document.createElement("input");
      idInp.type = "text";
      idInp.value = w.id;
      idInp.style.width = "105px";
      idInp.addEventListener("change", () => {
        w.id = idInp.value.trim();
        syncJsonAndPreview();
      });

      const typeSel = document.createElement("select");
      WEAPON_TYPES.forEach((t) => {
        const opt = document.createElement("option");
        opt.value = t;
        opt.textContent = t === "ADD" ? "ADD (Point Defense)" : t;
        if (t === w.type) opt.selected = true;
        typeSel.appendChild(opt);
      });

      const ammoInp = document.createElement("input");
      ammoInp.type = "number";
      ammoInp.min = "1";
      ammoInp.max = "30";
      ammoInp.title = "Ammo Capacity";
      ammoInp.style.width = "64px";
      const showAmmo = w.type === "ADD" || w.type === "DRONE_RACK";
      ammoInp.style.display = showAmmo ? "inline-block" : "none";
      ammoInp.value = w.ammo_capacity ?? defaultAmmoForType(w.type) ?? 6;
      ammoInp.addEventListener("change", () => {
        w.ammo_capacity = Math.max(1, Number(ammoInp.value || 6));
        syncJsonAndPreview();
      });

      typeSel.addEventListener("change", () => {
        w.type = typeSel.value;
        if (w.type === "ADD") {
          w.arcs = ["360"];
          w.ammo_capacity = w.ammo_capacity ?? 6;
        } else if (w.type === "DRONE_RACK") {
          w.ammo_capacity = w.ammo_capacity ?? 4;
        } else {
          delete w.ammo_capacity;
        }
        renderWeapons();
        syncJsonAndPreview();
      });

      const delBtn = document.createElement("button");
      delBtn.className = "small danger-btn";
      delBtn.textContent = "Remove";
      delBtn.addEventListener("click", () => {
        state.weapons.splice(idx, 1);
        renderWeapons();
        syncJsonAndPreview();
      });

      top.append(idInp, typeSel, ammoInp, delBtn);

      const arcRow = document.createElement("div");
      arcRow.className = "arc-box";
      ALL_ARCS.forEach((arc) => {
        const lbl = document.createElement("label");
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = w.arcs.includes(arc);
        cb.addEventListener("change", () => {
          if (cb.checked && !w.arcs.includes(arc)) w.arcs.push(arc);
          if (!cb.checked) w.arcs = w.arcs.filter((a) => a !== arc);
          syncJsonAndPreview();
        });
        lbl.append(cb, arc);
        arcRow.appendChild(lbl);
      });

      card.append(top, arcRow);
      weaponsList.appendChild(card);
    });
  }

  function renderPreviewSvg(tpl) {
    ssdPreview.innerHTML = "";
    const addText = (x, y, txt, fill = "var(--text)", size = 10, bold = false) => {
      const el = document.createElementNS(SVG_NS, "text");
      el.setAttribute("x", x);
      el.setAttribute("y", y);
      el.setAttribute("fill", fill);
      el.setAttribute("font-size", size);
      if (bold) el.setAttribute("font-weight", "bold");
      el.textContent = txt;
      ssdPreview.appendChild(el);
    };

    const warpTotal = Object.values(tpl.power?.warp_engines || {}).reduce((a, b) => a + b, 0);
    const addCount = (tpl.weapons || []).filter((w) => w.type === "ADD").length;
    addText(10, 18, `${tpl.name || "Ship"} (${tpl.empire || "Unknown"}) · Size ${tpl.size_class}`, "var(--accent)", 11, true);
    addText(10, 34, `Warp: ${warpTotal} · Imp: ${tpl.power?.impulse ?? 0} · Bat: ${tpl.power?.batteries ?? 0}`, "var(--warn)", 9.5);
    addText(10, 48, `Shields: ${[1, 2, 3, 4, 5, 6].map((s) => `#${s}:${tpl.shields?.[s] ?? 0}`).join(" ")}`, "var(--planet-edge)", 9);
    addText(10, 62, `Weapons: ${tpl.weapons?.length ?? 0} (ADD racks: ${addCount}) · BP: ${tpl.secret_tracks?.boarding_parties ?? 0} · TB: ${tpl.secret_tracks?.t_bombs ?? 0}`, "var(--ok)", 9);
  }

  function syncJsonAndPreview() {
    const obj = readFromForm();
    jsonPreview.value = JSON.stringify(obj, null, 2);
    renderPreviewSvg(obj);
  }

  async function refreshTemplateList() {
    const res = await fetch("/api/ships");
    if (!res.ok) return;
    const list = (await res.json()).ships || [];
    templateSelect.innerHTML = list.map((s) => `<option value="${s.ship_id}">${s.name} (${s.ship_id})</option>`).join("");
  }

  async function loadSelectedTemplate() {
    const id = templateSelect.value;
    if (!id) return;
    const res = await fetch(`/api/ships/${encodeURIComponent(id)}`);
    if (!res.ok) return;
    applyToForm(await res.json());
    statusMsg.className = "msg-ok";
    statusMsg.textContent = `Loaded ${id}.`;
  }

  async function validateCurrent() {
    let payload;
    try {
      payload = JSON.parse(jsonPreview.value);
    } catch (err) {
      statusMsg.className = "msg-err";
      statusMsg.textContent = `Invalid JSON: ${err.message}`;
      return null;
    }
    const res = await fetch("/api/ships/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok || data.valid === false) {
      statusMsg.className = "msg-err";
      statusMsg.textContent = `Validation failed: ${JSON.stringify(data.detail || data.errors || data)}`;
      return null;
    }
    statusMsg.className = "msg-ok";
    statusMsg.textContent = "Template valid.";
    return payload;
  }

  async function saveCurrent() {
    const payload = await validateCurrent();
    if (!payload) return;
    const res = await fetch("/api/ships", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      statusMsg.className = "msg-err";
      statusMsg.textContent = `Save failed: ${JSON.stringify(data.detail || data)}`;
      return;
    }
    statusMsg.className = "msg-ok";
    statusMsg.textContent = `Saved ${payload.ship_id}.`;
    await refreshTemplateList();
  }

  Object.values(inputs).forEach((el) => el.addEventListener("change", syncJsonAndPreview));

  document.getElementById("btn-load-tpl").addEventListener("click", loadSelectedTemplate);
  document.getElementById("btn-new-tpl").addEventListener("click", () => {
    applyToForm({
      schema_version: "1.0",
      ship_id: `custom_${Date.now().toString().slice(-4)}`,
      name: "New Cruiser",
      empire: "Federation",
      size_class: 3,
      move_cost: "1",
      turn_mode: "C",
      breakdown_rating: 5,
      armor_boxes: 0,
      power: { warp_engines: { left_warp: 12, right_warp: 12 }, impulse: 4, reactors: 0, batteries: 4 },
      shields: { 1: 24, 2: 20, 3: 16, 4: 18, 5: 16, 6: 20 },
      systems: {
        fwd_hull: 10, aft_hull: 6, bridge: 2, aux_con: 2, emer_bridge: 1,
        transporters: 3, tractors: 2, labs: 6, shuttles: 2, excess_damage: 6,
        damage_control_track: [4, 4, 2, 2, 2, 0],
      },
      weapons: [{ id: "add_1", type: "ADD", arcs: ["360"], ammo_capacity: 6 }],
      secret_tracks: { boarding_parties: 10, t_bombs: 4 },
    });
  });

  document.getElementById("btn-add-wpn").addEventListener("click", () => {
    const nextIdx = state.weapons.length + 1;
    state.weapons.push({ id: `add_${nextIdx}`, type: "ADD", arcs: ["360"], ammo_capacity: 6 });
    renderWeapons();
    syncJsonAndPreview();
  });

  document.getElementById("btn-validate").addEventListener("click", validateCurrent);
  document.getElementById("btn-save").addEventListener("click", saveCurrent);

  refreshTemplateList().then(() => {
    applyToForm(state);
  });
})();