/* 混凝土试块养护台 · 标养入池（池位指派：占用主行+图边同事务双写） */
(function () {
  const api = "/api/pools";
  const title = "标养入池";
  async function refresh() {
    const rows = await CU.get(api);
    CU.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await CU.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }
  async function refreshBoard() {
    const board = await CU.get("/api/gate/occupancy");
    const edgeBox = document.getElementById("occupancy-board");
    if (!board.edges || !board.edges.length) {
      edgeBox.innerHTML = '<p class="muted">无正式占用图边（图边空则占用不正式）</p>';
    } else {
      CU.renderTable(edgeBox, board.edges, ["pool_slot", "demold_no", "edge_status"]);
    }
    const shadowBox = document.getElementById("shadow-board");
    const tickets = (board.shadow_tickets || []).filter(t => t.ticket_status !== "已沉档");
    if (!tickets.length) {
      shadowBox.innerHTML = '<p class="muted">无在途影子票</p>';
    } else {
      const rows = tickets.map(t => Object.assign({}, t, {
        op: t.ticket_status === "待升正"
          ? `<button data-promote="${t.id}">升正</button> <button data-sink="${t.id}">沉档</button>`
          : t.ticket_status
      }));
      CU.renderTable(shadowBox, rows, ["id", "pool_slot", "demold_no", "ticket_status", "op"]);
      shadowBox.querySelectorAll("[data-promote]").forEach(btn => {
        btn.onclick = async () => {
          try { await CU.post(api + "/shadow/" + btn.dataset.promote + "/promote", {}); CU.flash("影子票已升正", false); await refreshBoard(); }
          catch (e) { CU.flash(e, true); }
        };
      });
      shadowBox.querySelectorAll("[data-sink]").forEach(btn => {
        btn.onclick = async () => {
          try { await CU.post(api + "/shadow/" + btn.dataset.sink + "/sink", {}); CU.flash("已沉只读归档", false); await refreshBoard(); }
          catch (e) { CU.flash(e, true); }
        };
      });
    }
  }
  function formBody(form) {
    const body = {};
    new FormData(form).forEach((v, k) => { body[k] = v; });
    return body;
  }
  function bind() {
    CU.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => CU.flash(e, true));
    document.getElementById("btn-board").onclick = () => refreshBoard().catch((e) => CU.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await CU.post(api, formBody(e.target));
        CU.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) { CU.flash(ex, true); }
    };
    document.getElementById("assign-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const r = await CU.post(api + "/assign", formBody(e.target));
        CU.flash("正式指派成功：主行+图边已双写，池位 " + r.item.pool_slot, false);
        await refreshBoard();
      } catch (ex) {
        CU.flash(ex, true);  // 争用/缺图边回滚，拒因由后端返回
      }
    };
    document.getElementById("btn-shadow").onclick = async () => {
      const form = document.getElementById("assign-form");
      try {
        const r = await CU.post(api + "/shadow", formBody(form));
        CU.flash("影子票 #" + r.item.id + " 已进旁路账册（正式主行/图边零改）", false);
        await refreshBoard();
      } catch (ex) { CU.flash(ex, true); }
    };
    document.getElementById("btn-badge").onclick = async () => {
      const slot = document.getElementById("badge-slot").value.trim();
      if (!slot) return;
      try {
        const b = await CU.get("/api/gate/badge/" + encodeURIComponent(slot));
        const out = document.getElementById("badge-out");
        out.textContent = (b.lit ? "占用徽亮 · " : "占用徽不亮 · ") + b.detail;
        out.className = "chip " + (b.lit ? "ok" : "warn");
      } catch (ex) { CU.flash(ex, true); }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await CU.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        CU.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { CU.flash(ex, true); }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try { await CU.boot(title); await refresh(); await refreshBoard(); }
      catch (e) { CU.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
