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
    $("btn-deploy").disabled = !fund.deploy_ready;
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
    renderTabs();
    renderDetail();
    renderTape();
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

  refresh();
})();
