#!/usr/bin/env python3
"""
UAV Research Results Monitor
Standalone read-only GUI. Run the swarm controller first, then run this file.
It reads generated Knowledge Graph reports, CSV datasets, and optional simulation
telemetry/log files. It does not modify the main controller or source datasets.
"""
from pathlib import Path
import csv, json, os, re, threading, time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP_TITLE = "UAV SWARM | RESEARCH RESULTS MONITOR"
REFRESH_MS = 5000

try:
    import matplotlib
    matplotlib.use("TkAgg")
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    HAS_MPL = True
except Exception:
    HAS_MPL = False

def read_json(path):
    try:
        with path.open("r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None

def read_csv(path, limit=200000):
    try:
        with path.open("r", newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            fields = reader.fieldnames or []
            rows = []
            for i, row in enumerate(reader):
                if i >= limit:
                    break
                rows.append(row)
            return fields, rows
    except Exception:
        return [], []

def fmt_num(v):
    try:
        n = float(v)
        return f"{n:,.3f}".rstrip("0").rstrip(".")
    except Exception:
        return str(v)

class ResultsMonitor:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1260x820")
        self.root.minsize(1000, 680)
        self.root.configure(bg="white")
        self.base = Path(__file__).resolve().parent
        self.results_dir = None
        self.report = {}
        self.query_data = {}
        self.master_info = {}
        self.csv_info = []
        self.events = []
        self.telemetry = []
        self.last_scan = "Not scanned"
        self._style()
        self._build()
        self.refresh()
        self.root.after(REFRESH_MS, self._auto_refresh)

    def _style(self):
        st = ttk.Style()
        try: st.theme_use("clam")
        except Exception: pass
        st.configure(".", font=("Segoe UI", 10))
        st.configure("TFrame", background="white")
        st.configure("TLabel", background="white", foreground="#111827")
        st.configure("Header.TLabel", font=("Segoe UI", 19, "bold"), foreground="#111827")
        st.configure("Sub.TLabel", font=("Segoe UI", 9), foreground="#64748b")
        st.configure("TButton", padding=7)
        st.configure("Treeview", background="white", fieldbackground="white",
                     foreground="#111827", rowheight=25)
        st.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))
        st.configure("TNotebook", background="white")
        st.configure("TNotebook.Tab", padding=(14, 8))
        st.map("Treeview", background=[("selected", "#dbeafe")],
               foreground=[("selected", "#111827")])

    def _build(self):
        top = ttk.Frame(self.root, padding=(18, 14))
        top.pack(fill="x")
        ttk.Label(top, text="UAV SWARM | RESEARCH RESULTS", style="Header.TLabel").pack(anchor="w")
        ttk.Label(top, text="Live read-only view of the latest dataset, Knowledge Graph and simulation outputs",
                  style="Sub.TLabel").pack(anchor="w", pady=(3, 8))
        bar = ttk.Frame(top); bar.pack(fill="x", pady=(4, 0))
        self.path_var = tk.StringVar(value=str(self.base))
        ttk.Entry(bar, textvariable=self.path_var).pack(side="left", fill="x", expand=True)
        ttk.Button(bar, text="Choose Project Folder", command=self.choose_folder).pack(side="left", padx=6)
        ttk.Button(bar, text="Refresh Now", command=self.refresh).pack(side="left")
        self.status_var = tk.StringVar(value="Waiting for project scan")
        ttk.Label(top, textvariable=self.status_var, style="Sub.TLabel").pack(anchor="w", pady=(7, 0))

        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        self.overview = ttk.Frame(self.nb, padding=12)
        self.dataset = ttk.Frame(self.nb, padding=12)
        self.kg = ttk.Frame(self.nb, padding=12)
        self.mission = ttk.Frame(self.nb, padding=12)
        self.files = ttk.Frame(self.nb, padding=12)
        self.nb.add(self.overview, text="Overview")
        self.nb.add(self.dataset, text="Dataset")
        self.nb.add(self.kg, text="Knowledge Graph")
        self.nb.add(self.mission, text="Mission & Telemetry")
        self.nb.add(self.files, text="Files & Diagnostics")
        self._build_overview()
        self._build_dataset()
        self._build_kg()
        self._build_mission()
        self._build_files()

    def _metric_cards(self, parent):
        frame = ttk.Frame(parent); frame.pack(fill="x")
        self.cards = {}
        items = [("facts","Structured facts","#2563eb"),("sources","Sources","#7c3aed"),
                 ("triples","RDF triples","#0891b2"),("errors","Validation errors","#dc2626"),
                 ("master","Master CSV rows","#059669")]
        for i,(key,label,color) in enumerate(items):
            card = tk.Frame(frame, bg="#f8fafc", highlightbackground="#dbe3ee", highlightthickness=1)
            card.grid(row=0,column=i,sticky="nsew",padx=4,pady=4)
            frame.grid_columnconfigure(i,weight=1)
            tk.Label(card,text=label,bg="#f8fafc",fg="#475569",font=("Segoe UI",9)).pack(anchor="w",padx=10,pady=(9,2))
            val = tk.Label(card,text="—",bg="#f8fafc",fg=color,font=("Segoe UI",20,"bold"))
            val.pack(anchor="w",padx=10,pady=(0,9))
            self.cards[key]=val
        return frame

    def _build_overview(self):
        self._metric_cards(self.overview)
        self.overview_text = tk.Text(self.overview, height=8, wrap="word", bg="#ffffff",
                                     fg="#111827", relief="solid", bd=1, padx=10, pady=8)
        self.overview_text.pack(fill="x", pady=10)
        self.overview_text.configure(state="disabled")
        self.chart_holder = ttk.Frame(self.overview); self.chart_holder.pack(fill="both",expand=True)
        if HAS_MPL:
            self.fig = Figure(figsize=(9,3.0), dpi=100, facecolor="white")
            self.ax = self.fig.add_subplot(111)
            self.canvas = FigureCanvasTkAgg(self.fig, master=self.chart_holder)
            self.canvas.get_tk_widget().pack(fill="both",expand=True)
        else:
            ttk.Label(self.chart_holder, text="Optional charts require matplotlib: py -m pip install matplotlib",
                      foreground="#b45309").pack(anchor="w")

    def _build_dataset(self):
        self.dataset_summary = ttk.Label(self.dataset,text="No dataset scanned yet",wraplength=1100)
        self.dataset_summary.pack(anchor="w",pady=(0,8))
        self.data_tree = self._tree(self.dataset, ("file","type","rows","columns","status"), (300,180,100,430,130))

    def _build_kg(self):
        self.kg_summary = ttk.Label(self.kg,text="Knowledge Graph report not found",wraplength=1100)
        self.kg_summary.pack(anchor="w",pady=(0,10))
        self.query_tree = self._tree(self.kg,("query","rows","result_file"),(300,100,550))
        self.error_box = tk.Text(self.kg,height=10,wrap="word",bg="white",fg="#111827",relief="solid",bd=1)
        self.error_box.pack(fill="both",expand=True,pady=(10,0))

    def _build_mission(self):
        ttk.Label(self.mission,text="Simulation metrics are shown only when your controller writes telemetry or event records to CSV/JSON.",
                  wraplength=1100).pack(anchor="w",pady=(0,8))
        self.mission_tree = self._tree(self.mission,("time","source","event","details"),(170,210,220,570))
        self.mission_note = ttk.Label(self.mission,text="No mission telemetry file detected.",wraplength=1100)
        self.mission_note.pack(anchor="w",pady=8)

    def _build_files(self):
        self.file_tree = self._tree(self.files,("path","kind","modified","size"),(650,150,180,100))
        self.diag = tk.Text(self.files,height=7,wrap="word",bg="white",fg="#111827",relief="solid",bd=1)
        self.diag.pack(fill="x",pady=(10,0))

    def _tree(self,parent,cols,widths):
        box=ttk.Frame(parent); box.pack(fill="both",expand=True)
        tree=ttk.Treeview(box,columns=cols,show="headings")
        vs=ttk.Scrollbar(box,orient="vertical",command=tree.yview)
        hs=ttk.Scrollbar(box,orient="horizontal",command=tree.xview)
        tree.configure(yscrollcommand=vs.set,xscrollcommand=hs.set)
        for c,w in zip(cols,widths):
            tree.heading(c,text=c.replace("_"," ").title()); tree.column(c,width=w,anchor="w")
        tree.grid(row=0,column=0,sticky="nsew"); vs.grid(row=0,column=1,sticky="ns")
        hs.grid(row=1,column=0,sticky="ew")
        box.rowconfigure(0,weight=1); box.columnconfigure(0,weight=1)
        return tree

    def choose_folder(self):
        p=filedialog.askdirectory(initialdir=self.path_var.get() or str(self.base))
        if p: self.path_var.set(p); self.refresh()

    def _find_files(self,base):
        patterns=["**/validation_report.json","**/query_results.json",
                  "**/task1_knowledge_graph.ttl","**/data.csv",
                  "**/UAV_Master_Dataset_All_Information.csv",
                  "**/task1_structured_dataset.csv","**/sources.csv",
                  "**/*telemetry*.csv","**/*mission*.csv","**/*event*.csv",
                  "**/*log*.json","**/*result*.json"]
        found=set()
        for pat in patterns:
            for p in base.glob(pat):
                if p.is_file() and not any(x in p.parts for x in (".git",".venv","venv","__pycache__")):
                    found.add(p)
        return sorted(found)

    def refresh(self):
        base=Path(self.path_var.get()).expanduser()
        if not base.exists():
            messagebox.showerror("Folder not found",f"Cannot find:\n{base}"); return
        self.base=base
        found=self._find_files(base)
        reports=[p for p in found if p.name=="validation_report.json"]
        qfiles=[p for p in found if p.name=="query_results.json"]
        ttl=[p for p in found if p.name=="task1_knowledge_graph.ttl"]
        self.report=read_json(reports[0]) if reports else {}
        self.query_data=read_json(qfiles[0]) if qfiles else {}
        self.results_dir=reports[0].parent if reports else (ttl[0].parent if ttl else None)
        self.csv_info=[]; master_rows=0; raw_rows=0; telemetry=[]
        for p in found:
            if p.suffix.lower()!=".csv": continue
            fields,rows=read_csv(p)
            if not fields: continue
            kind="CSV"
            low=set(x.lower() for x in fields)
            if {"record_type","record_id","data_category"}.issubset(low):
                kind="Combined Master Dataset"; master_rows=len(rows)
            elif "#timestamp [ns]" in fields and "w_RS_S_x [rad s^-1]" in fields:
                kind="EuRoC raw IMU"; raw_rows=len(rows)
            elif "fact_id" in low:
                kind="Structured facts"
            elif "source_id" in low and "source_title" in low:
                kind="Source registry"
            elif any(x in low for x in ("event","event_type","decision","action","status")):
                kind="Possible telemetry/events"; telemetry.append((p,fields,rows))
            self.csv_info.append((p,kind,len(rows),len(fields),"Readable"))
        # JSON telemetry / event logs
        for p in found:
            if p.suffix.lower()==".json" and p.name not in ("validation_report.json","query_results.json"):
                obj=read_json(p)
                if isinstance(obj,list): telemetry.append((p,[],obj))
                elif isinstance(obj,dict) and any(k in obj for k in ("events","telemetry","mission_log","decisions")):
                    vals=obj.get("events",obj.get("telemetry",obj.get("mission_log",obj.get("decisions",[]))))
                    if isinstance(vals,list): telemetry.append((p,[],vals))
        self.telemetry=telemetry
        facts=self.report.get("input_fact_rows","—") if self.report else "—"
        sources=self.report.get("source_records","—") if self.report else "—"
        triples=self.report.get("rdf_triples","—") if self.report else ("Found" if ttl else "—")
        errors=self.report.get("validation_errors",[]) if self.report else []
        self.cards["facts"].configure(text=str(facts))
        self.cards["sources"].configure(text=str(sources))
        self.cards["triples"].configure(text=str(triples))
        self.cards["errors"].configure(text=str(len(errors)) if isinstance(errors,list) else str(errors))
        self.cards["master"].configure(text=f"{master_rows:,}" if master_rows else "Not found")
        self.dataset_summary.configure(text=f"Scanned folder: {base}\nCSV files are classified by their column headers. A file named data.csv may be raw EuRoC IMU or the combined Master Dataset; the monitor distinguishes them by schema.")
        self._fill(self.data_tree)
        for p,kind,nr,nc,status in self.csv_info:
            self.data_tree.insert("","end",values=(str(p.relative_to(base)),kind,f"{nr:,}",nc,status))
        self.kg_summary.configure(text=(f"Graph report: {self.results_dir}\nRDF triples: {triples} | Facts: {facts} | Sources: {sources} | Validation errors: {len(errors) if isinstance(errors,list) else errors} | Warnings: {len(self.report.get('warnings',[])) if self.report else '—'}") if self.report else "No validation_report.json found. Run the main controller first and ensure it completes Knowledge Graph initialization.")
        self._fill(self.query_tree)
        qr=self.report.get("query_results",{}) if self.report else {}
        for name,count in qr.items():
            self.query_tree.insert("","end",values=(name,count,"query_results.json / individual query CSV"))
        self.error_box.configure(state="normal"); self.error_box.delete("1.0","end")
        if errors:
            self.error_box.insert("end","VALIDATION ERRORS\n"+"\n".join("• "+str(x) for x in errors))
        else:
            self.error_box.insert("end","No validation errors recorded in the latest Knowledge Graph report." if self.report else "No validation report available.")
        self.error_box.configure(state="disabled")
        self._fill(self.mission_tree)
        n_events=0
        for p,fields,rows in telemetry:
            for row in rows[-500:]:
                if isinstance(row,dict):
                    t=row.get("timestamp",row.get("time",row.get("timestamp_ns","")))
                    ev=row.get("event",row.get("event_type",row.get("decision",row.get("action","Record"))))
                    detail=row.get("details",row.get("message",row.get("status",str(row))))
                    self.mission_tree.insert("","end",values=(t,p.name,ev,str(detail)[:500])); n_events+=1
        self.mission_note.configure(text=(f"Loaded {n_events} records from detected telemetry/event files." if n_events else "No mission telemetry/event log was found. This monitor will not invent flight, target, fault-recovery, or learning results. The current controller must save those records for them to appear here."))
        self._fill(self.file_tree)
        for p in found:
            try: size=p.stat().st_size; modified=time.strftime("%Y-%m-%d %H:%M:%S",time.localtime(p.stat().st_mtime))
            except Exception: size=0; modified=""
            self.file_tree.insert("","end",values=(str(p.relative_to(base)),p.suffix.upper(),modified,f"{size/1024:.1f} KB"))
        self.diag.configure(state="normal"); self.diag.delete("1.0","end")
        self.diag.insert("end",f"Project folder: {base}\nDetected files: {len(found)} | CSV datasets: {len(self.csv_info)} | Telemetry sources: {len(telemetry)}\nLast scan: {time.strftime('%Y-%m-%d %H:%M:%S')}\nMonitor mode: READ ONLY. No project data or main-controller files were changed.")
        self.diag.configure(state="disabled")
        self._draw_chart()
        self.last_scan=time.strftime("%H:%M:%S")
        self.status_var.set(f"Last refreshed {self.last_scan} | Auto-refresh every {REFRESH_MS//1000}s | Read-only")

    def _fill(self,tree):
        for item in tree.get_children(): tree.delete(item)

    def _draw_chart(self):
        if not HAS_MPL: return
        self.ax.clear()
        labels=["Facts","Sources","RDF triples","Validation errors"]
        vals=[
            self.report.get("input_fact_rows",0) if self.report else 0,
            self.report.get("source_records",0) if self.report else 0,
            self.report.get("rdf_triples",0) if self.report else 0,
            len(self.report.get("validation_errors",[])) if self.report else 0
        ]
        colors=["#2563eb","#7c3aed","#0891b2","#dc2626"]
        self.ax.bar(labels,vals,color=colors)
        self.ax.set_title("Latest Knowledge Graph / Validation Summary",color="#111827",fontsize=11)
        self.ax.set_ylabel("Count",color="#111827")
        self.ax.tick_params(colors="#111827",labelrotation=8)
        self.ax.grid(axis="y",alpha=.2)
        self.fig.tight_layout()
        self.canvas.draw_idle()

    def _auto_refresh(self):
        try: self.refresh()
        except Exception as exc: self.status_var.set(f"Refresh issue: {exc}")
        self.root.after(REFRESH_MS,self._auto_refresh)

def main():
    root=tk.Tk()
    ResultsMonitor(root)
    root.mainloop()

if __name__=="__main__":
    main()
