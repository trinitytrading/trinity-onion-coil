(function () {
  var token = document.querySelector('meta[name="fleet-token"]').getAttribute("content");
  var state = null;
  var selected = { ship: "S1", side: "long", coil: 1 };

  function api(path, body) {
    var opt = { headers: { "X-Fleet-Token": token } };
    if (body) {
      opt.method = "POST";
      opt.headers["Content-Type"] = "application/json";
      opt.body = JSON.stringify(body);
    }
    return fetch(path, opt).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, status: r.status, body: j }; }); });
  }

  function $(id) { return document.getElementById(id); }

  function currentPath() {
    var arm = $("path-armada");
    return arm && arm.checked ? "armada" : "vanguard";
  }

  function renderTabs() {
    var tabs = $("coil-tabs");
    tabs.innerHTML = "";
    (state.ships || []).forEach(function (ship) {
      ["long", "short_v2"].forEach(function (side) {
        var coils = ((ship.nested || {})[side]) || [];
        coils.forEach(function (c) {
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className = "tab";
          btn.setAttribute("role", "tab");
          var id = ship.name + "-" + side + "-" + c.id;
          btn.id = "tab-" + id;
          var label = ship.name + " " + (side === "long" ? "Long" : "short_v2") + " #" + c.id;
          btn.textContent = label;
          btn.setAttribute("aria-label", label + " " + c.status);
          var on = selected.ship === ship.name && selected.side === side && selected.coil === c.id;
          btn.setAttribute("aria-selected", on ? "true" : "false");
          btn.addEventListener("click", function () {
            selected = { ship: ship.name, side: side, coil: c.id };
            renderTabs();
            renderDetail();
          });
          tabs.appendChild(btn);
        });
      });
    });
  }

  function renderDetail() {
    var ship = (state.ships || []).filter(function (s) { return s.name === selected.ship; })[0];
    if (!ship) {
      $("coil-detail").textContent = "No ship selected.";
      return;
    }
    var coils = ((ship.nested || {})[selected.side]) || [];
    var coil = coils.filter(function (c) { return c.id === selected.coil; })[0] || coils[0];
    var fund = ship.funding || {};
    $("coil-detail").textContent =
      ship.name + " · $" + ship.symbol + " · mint decimals " + ship.decimals +
      " · " + (selected.side === "long" ? "Long coil" : "short_v2 coil") +
      " #" + (coil ? coil.id : "?") + " · status " + (coil ? coil.status : "n/a") +
      " · layers " + (coil ? coil.layers : 0) +
      " · funding 50/50 USDC $" + (fund.long_usdc || "?") + " + spot $" + (fund.short_spot_usd || "?") +
      (coil && coil.status === "parked" ? " · parked: you can spawn a nested onion" : "");
  }

  function renderTape() {
    var body = $("tape-body");
    body.innerHTML = "";
    var rows = state.tape || [];
    if (!rows.length) {
      body.innerHTML = "<tr><td colspan='6'>No closed trades yet.</td></tr>";
      return;
    }
    rows.slice().reverse().forEach(function (r) {
      var tr = document.createElement("tr");
      var scan = r.solscan || (r.sig ? ("https://solscan.io/tx/" + r.sig) : "dry-run — no tx");
      var scanCell;
      if (r.sig && String(scan).indexOf("http") === 0) {
        scanCell = "<a href='" + scan + "' target='_blank' rel='noopener'>solscan</a>";
      } else {
        scanCell = "dry-run — no tx";
      }
      tr.innerHTML =
        "<td>$" + (r.symbol || "") + "</td>" +
        "<td>" + (r.ship || "") + "</td>" +
        "<td>" + (r.side || "") + "</td>" +
        "<td>" + (r.profit_usd != null ? r.profit_usd : "") + "</td>" +
        "<td>" + (r.fee_usd != null ? r.fee_usd : "") + "</td>" +
        "<td>" + scanCell + "</td>";
      body.appendChild(tr);
    });
  }

  function renderOnboard() {
    var ob = state.onboarding || {};
    var fund = ob.funding || {};
    var alloc = ob.allocation || {};
    $("onboard-prompt").textContent = fund.prompt || "Fund the wallet(s), then click Deploy Fleet.";
    $("fund-target").textContent = "$" + (fund.target_usd != null ? fund.target_usd : (ob.target_usd || 20));
    $("fund-live").textContent = "$" + (fund.live_total_usd != null ? fund.live_total_usd : 0);
    $("fund-shortfall").textContent = "$" + (fund.shortfall_usd != null ? fund.shortfall_usd : 0);
    $("btn-deploy").disabled = !fund.deploy_ready || !state.keys_backed_up;
    var body = $("funding-body");
    body.innerHTML = "";
    var rows = fund.ships || [];
    if (!rows.length) {
      body.innerHTML = "<tr><td colspan='5'>Set public addresses in config.fleet.json, then fund the target.</td></tr>";
    } else {
      rows.forEach(function (r) {
        var tr = document.createElement("tr");
        tr.innerHTML =
          "<td>" + (r.ship || "") + "</td>" +
          "<td class='mono'>" + (r.address || "address not set") + "</td>" +
          "<td>$" + (r.target_usd != null ? r.target_usd : "") + "</td>" +
          "<td>$" + (r.live_usd != null ? r.live_usd : "0") + "</td>" +
          "<td class='" + (r.funded ? "ok" : "bad") + "'>" + (r.funded ? "funded" : "needs funding") + "</td>";
        body.appendChild(tr);
      });
    }
    $("alloc-summary").textContent =
      (alloc.path_name || "Fleet") + " · " + (alloc.ship_count || "?") + " ships · 50/50 $" +
      (alloc.long_usdc_per_ship || "?") + " USDC + $" + (alloc.short_spot_per_ship || "?") +
      " spot per ship · SOL gas " + (alloc.sol_gas_per_ship || 0.02) +
      " · STRCx $" + (alloc.strcx_usd || 0) +
      (alloc.scaled_proportionally ? " · scaled x" + alloc.scale : "");
    $("scale-note").textContent = alloc.horizontal_rule || $("scale-note").textContent;
    var banner = $("armada-banner");
    var unlock = ob.unlock || {};
    if (unlock.armada_recommended) {
      banner.classList.remove("hidden");
      $("armada-banner-text").textContent = unlock.banner;
    } else {
      banner.classList.add("hidden");
    }
    var nextId = ((ob.horizontal || {}).next_fleet_id) || 2;
    $("btn-spawn-fleet").textContent = "Spawn Fleet #" + nextId;
    $("btn-spawn-fleet").setAttribute("aria-label", "Spawn Fleet #" + nextId);
  }

  function render() {
    $("mode-chip").textContent = (state.mode || "dry-run").toUpperCase();
    var path = ((state.onboarding || {}).path) || (state.phase === 2 ? "armada" : "vanguard");
    $("phase-chip").textContent = path === "armada" ? "Phase 2 · 30-Ship Armada" : "Phase 1 · 3-Ship Vanguard";
    $("status-line").textContent = (state.demo ? "Demo data. " : "") + "Dry-run is ON. Live stays locked.";
    var res = state.reserves || {};
    $("usdc-liquid").textContent = res.usdc_liquid != null ? ("$" + res.usdc_liquid) : "—";
    var sx = res.strcx || {};
    $("strcx-usd").textContent = sx.strcx_usd != null ? ("$" + sx.strcx_usd) : "—";
    renderOnboard();
    renderWallets();
    renderGuards();
    renderTabs();
    renderDetail();
    renderTape();
  }

  function renderWallets() {
    var body = $("wallet-body");
    body.innerHTML = "";
    var rows = state.wallets || [];
    if (!rows.length) {
      body.innerHTML = "<tr><td colspan='4'>Generate wallets or import public addresses to begin.</td></tr>";
    } else {
      rows.forEach(function (r) {
        var tr = document.createElement("tr");
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn";
        btn.textContent = "Reveal / Copy Base58 Private Key";
        btn.setAttribute("aria-label", "Reveal or copy Base58 private key for " + r.ship);
        btn.disabled = !r.has_local_key;
        btn.addEventListener("click", function () { revealKey(r.ship, btn); });
        tr.innerHTML =
          "<td>" + (r.ship || "") + "</td>" +
          "<td class='mono'>" + (r.address || "address not set") + "</td>" +
          "<td class='mono key-mask'>" + (r.masked_key || "••••") + "</td>" +
          "<td></td>";
        tr.lastChild.appendChild(btn);
        body.appendChild(tr);
      });
    }
    $("backup-confirm").checked = !!state.keys_backed_up;
  }

  function renderGuards() {
    var gas = state.gas_guard || {};
    var banner = $("gas-banner");
    if (gas.pause_new_layers) {
      banner.classList.remove("hidden");
      banner.classList.add("gas");
      $("gas-banner-text").textContent = gas.banner;
    } else {
      banner.classList.add("hidden");
    }
    var rpc = state.rpc || {};
    if (rpc.display && !$("rpc-url").value) {
      $("rpc-url").placeholder = rpc.display || $("rpc-url").placeholder;
    }
  }

  function revealKey(ship, btn) {
    api("/api/wallet-reveal", { ship: ship }).then(function (res) {
      if (!res.ok) {
        $("status-line").textContent = (res.body && res.body.error) || "Could not reveal key.";
        return;
      }
      var secret = res.body.secret_base58 || "";
      var cell = btn.parentNode.previousSibling;
      cell.textContent = secret;
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(secret);
      }
      btn.textContent = "Copied · hides in 30s";
      setTimeout(function () {
        cell.textContent = "••••••••••••••••";
        btn.textContent = "Reveal / Copy Base58 Private Key";
      }, 30000);
    });
  }

  function refresh() {
    return api("/api/state").then(function (res) {
      if (!res.ok) {
        $("status-line").textContent = "Could not read fleet state.";
        return;
      }
      state = res.body;
      if (state.onboarding && state.onboarding.path === "armada") {
        $("path-armada").checked = true;
      } else if ($("path-vanguard")) {
        $("path-vanguard").checked = true;
      }
      render();
    });
  }

  function afterAction(res, fallback) {
    var note = (res.body && (res.body.note || res.body.error)) || fallback;
    $("status-line").textContent = note;
    return refresh().then(function () {
      $("status-line").textContent = note;
    });
  }

  $("btn-dry-run").addEventListener("click", function () {
    api("/api/action", { action: "dry-run" }).then(function (res) {
      afterAction(res, "Dry-run cycle complete — no tx.");
    });
  });
  $("btn-spawn").addEventListener("click", function () {
    api("/api/action", { action: "spawn-nested", ship: selected.ship, side: selected.side }).then(function (res) {
      if (res.body && res.body.spawned && res.body.spawned.id) {
        selected.coil = res.body.spawned.id;
      }
      afterAction(res, "Nested onion spawn requested.");
    });
  });
  $("btn-pause").addEventListener("click", function () {
    api("/api/action", { action: "pause-nested", ship: selected.ship, side: selected.side, coil: selected.coil }).then(function (res) {
      afterAction(res, "Inner coil paused.");
    });
  });
  $("btn-plan").addEventListener("click", function () {
    api("/api/action", { action: "plan" }).then(function (res) {
      $("status-line").textContent = "Phase 1 plan ready: " + ((res.body && res.body.ship_count) || 3) + " ships, dry-run.";
    });
  });
  $("btn-refresh-funding").addEventListener("click", function () {
    api("/api/action", { action: "fund-check", path: currentPath() }).then(function (res) {
      afterAction(res, "Balance check refreshed.");
    });
  });
  $("btn-sim-fund").addEventListener("click", function () {
    api("/api/action", { action: "simulate-fund", path: currentPath() }).then(function (res) {
      afterAction(res, "Dry-run funding recorded. You can Deploy Fleet.");
    });
  });
  $("btn-deploy").addEventListener("click", function () {
    api("/api/action", { action: "deploy", path: currentPath() }).then(function (res) {
      afterAction(res, "Deploy Fleet complete — dry-run, no tx.");
    });
  });
  $("btn-spawn-fleet").addEventListener("click", function () {
    api("/api/action", { action: "spawn-fleet", path: currentPath() }).then(function (res) {
      afterAction(res, "Horizontal fleet recommendation ready.");
    });
  });
  $("btn-choose-armada").addEventListener("click", function () {
    $("path-armada").checked = true;
    api("/api/action", { action: "choose-path", path: "armada" }).then(function (res) {
      afterAction(res, "Armada path selected. Fund ~$90, then Deploy Fleet.");
    });
  });
  $("path-vanguard").addEventListener("change", function () {
    api("/api/action", { action: "choose-path", path: "vanguard" }).then(refresh);
  });
  $("path-armada").addEventListener("change", function () {
    api("/api/action", { action: "choose-path", path: "armada" }).then(refresh);
  });
  $("btn-generate-wallets").addEventListener("click", function () {
    api("/api/action", { action: "generate-wallets", path: currentPath() }).then(function (res) {
      afterAction(res, "Fresh wallets generated locally. Back them up offline.");
    });
  });
  $("btn-import-addresses").addEventListener("click", function () {
    var raw = window.prompt("Paste public addresses, one per line as SHIP=ADDRESS. Private keys are not accepted here.");
    if (!raw) return;
    var addresses = {};
    raw.split(/\n+/).forEach(function (line) {
      var parts = line.split("=");
      if (parts.length >= 2) addresses[parts[0].trim()] = parts.slice(1).join("=").trim();
    });
    api("/api/action", { action: "import-addresses", path: currentPath(), addresses: addresses }).then(function (res) {
      afterAction(res, "Public addresses saved.");
    });
  });
  $("btn-download-backup").addEventListener("click", function () {
    fetch("/api/wallet-backup", { headers: { "X-Fleet-Token": token } }).then(function (r) {
      if (!r.ok) return r.json().then(function (j) { throw new Error(j.error || "backup failed"); });
      return r.blob();
    }).then(function (blob) {
      var a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "trinity-fleet-wallet-backup.json";
      a.click();
      $("status-line").textContent = "Backup downloaded locally. Store it offline. Keys never left 127.0.0.1.";
    }).catch(function (e) {
      $("status-line").textContent = e.message || "Backup failed.";
    });
  });
  $("backup-confirm").addEventListener("change", function () {
    api("/api/action", { action: "confirm-backup", confirmed: $("backup-confirm").checked }).then(function (res) {
      afterAction(res, "Backup confirmation saved.");
    });
  });
  $("btn-save-rpc").addEventListener("click", function () {
    api("/api/action", { action: "save-rpc", rpc_url: $("rpc-url").value }).then(function (res) {
      afterAction(res, "RPC saved locally.");
    });
  });

  var simState = null;
  var playTimer = null;

  function showPanel(name) {
    ["onboard", "coils", "tape", "sim"].forEach(function (p) {
      var panel = $("panel-" + p);
      var tab = $("tab-" + p);
      if (panel) panel.classList.toggle("hidden", p !== name);
      if (tab) tab.setAttribute("aria-selected", p === name ? "true" : "false");
    });
  }

  document.querySelectorAll("#page-tabs .tab").forEach(function (btn) {
    btn.addEventListener("click", function () { showPanel(btn.getAttribute("data-panel")); });
  });

  var optimizedCandidate = null;

  function strategyParams() {
    var customMode = $("strat-custom") && $("strat-custom").checked;
    var cap = $("strat-capital").value;
    return {
      mode: customMode ? "custom" : "trinity_default",
      take_gross_pct: Number($("strat-take").value || 1.25),
      span_pct: Number($("strat-span").value || 15),
      multipliers: $("strat-mult").value,
      max_nested: Number($("strat-nested").value || 9),
      fee_bps: Number($("strat-fee").value || 25),
      strcx_pct: Number($("strat-strcx").value || 0),
      capital_usd: cap ? Number(cap) : null
    };
  }

  function refreshFloors() {
    var fee = Number($("strat-fee").value || 25);
    var span = Number($("strat-span").value || 15);
    var take = Number($("strat-take").value || 1.25);
    var mult = String($("strat-mult").value || "0.5,1,2,4,8").split(",").filter(function (x) { return x.trim(); });
    var steps = Math.max(mult.length - 1, 1);
    var step = span / steps;
    var takeFloor = Math.max(0.75, 3 * fee / 100);
    $("safety-floors").textContent =
      "Active safety floors: add step ≥ 1.5% (now " + step.toFixed(2) + "%), span ≥ 8% (now " + span +
      "%), take ≥ " + takeFloor.toFixed(2) + "% (now " + take + "%), cooldown 1 day, price separation ≥ 1.5%.";
  }

  function resetStrategyDefaults() {
    $("strat-default").checked = true;
    $("strat-take").value = "1.25";
    $("strat-span").value = "15";
    $("strat-mult").value = "0.5, 1, 2, 4, 8";
    $("strat-nested").value = "9";
    $("strat-fee").value = "25";
    $("strat-strcx").value = "0";
    $("strat-capital").value = "";
    refreshFloors();
  }

  function simParams() {
    var regime = (document.querySelector('input[name="sim-regime"]:checked') || {}).value || "sideways";
    var vol = Number((document.querySelector('input[name="sim-vol"]:checked') || {}).value || 1);
    var path = (document.querySelector('input[name="sim-path"]:checked') || {}).value || "vanguard";
    var custom = $("sim-custom").value || ($("strat-capital") && $("strat-capital").value);
    var days = Number(($("sim-days") && $("sim-days").value) || 90);
    return { regime: regime, vol: vol, path: path, custom_usd: custom ? Number(custom) : null, days: days, strategy: strategyParams() };
  }

  function drawLine(svg, points, color) {
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    if (!points.length) return;
    var min = Math.min.apply(null, points);
    var max = Math.max.apply(null, points);
    var span = (max - min) || 1;
    var d = points.map(function (v, i) {
      var x = 8 + (i / Math.max(points.length - 1, 1)) * 624;
      var y = 168 - ((v - min) / span) * 152;
      return (i ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1);
    }).join(" ");
    var path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", d);
    path.setAttribute("fill", "none");
    path.setAttribute("stroke", color);
    path.setAttribute("stroke-width", "2");
    svg.appendChild(path);
  }

  function renderSim(rep) {
    $("sim-label").textContent = rep.label || "Simulated / Example Data — Not financial advice.";
    $("sim-nested").textContent = String(rep.nested_spawned || 0);
    $("sim-summary").textContent =
      (rep.kind || "backtest") + " · " + (rep.regime || "") + " · " + (rep.days || "") + "d · closes " +
      (rep.closes || 0) + " (sell to close " + (rep.sell_to_close || 0) + " / buy to close " + (rep.buy_to_close || 0) +
      ") · realized P/L " + (rep.realized_pl != null ? rep.realized_pl : "—") +
      " · fees " + (rep.fees != null ? rep.fees : "—") +
      " · max DD " + (rep.max_drawdown != null ? rep.max_drawdown : "—") +
      " · " + (rep.label || "");
    var proj = rep.projection || {};
    $("projection-text").textContent =
      "Capital $" + (proj.capital_usd || rep.capital_usd || "") +
      " · ETA to 2× (+100%): " + (proj.eta_days_2x != null ? proj.eta_days_2x + " days" : "n/a") +
      " · ETA to 4×: " + (proj.eta_days_4x != null ? proj.eta_days_4x + " days" : "n/a") +
      ". " + (proj.note || "") + " " + (rep.label || "");
    drawLine($("equity-chart"), (rep.equity || []).map(function (r) { return r.equity; }), "#3dce8a");
    drawLine($("price-chart"), (rep.series || rep.equity || []).map(function (r) { return r.price; }), "#3ec6d8");
    var body = $("sim-tape-body");
    body.innerHTML = "";
    var fills = rep.fills || [];
    if (!fills.length) {
      body.innerHTML = "<tr><td colspan='5'>No simulated fills yet.</td></tr>";
    } else {
      fills.slice().reverse().slice(0, 25).forEach(function (f) {
        var tr = document.createElement("tr");
        tr.innerHTML = "<td>" + f.day + "</td><td>" + f.side + "</td><td>" + f.what + "</td><td>" + f.usd +
          "</td><td>simulated — no tx</td>";
        body.appendChild(tr);
      });
    }
  }

  function renderWalk(rep) {
    var table = $("wf-table");
    var body = $("wf-body");
    table.classList.remove("hidden");
    body.innerHTML = "";
    (rep.windows || []).forEach(function (w) {
      var tr = document.createElement("tr");
      tr.innerHTML = "<td>" + w.regime + "</td><td>" + w.days + "</td><td>" + w.closes + "</td><td>" +
        w.realized_pl + "</td><td>" + w.fees + "</td><td>" + w.max_drawdown + "</td><td>" + w.nested_spawned + "</td>";
      body.appendChild(tr);
    });
    $("sim-summary").textContent = "Walk-forward · " + (rep.windows || []).length + " windows · " + (rep.label || "");
  }

  $("btn-reset-default").addEventListener("click", function () {
    resetStrategyDefaults();
    $("strategy-note").textContent = "Reset to Trinity Default: 1.25% take, 15% span, 0.5/1/2/4/8, 9 nested layers, 25 bps.";
  });
  $("btn-compare").addEventListener("click", function () {
    api("/api/action", Object.assign({ action: "compare" }, simParams())).then(function (res) {
      if (!res.ok) { $("strategy-note").textContent = res.body.error || "Compare failed"; return; }
      var body = $("compare-body");
      body.innerHTML = "";
      $("compare-table").classList.remove("hidden");
      [["Trinity Default", res.body.trinity_default], ["Custom", res.body.custom]].forEach(function (pair) {
        var r = pair[1] || {};
        var tr = document.createElement("tr");
        tr.innerHTML = "<td>" + pair[0] + "</td><td>" + r.closes + "</td><td>" + r.net_pl + "</td><td>" + r.fees +
          "</td><td>" + r.max_drawdown + "</td><td>" + r.nested_spawned + "</td><td>" +
          (r.eta_days_2x != null ? r.eta_days_2x + "d" : "n/a") + "</td>";
        body.appendChild(tr);
      });
      $("strategy-note").textContent = "Side-by-side on the same dates. Simulated / Example Data — Not financial advice.";
    });
  });
  $("btn-save-strategy").addEventListener("click", function () {
    api("/api/action", { action: "save-strategy", strategy: strategyParams(), confirm: "SAVE" }).then(function (res) {
      $("strategy-note").textContent = res.ok ? (res.body.note || "Saved. Dry-run stays ON.") : (res.body.error || "Save failed");
    });
  });
  $("btn-optimize").addEventListener("click", function () {
    refreshFloors();
    api("/api/action", Object.assign({ action: "optimize-recent" }, simParams())).then(function (res) {
      if (!res.ok) { $("strategy-note").textContent = res.body.error || "Optimize failed"; return; }
      optimizedCandidate = res.body.candidate;
      var body = $("optimize-body");
      body.innerHTML = "";
      $("optimize-table").classList.remove("hidden");
      $("optimize-note").classList.remove("hidden");
      var def = res.body.trinity_default || {};
      var opt = res.body.optimized || {};
      var cand = res.body.candidate || {};
      var defStrat = def.strategy || {};
      [["Trinity Default", defStrat, def], ["Optimized Candidate", cand, opt]].forEach(function (row) {
        var strat = row[1] || {};
        var r = row[2] || {};
        var floors = strat.floors || {};
        var tr = document.createElement("tr");
        tr.innerHTML = "<td>" + row[0] + "</td><td>" + (strat.take_gross_pct != null ? strat.take_gross_pct : "—") +
          "</td><td>" + (strat.span_pct != null ? strat.span_pct : "—") +
          "</td><td>" + (floors.step_pct != null ? Number(floors.step_pct).toFixed(2) : "—") +
          "</td><td>" + (r.closes != null ? r.closes : "—") +
          "</td><td>" + (r.net_pl != null ? r.net_pl : "—") +
          "</td><td>" + (r.fees != null ? r.fees : "—") +
          "</td><td>" + (r.max_drawdown != null ? r.max_drawdown : "—") + "</td>";
        body.appendChild(tr);
      });
      $("optimize-note").textContent =
        "Recent " + (res.body.window_days || "") + "d ATR " + (res.body.atr_pct != null ? res.body.atr_pct : "—") +
        "% · range " + (res.body.range_pct != null ? res.body.range_pct : "—") +
        "%. Preview only — apply to load, then save if you want it. " + (res.body.label || "");
      $("strategy-note").textContent = res.body.note || "Optimized candidate previewed against Trinity Default.";
    });
  });
  $("btn-apply-optimized").addEventListener("click", function () {
    if (!optimizedCandidate) {
      $("strategy-note").textContent = "Run Optimize on Recent Days first.";
      return;
    }
    $("strat-custom").checked = true;
    $("strat-take").value = String(optimizedCandidate.take_gross_pct);
    $("strat-span").value = String(optimizedCandidate.span_pct);
    $("strat-mult").value = (optimizedCandidate.multipliers || []).join(", ");
    $("strat-nested").value = String(optimizedCandidate.max_nested);
    $("strat-fee").value = String(optimizedCandidate.fee_bps);
    $("strat-strcx").value = String(optimizedCandidate.strcx_pct || 0);
    refreshFloors();
    $("strategy-note").textContent = "Optimized candidate loaded into Custom Variables. Save to Local Fleet Config to keep it. Dry-run stays ON.";
  });
  ["strat-take", "strat-span", "strat-mult", "strat-fee"].forEach(function (id) {
    if ($(id)) $(id).addEventListener("input", refreshFloors);
  });
  refreshFloors();
  $("btn-backtest").addEventListener("click", function () {
    api("/api/action", Object.assign({ action: "backtest" }, simParams())).then(function (res) {
      if (res.ok) renderSim(res.body);
      $("status-line").textContent = res.ok ? "Backtest complete. Simulated / Example Data — Not financial advice." : (res.body.error || "Backtest failed");
    });
  });
  $("btn-walkforward").addEventListener("click", function () {
    api("/api/action", Object.assign({ action: "walk-forward" }, simParams())).then(function (res) {
      if (res.ok) renderWalk(res.body);
      $("status-line").textContent = res.ok ? "Walk-forward complete. Simulated / Example Data — Not financial advice." : (res.body.error || "Walk-forward failed");
    });
  });
  $("btn-sim-step").addEventListener("click", function () {
    api("/api/action", Object.assign({ action: "sim-step", state: simState }, simParams())).then(function (res) {
      if (res.ok) { simState = res.body.state; renderSim(res.body); }
    });
  });
  $("btn-sim-play").addEventListener("click", function () {
    if (playTimer) { clearInterval(playTimer); playTimer = null; $("btn-sim-play").textContent = "Play Live Simulator"; return; }
    simState = null;
    $("btn-sim-play").textContent = "Pause Simulator";
    playTimer = setInterval(function () {
      api("/api/action", Object.assign({ action: "sim-step", state: simState }, simParams())).then(function (res) {
        if (!res.ok) return;
        simState = res.body.state;
        renderSim(res.body);
        if (simState && simState.day >= 90) { clearInterval(playTimer); playTimer = null; $("btn-sim-play").textContent = "Play Live Simulator"; }
      });
    }, 250);
  });

  refresh();
})();
