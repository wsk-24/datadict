const socket = io();
let currentFile = null;
let allRows = [];

// ── socket events ──────────────────────────────────────────────────────────
socket.on("log", ({ msg, kind }) => appendLog(msg, kind));

socket.on("progress", ({ n, total, table }) => {
  const pct = total > 0 ? Math.round((n / total) * 100) : 0;
  document.getElementById("prog-bar").style.width = pct + "%";
  document.getElementById("prog-lbl").textContent =
    table ? `${n}/${total} — ${table}` : `${n} / ${total}`;
});

socket.on("done", (data) => {
  const btn = document.getElementById("run-btn");
  btn.disabled = false;
  btn.querySelector(".run-text").textContent = "Re-generate";

  if (!data.ok) {
    setStatus("err", "error");
    appendLog(data.error || "Unknown error", "err");
    return;
  }

  setStatus("done", "done");
  currentFile = data.filename;

  document.getElementById("s-tables").textContent = data.tables;
  document.getElementById("s-cols").textContent   = data.columns;
  const totalRows = (data.summary || []).reduce((a, r) => a + (r.Rows || 0), 0);
  document.getElementById("s-rows").textContent   = totalRows.toLocaleString();
  document.getElementById("stat-grid").style.display = "grid";
  document.getElementById("dl-btn").style.display    = "flex";

  buildTable(data.summary || []);
  document.getElementById("results-wrap").style.display = "flex";
  document.getElementById("search-box").value = "";
});

// ── scan ──────────────────────────────────────────────────────────────────
function startScan() {
  const host   = document.getElementById("db-host").value.trim();
  const port   = document.getElementById("db-port").value.trim();
  const user   = document.getElementById("db-user").value.trim();
  const pass   = document.getElementById("db-pass").value.trim();
  const dbname = document.getElementById("db-name").value.trim();

  if (!dbname) { appendLog("Database name is required", "err"); return; }

  currentFile = null;
  document.getElementById("stat-grid").style.display  = "none";
  document.getElementById("dl-btn").style.display     = "none";
  document.getElementById("results-wrap").style.display = "none";
  document.getElementById("terminal").innerHTML = "";
  document.getElementById("prog-strip").style.display = "flex";
  document.getElementById("prog-bar").style.width = "0%";

  const btn = document.getElementById("run-btn");
  btn.disabled = true;
  btn.querySelector(".run-text").textContent = "Scanning…";

  setStatus("running", "scanning…");

  socket.emit("start_scan", {
    host, port: parseInt(port), user, password: pass, dbname,
    rowCount: document.getElementById("opt-rows").checked,
    fk:       document.getElementById("opt-fk").checked,
    idx:      document.getElementById("opt-idx").checked,
    sample:   document.getElementById("opt-sample").checked,
  });
}

// ── table ─────────────────────────────────────────────────────────────────
function buildTable(rows) {
  allRows = rows;
  renderTable(rows);
}

function renderTable(rows) {
  const tbody = document.getElementById("result-body");
  tbody.innerHTML = rows.map((r, i) => `
    <tr>
      <td>${i + 1}</td>
      <td>${r.Table}</td>
      <td style="color:var(--txt2)">${r.Description || "—"}</td>
      <td><span class="pill pill-green">${r.Engine || "—"}</span></td>
      <td class="num">${r.Columns}</td>
      <td class="num">${r.Rows != null ? Number(r.Rows).toLocaleString() : "—"}</td>
      <td class="num">${r["Data KB"]}</td>
      <td class="num">${r["Index KB"]}</td>
    </tr>
  `).join("");
}

function filterTable() {
  const q = document.getElementById("search-box").value.toLowerCase();
  renderTable(allRows.filter(r =>
    r.Table.toLowerCase().includes(q) ||
    (r.Description || "").toLowerCase().includes(q)
  ));
}

// ── download ──────────────────────────────────────────────────────────────
function doDownload() {
  if (!currentFile) return;
  window.location.href = `/download/${currentFile}`;
}

// ── helpers ───────────────────────────────────────────────────────────────
function appendLog(msg, kind = "info") {
  const term = document.getElementById("terminal");
  const ts   = new Date().toLocaleTimeString("en-GB", { hour12: false });
  const icons = { ok: "✓", err: "✕", info: "·", warn: "!" };
  const icon  = icons[kind] || "·";
  const div   = document.createElement("div");
  div.className = "log-line";
  div.innerHTML = `<span class="log-ts">${ts}</span><span class="log-${kind}">${icon} ${escHtml(msg)}</span>`;
  term.appendChild(div);
  term.scrollTop = term.scrollHeight;
}

function clearLog() {
  document.getElementById("terminal").innerHTML =
    '<div class="log-line dim">── log cleared ──</div>';
}

function setStatus(state, text) {
  document.querySelector(".status-dot").className = `status-dot ${state}`;
  document.querySelector(".status-txt").textContent = text;
}

function escHtml(s) {
  return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
}
