from flask import Flask, render_template, request, jsonify, send_file
from flask_socketio import SocketIO, emit
from sqlalchemy import create_engine, text
import pandas as pd
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.formatting.rule import ColorScaleRule
import datetime, threading, os, io

app = Flask(__name__)
app.config["SECRET_KEY"] = "datadict-secret"
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

EXPORT_DIR = "/tmp/datadict_exports"
os.makedirs(EXPORT_DIR, exist_ok=True)

# ── style helpers ──────────────────────────────────────────────────────────────
FONT_NAME = "Arial"
C_GREEN   = "1D9E75"
C_GREEN_L = "E1F5EE"
C_WHITE   = "FFFFFF"
C_DARK    = "1A1A1A"

def hfill(c=C_GREEN): return PatternFill("solid", start_color=c, end_color=c)
def rfill(c=C_WHITE): return PatternFill("solid", start_color=c, end_color=c)
def hfont(sz=10):    return Font(name=FONT_NAME, bold=True,  color=C_WHITE, size=sz)
def bfont(bold=False):return Font(name=FONT_NAME, bold=bold, color=C_DARK,  size=10)
def tborder():
    s = Side(style="thin", color="D3D1C7")
    return Border(left=s, right=s, top=s, bottom=s)
def acenter(): return Alignment(horizontal="center", vertical="center")
def aleft():   return Alignment(horizontal="left",   vertical="center")

def style_sheet(ws, header_color=C_GREEN):
    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 22
    for cell in ws[1]:
        cell.font = hfont(); cell.fill = hfill(header_color)
        cell.alignment = acenter(); cell.border = tborder()
    for ri, row in enumerate(ws.iter_rows(min_row=2), 2):
        alt = ri % 2 == 0
        for cell in row:
            cell.fill = rfill(C_GREEN_L if alt else C_WHITE)
            cell.font = bfont(); cell.border = tborder(); cell.alignment = aleft()
        ws.row_dimensions[ri].height = 18
    for col in ws.columns:
        ml = max((len(str(c.value or "")) for c in col), default=6)
        ws.column_dimensions[get_column_letter(col[0].column)].width = min(ml + 3, 52)

# ── scan worker ───────────────────────────────────────────────────────────────
def run_scan(cfg, sid):
    def log(msg, kind="info"):
        socketio.emit("log", {"msg": msg, "kind": kind}, to=sid)

    def prog(n, total, table=""):
        socketio.emit("progress", {"n": n, "total": total, "table": table}, to=sid)

    try:
        db_url = (
            f"mysql+pymysql://{cfg['user']}:{cfg['password']}"
            f"@{cfg['host']}:{cfg['port']}/{cfg['dbname']}"
        )
        log(f"Connecting to {cfg['host']}:{cfg['port']}/{cfg['dbname']} …")
        engine = create_engine(db_url, pool_pre_ping=True, connect_args={"connect_timeout": 8})
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        log("Connection established", "ok")

        tables_sql = """
        SELECT TABLE_NAME, TABLE_COMMENT, ENGINE,
               DATA_LENGTH, INDEX_LENGTH, TABLE_COLLATION,
               CREATE_TIME, UPDATE_TIME
        FROM information_schema.TABLES
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE='BASE TABLE'
        ORDER BY TABLE_NAME
        """
        tables_df = pd.read_sql(tables_sql, engine)
        if tables_df.empty:
            log("No tables found.", "err")
            socketio.emit("done", {"ok": False, "error": "No tables found."}, to=sid)
            return

        log(f"Found {len(tables_df)} tables", "ok")

        today = datetime.date.today().isoformat()
        fname = f"data_dictionary_{cfg['dbname']}_{today}.xlsx"
        fpath = os.path.join(EXPORT_DIR, fname)

        summary_rows = []
        total_cols   = 0

        with pd.ExcelWriter(fpath, engine="openpyxl") as writer:
            for i, (_, table) in enumerate(tables_df.iterrows()):
                tname   = table["TABLE_NAME"]
                tcomment= table["TABLE_COMMENT"] or ""
                prog(i, len(tables_df), tname)
                log(f"Scanning {tname} …")

                # row count
                actual_rows = 0
                if cfg.get("rowCount"):
                    try:
                        with engine.connect() as conn:
                            actual_rows = conn.execute(text(f"SELECT COUNT(*) FROM `{tname}`")).scalar()
                    except: pass

                # columns
                col_sql = f"""
                SELECT ORDINAL_POSITION '#', COLUMN_NAME 'Column', COLUMN_TYPE 'Type',
                       CHARACTER_MAXIMUM_LENGTH 'Max Length', IS_NULLABLE 'Nullable',
                       COLUMN_KEY 'Key', COLUMN_DEFAULT 'Default', EXTRA 'Extra',
                       COLUMN_COMMENT 'Comment', CHARACTER_SET_NAME 'Charset'
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='{tname}'
                ORDER BY ORDINAL_POSITION
                """
                cols_df = pd.read_sql(col_sql, engine)
                total_cols += len(cols_df)
                sname = tname[:31]
                cols_df.to_excel(writer, sheet_name=sname, index=False)
                log(f"  {len(cols_df)} columns, {actual_rows:,} rows", "ok")

                # FK
                if cfg.get("fk"):
                    try:
                        fk_df = pd.read_sql(f"""
                        SELECT kcu.COLUMN_NAME 'Column', kcu.CONSTRAINT_NAME 'Constraint',
                               kcu.REFERENCED_TABLE_NAME 'Ref Table',
                               kcu.REFERENCED_COLUMN_NAME 'Ref Column',
                               rc.UPDATE_RULE 'On Update', rc.DELETE_RULE 'On Delete'
                        FROM information_schema.KEY_COLUMN_USAGE kcu
                        JOIN information_schema.REFERENTIAL_CONSTRAINTS rc
                          ON rc.CONSTRAINT_NAME=kcu.CONSTRAINT_NAME
                         AND rc.CONSTRAINT_SCHEMA=kcu.TABLE_SCHEMA
                        WHERE kcu.TABLE_SCHEMA=DATABASE() AND kcu.TABLE_NAME='{tname}'
                          AND kcu.REFERENCED_TABLE_NAME IS NOT NULL
                        """, engine)
                        if not fk_df.empty:
                            fk_df.to_excel(writer, sheet_name=(sname[:28]+"_fk")[:31], index=False)
                    except: pass

                # indexes
                if cfg.get("idx"):
                    try:
                        idx_df = pd.read_sql(f"""
                        SELECT INDEX_NAME 'Index', SEQ_IN_INDEX 'Seq',
                               COLUMN_NAME 'Column', NON_UNIQUE 'Non Unique',
                               INDEX_TYPE 'Type', NULLABLE 'Nullable'
                        FROM information_schema.STATISTICS
                        WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='{tname}'
                        ORDER BY INDEX_NAME, SEQ_IN_INDEX
                        """, engine)
                        if not idx_df.empty:
                            idx_df.to_excel(writer, sheet_name=(sname[:28]+"_ix")[:31], index=False)
                    except: pass

                # sample
                if cfg.get("sample"):
                    try:
                        smp = pd.read_sql(f"SELECT * FROM `{tname}` LIMIT 5", engine)
                        smp.to_excel(writer, sheet_name=(sname[:24]+"_sample")[:31], index=False)
                    except: pass

                summary_rows.append({
                    "Table": tname, "Description": tcomment,
                    "Engine": table.get("ENGINE",""),
                    "Columns": len(cols_df),
                    "Rows": actual_rows if cfg.get("rowCount") else None,
                    "Data KB": round((table.get("DATA_LENGTH") or 0)/1024,1),
                    "Index KB": round((table.get("INDEX_LENGTH") or 0)/1024,1),
                    "Collation": table.get("TABLE_COLLATION",""),
                    "Created": str(table.get("CREATE_TIME","") or ""),
                })

            prog(len(tables_df), len(tables_df))
            log("Building workbook …")

            # summary sheet
            pd.DataFrame(summary_rows).to_excel(writer, sheet_name="TABLE_LIST", index=False)

            # apply styles
            wb = writer.book
            for _, t in tables_df.iterrows():
                sn = t["TABLE_NAME"][:31]
                if sn in wb.sheetnames:        style_sheet(wb[sn], C_GREEN)
                fk = (sn[:28]+"_fk")[:31]
                if fk in wb.sheetnames:        style_sheet(wb[fk], "185FA5")
                ix = (sn[:28]+"_ix")[:31]
                if ix in wb.sheetnames:        style_sheet(wb[ix], "BA7517")
                sp = (sn[:24]+"_sample")[:31]
                if sp in wb.sheetnames:        style_sheet(wb[sp], "533480")

            ws_s = wb["TABLE_LIST"]
            style_sheet(ws_s, C_GREEN)
            if len(summary_rows) > 1:
                lr = 1 + len(summary_rows)
                ws_s.conditional_formatting.add(f"E2:E{lr}", ColorScaleRule(
                    start_type="min", start_color="FFFFFF",
                    mid_type="percentile", mid_value=50, mid_color="9FE1CB",
                    end_type="max", end_color=C_GREEN))
            wb.move_sheet("TABLE_LIST", offset=-wb.index(wb["TABLE_LIST"]))

        log(f"Export ready: {fname}", "ok")
        socketio.emit("done", {
            "ok": True, "filename": fname,
            "tables": len(summary_rows), "columns": total_cols,
            "summary": summary_rows,
        }, to=sid)

    except Exception as e:
        log(str(e), "err")
        socketio.emit("done", {"ok": False, "error": str(e)}, to=sid)

# ── routes ────────────────────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/download/<filename>")
def download(filename):
    path = os.path.join(EXPORT_DIR, filename)
    if not os.path.exists(path):
        return "File not found", 404
    return send_file(path, as_attachment=True)

@socketio.on("start_scan")
def handle_scan(cfg):
    sid = request.sid
    t = threading.Thread(target=run_scan, args=(cfg, sid), daemon=True)
    t.start()

if __name__ == "__main__":
    socketio.run(app, debug=True, host="0.0.0.0", port=5000)
