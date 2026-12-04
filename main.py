import math
import random
import time
import tkinter as tk
from tkinter import ttk, messagebox
from dataclasses import dataclass, field
from typing import List, Tuple, Optional
import subprocess
import sys
import os
import json
import time


# ============================================================
# Task 1 Knowledge Graph integration (CSV-only GitHub workflow)
# Expected layout beside this file:
# Multi_UAV_Task1_Proposal_Aligned_Dataset/
#   build_task1_graph.py, data/*.csv, queries/*.rq, results/
# Large raw sensor datasets are NOT required by this module.
# ============================================================
from pathlib import Path
import traceback

KG_RUNTIME = {"status": "not_configured", "report": {}, "queries": {}}

def initialise_knowledge_graph():
    """Build Task 1 KG directly from the two structured CSVs.

    No separate builder script, .rq query files, or large raw sensor dataset
    is required. The main controller contains the graph-building/query logic.
    """
    import csv
    from rdflib import Graph, Namespace, URIRef, Literal
    from rdflib.namespace import RDF, RDFS

    base = Path(__file__).resolve().parent
    candidates = [
        base / "Multi_UAV_Task1_Proposal_Aligned_Dataset" / "data",
        base / "Task1_Knowledge_Graph" / "data",
        base / "data",
        base,
    ]
    data_dir = next((d for d in candidates
                     if (d / "task1_structured_dataset.csv").is_file()
                     and (d / "sources.csv").is_file()), None)
    if data_dir is None:
        KG_RUNTIME["status"] = "csv_not_found"
        KG_RUNTIME["message"] = (
            "Required CSVs not found. Put task1_structured_dataset.csv and "
            "sources.csv in Multi_UAV_Task1_Proposal_Aligned_Dataset/data/ "
            "beside the main controller."
        )
        print("[KG] " + KG_RUNTIME["message"])
        return KG_RUNTIME

    try:
        KG = Namespace("https://example.org/multiuav/kg/")
        EX = Namespace("https://example.org/multiuav/entity/")
        graph = Graph()
        graph.bind("kg", KG)
        graph.bind("ex", EX)
        graph.bind("rdf", RDF)
        graph.bind("rdfs", RDFS)

        def entity_uri(identifier):
            safe = str(identifier).strip().replace(" ", "_").replace("/", "_")
            return URIRef(str(EX) + safe)

        with (data_dir / "sources.csv").open(newline="", encoding="utf-8-sig") as f:
            source_rows = list(csv.DictReader(f))
        sources = {r["source_id"].strip(): r for r in source_rows}

        for sid, row in sources.items():
            source = entity_uri(sid)
            graph.add((source, RDF.type, KG.Source))
            graph.add((source, KG.sourceTitle, Literal(row["source_title"])))
            graph.add((source, KG.sourceURL, Literal(row["source_url"])))
            graph.add((source, KG.sourceLocation, Literal(row["source_location"])))

        with (data_dir / "task1_structured_dataset.csv").open(newline="", encoding="utf-8-sig") as f:
            fact_rows = list(csv.DictReader(f))

        errors, warnings, seen = [], [], set()
        required = ("subject_type", "subject_id", "subject_name", "predicate",
                    "source_id", "source_location", "evidence_status")
        for row in fact_rows:
            fid = row.get("fact_id", "").strip()
            if not fid or fid in seen:
                errors.append(f"Missing or duplicate fact_id: {fid}")
                continue
            seen.add(fid)
            sid = row.get("source_id", "").strip()
            if sid not in sources:
                errors.append(f"{fid}: source_id {sid} not found in sources.csv")
                continue
            subject = entity_uri(row["subject_id"])
            graph.add((subject, RDF.type, KG[row["subject_type"]]))
            graph.add((subject, KG.label, Literal(row["subject_name"])))
            predicate = KG[row["predicate"]]
            object_id = row.get("object_id", "").strip()
            literal_value = row.get("literal_value", "").strip()
            if object_id:
                obj = entity_uri(object_id)
                graph.add((obj, RDF.type, KG[row["object_type"]]))
                graph.add((obj, KG.label, Literal(row["object_name"])))
                graph.add((subject, predicate, obj))
            elif literal_value:
                graph.add((subject, predicate, Literal(literal_value)))
                if row.get("unit", "").strip():
                    graph.add((subject, KG[row["predicate"] + "Unit"], Literal(row["unit"])))
            else:
                warnings.append(f"{fid}: no object or literal value")

            fact = entity_uri("FACT-" + fid)
            graph.add((fact, RDF.type, KG.Fact))
            graph.add((fact, KG.subject, subject))
            graph.add((fact, KG.predicate, Literal(row["predicate"])))
            if object_id:
                graph.add((fact, KG.object, entity_uri(object_id)))
            elif literal_value:
                graph.add((fact, KG.value, Literal(literal_value)))
            graph.add((fact, KG.source, entity_uri(sid)))
            graph.add((fact, KG.sourceLocation, Literal(row["source_location"])))
            graph.add((fact, KG.evidenceStatus, Literal(row["evidence_status"])))
            if row.get("notes", "").strip():
                graph.add((fact, KG.notes, Literal(row["notes"])))

        for row in fact_rows:
            fid = row.get("fact_id", "").strip()
            for field_name in required:
                if not row.get(field_name, "").strip():
                    errors.append(f"{fid}: required field {field_name} is blank")
            if row.get("source_id", "").strip() not in sources:
                errors.append(f"{fid}: missing source reference")

        query_texts = {
            "Q1_sensor_measurements": '''PREFIX kg: <https://example.org/multiuav/kg/>
SELECT ?platformName ?sensorName ?measurementName ?rate ?rateUnit ?sourceTitle
WHERE { ?platform kg:hasSensor ?sensor . ?platform kg:label ?platformName . ?sensor kg:label ?sensorName . ?sensor kg:measurement ?measurement . ?measurement kg:label ?measurementName . OPTIONAL { ?sensor kg:sampleRate ?rate . ?sensor kg:sampleRateUnit ?rateUnit . } ?fact kg:subject ?sensor ; kg:predicate "measurement" ; kg:object ?measurement ; kg:source ?source . ?source kg:sourceTitle ?sourceTitle . }
ORDER BY ?platformName ?sensorName ?measurementName''',
            "Q2_communication_path": '''PREFIX kg: <https://example.org/multiuav/kg/>
SELECT ?platformName ?protocolName ?endpointName ?sourceTitle
WHERE { ?platform kg:label ?platformName ; kg:usesCommunicationProtocol ?protocol . ?protocol kg:label ?protocolName ; kg:supportsEndpoint ?endpoint . ?endpoint kg:label ?endpointName . ?fact kg:subject ?platform ; kg:predicate "usesCommunicationProtocol" ; kg:object ?protocol ; kg:source ?source . ?source kg:sourceTitle ?sourceTitle . }
ORDER BY ?platformName ?endpointName''',
            "Q3_mission_requirements": '''PREFIX kg: <https://example.org/multiuav/kg/>
SELECT ?platformName ?missionName ?requirementName ?sourceTitle
WHERE { ?platform kg:label ?platformName ; kg:usesMissionMode ?mission . ?mission kg:label ?missionName ; kg:requiresCapability ?capability . ?capability kg:label ?requirementName . ?fact kg:subject ?mission ; kg:predicate "requiresCapability" ; kg:object ?capability ; kg:source ?source . ?source kg:sourceTitle ?sourceTitle . }
ORDER BY ?platformName'''
        }
        query_results = {}
        for query_name, query_text in query_texts.items():
            result = graph.query(query_text)
            columns = [str(v) for v in result.vars]
            records = []
            for item in result:
                records.append({columns[i]: (str(item[i]) if item[i] is not None else "")
                                for i in range(len(columns))})
            query_results[query_name] = {"columns": columns, "row_count": len(records), "rows": records}

        types = {}
        for _, _, obj in graph.triples((None, RDF.type, None)):
            type_name = str(obj).split("#")[-1]
            types[type_name] = types.get(type_name, 0) + 1
        report = {
            "input_fact_rows": len(fact_rows), "unique_fact_ids": len(seen),
            "source_records": len(source_rows), "rdf_triples": len(graph),
            "entity_type_counts": types, "validation_errors": errors,
            "warnings": warnings,
            "query_results": {name: value["row_count"] for name, value in query_results.items()},
            "limitations": [
                "EuRoC MAV data and Holybro X500 V2 are separate platforms/datasets; they are not asserted to be the same aircraft.",
                "The Holybro X500 V2 kit page and PX4 Development Kit page describe different kit configurations; their contents are not merged indiscriminately.",
                "PX4 mandatory sensor documentation describes generic PX4 requirements, not proof that every sensor is physically installed on the listed X500 kit.",
                "Battery recommendation is not a measured battery state. The actual low-battery threshold is configuration-dependent and is left unknown.",
                "Swarm coordinator/leader is marked as proposed project design, not a manufacturer-verified specification.",
                "High-rate raw sensor time series remain in the original EuRoC files; this structured dataset records stream metadata and selected measurement definitions."
            ]
        }
        output_dir = data_dir.parent / "results"
        output_dir.mkdir(parents=True, exist_ok=True)
        graph.serialize(destination=str(output_dir / "task1_knowledge_graph.ttl"), format="turtle")
        (output_dir / "validation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (output_dir / "query_results.json").write_text(json.dumps(query_results, indent=2), encoding="utf-8")
        for query_name, result_data in query_results.items():
            with (output_dir / (query_name + ".csv")).open("w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=result_data["columns"])
                writer.writeheader()
                writer.writerows(result_data["rows"])

        KG_RUNTIME.update({
            "status": "ready" if not errors else "validation_errors",
            "root": str(data_dir.parent), "report": report, "queries": query_results,
            "message": "Knowledge Graph built and Q1-Q3 queries executed." if not errors else "Graph built, but validation errors were reported."
        })
        print("[KG] Status:", KG_RUNTIME["status"])
        print(f"[KG] Facts: {report['input_fact_rows']}; sources: {report['source_records']}; RDF triples: {report['rdf_triples']}")
        print("[KG] Query row counts:", report["query_results"])
        if errors:
            print("[KG] Validation errors:", *errors, sep="\n - ")
        return KG_RUNTIME
    except Exception as exc:
        KG_RUNTIME["status"] = "runtime_error"
        KG_RUNTIME["message"] = f"{type(exc).__name__}: {exc}"
        print("[KG] Integration error: " + KG_RUNTIME["message"])
        traceback.print_exc()
        return KG_RUNTIME

# ============================================================
# Predictive & Fault-Tolerant Multi-UAV Swarm Controller V12 (based on user V11)
# Standard-library Tkinter demo. No external Python packages.
# ============================================================

BG = "#06111b"
PANEL = "#0c1925"
PANEL2 = "#112333"
PANEL3 = "#172b3c"
GRID = "#315245"
TEXT = "#edf7ff"
MUTED = "#8fa8ba"
GOOD = "#53e38a"
WARN = "#ffd166"
BAD = "#ff6575"
ACCENT = "#55c7ff"
CYAN = "#75e7ff"
ROAD = "#2f3941"
ROAD_EDGE = "#71808a"
GRASS = "#2a523c"
GRASS2 = "#4d8b5f"
WATER = "#124c70"
BUILDING = "#61727f"
BUILDING_TOP = "#9aabb5"
WINDOW = "#ccefff"
ORANGE = "#ffb24d"
PURPLE = "#c48cff"
HOME = "#65e7a2"
HAZARD = "#ff7d7d"

# Geographic anchor used by the Cesium bridge.
CESIUM_HOME_LAT = 40.7128
CESIUM_HOME_LON = -74.0060
CESIUM_LAT_SCALE = 0.000100
CESIUM_LON_SCALE = 0.000100

DRONE_COLORS = [
    "#60d6ff", "#ffcc66", "#ad7aff", "#57e69a", "#ff7b87", "#58a7ff",
    "#f68cff", "#ff9e5e", "#78e5c2", "#b7d2ff", "#8cffd1", "#ffd47e",
]

WORLD_W, WORLD_H = 1500.0, 950.0
MAX_DRONES = 100
SIM_MAX_ALT = 180.0
NORMAL_ALT = 55.0
LEADER_ALT = 68.0
CRUISE_ALT = 26.0
TARGET_PATROL_ALT = 24.0
TARGET_PATROL_RADIUS = 42.0
SAFE_CLEARANCE = 24.0
SENSOR_RANGE = 105.0
CRUISE_SPEED = 18.0
LEADER_SPEED = 22.0
PATROL_SPEED = 10.0
SAFE_ALT = 85.0
MIN_ALT = 20.0
LOW_BATTERY = 22.0
CRITICAL_BATTERY = 10.0
HOME_RADIUS = 35.0
FOLLOW_DISTANCE = 85.0


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def unit(dx, dy):
    n = math.hypot(dx, dy)
    if n < 1e-8:
        return 0.0, 0.0
    return dx / n, dy / n


def segment_intersects_rect(x1,y1,x2,y2,rect,margin=0.0):
    rx1,ry1,rx2,ry2=rect
    rx1-=margin; ry1-=margin; rx2+=margin; ry2+=margin
    steps=max(4,int(math.hypot(x2-x1,y2-y1)/8))
    for i in range(steps+1):
        t=i/steps
        x=x1+(x2-x1)*t; y=y1+(y2-y1)*t
        if rx1<=x<=rx2 and ry1<=y<=ry2:
            return True
    return False


@dataclass
class Drone:
    idx: int
    name: str
    x: float
    y: float
    z: float = NORMAL_ALT
    vx: float = 0.0
    vy: float = 0.0
    vz: float = 0.0
    max_speed: float = 22.0
    energy: float = 96.0
    health: float = 100.0
    comm: float = 98.0
    confidence: float = 94.0
    role: str = "Scout"
    state: str = "READY"
    mode: str = "AUTO"
    launched: bool = False
    fault: bool = False
    stopped: bool = False
    safe_shutdown: bool = False
    selected: bool = False
    mission_target: Tuple[float, float, float] = (1200.0, 700.0, NORMAL_ALT)
    trail: List[Tuple[float, float, float]] = field(default_factory=list)
    phase: float = 0.0
    risk: float = 0.0
    home_eta: float = 0.0
    status_note: str = "Ready"

    @property
    def reliability(self):
        return 0.36 * self.health + 0.25 * self.energy + 0.24 * self.comm + 0.15 * self.confidence


@dataclass
class WorldObject:
    oid: int
    kind: str
    x: float
    y: float
    z: float = 0.0
    label: str = ""
    moving: bool = False
    vx: float = 0.0
    vy: float = 0.0
    size: float = 10.0


class SwarmController:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.knowledge_graph_context = KG_RUNTIME
        kg_tag = " | KG: READY" if KG_RUNTIME.get("status") == "ready" else " | KG: " + str(KG_RUNTIME.get("status", "unknown")).upper()
        self.root.title("Predictive & Fault-Tolerant Multi-UAV Swarm Controller V12" + kg_tag)
        self.root.geometry("1550x920")
        self.root.minsize(1240, 760)
        self.root.configure(bg=BG)

        self.home = (180.0, 760.0, NORMAL_ALT)
        self.mission_target = (1240.0, 650.0, NORMAL_ALT)
        self.target_kind = "POINT"
        self.follow_object_id: Optional[int] = None
        self.target_set = True

        self.active_count = 12
        self.launched_count = 0
        self.drones: List[Drone] = []
        self.make_drones(MAX_DRONES)

        self.world_objects = self.build_world()
        self.building_rects = self.get_building_rects()

        self.selected = 0
        self.leader = 1
        self.prev_leader = 1
        self.auto_mode = True
        self.map_zoom = 0.78
        self.cam_x, self.cam_y = self.home[0], self.home[1]
        self.yaw = math.radians(-20)
        self.follow_map = False
        self.show_grid = True
        self.show_paths = True
        self.show_objects = True
        self.show_lanes = True
        self.running = True
        self.sim_time = 0.0
        self.last_tick = time.perf_counter()
        self.fault_flash = 0.0
        self.handover_message = ""
        self.alert_text = "System ready. Choose fleet size, set a target, and launch."
        self.alert_level = "GOOD"
        self.emergency_events: List[str] = []
        self.camera_win = None
        self.camera_canvas = None
        self.camera_follow_target = True
        self.camera_preview_visible = True
        self.cesium_camera_follow = True
        self.patrol_phase = 0.0
        self.ui_update_accum = 0.0
        self.cesium_process = None
        base_dir = os.path.dirname(os.path.abspath(__file__))
        self.cesium_selection_file = os.path.join(base_dir, "cesium_selection.json")
        self.cesium_command_file = os.path.join(base_dir, "cesium_command.json")
        self.cesium_sync_accum = 0.0
        try:
            os.remove(self.cesium_command_file)
        except OSError:
            pass
        self.cesium_last_selection = None
        self.cesium_parent_ready = False

        self.build_ui()
        self.bind_keys()
        self.select_drone(0, quiet=True)
        self.recalculate_leader(force=True)
        self.draw()
        self.tick()
        self.root.after(300, self.open_cesium_map)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ------------------------- World -------------------------
    def make_drones(self, n):
        starts = []
        for i in range(n):
            col = i % 8
            row = i // 8
            starts.append((self.home[0] + col * 38, self.home[1] - row * 35))
        roles = ["Coordinator", "Perception", "Mapper", "Relay", "Scout", "Reserve"]
        for i in range(n):
            self.drones.append(
                Drone(i + 1, f"UAV-{i + 1}", starts[i][0], starts[i][1], NORMAL_ALT,
                      role=roles[i % len(roles)], phase=i * 0.48)
            )

    def build_world(self):
        objs = []
        oid = 1
        buildings = [
            (120, 120, 170, 105, 100), (380, 90, 210, 120, 140), (700, 120, 145, 120, 90),
            (1030, 100, 190, 125, 155), (120, 370, 150, 105, 120), (400, 360, 220, 120, 175),
            (780, 400, 190, 120, 120), (1110, 390, 180, 120, 145), (280, 650, 170, 105, 100),
            (590, 690, 210, 120, 150), (930, 670, 210, 125, 110),
        ]
        for i, (x, y, w, d, h) in enumerate(buildings):
            objs.append(WorldObject(oid, "building", x + w / 2, y + d / 2, h, f"BLDG-{i+1}", size=max(w, d)))
            oid += 1
        tree_points = [
            (60,80),(300,70),(640,60),(910,70),(1320,80),(70,310),(300,300),(650,310),(930,300),(1360,320),
            (70,560),(300,540),(650,560),(870,540),(1360,560),(70,870),(350,875),(820,860),(1260,880),(1420,760),
            (250,480),(520,240),(870,240),(990,510),(500,560),(1080,290),(1360,650),(160,210)
        ]
        for i, (x, y) in enumerate(tree_points):
            objs.append(WorldObject(oid, "tree", x, y, 22 + (i % 4) * 5, f"TREE-{i+1}", size=16 + (i % 3) * 4))
            oid += 1
        # Moving objects used for object-following demonstration.
        vehicles = [(130, 270, 34, 0), (510, 280, 27, 0), (870, 610, -30, 0), (1080, 340, 0, 24), (690, 820, -22, 0)]
        for i, (x,y,vx,vy) in enumerate(vehicles):
            objs.append(WorldObject(oid, "vehicle", x, y, 3, f"CAR-{i+1}", True, vx, vy, 18)); oid += 1
        people = [(250, 290),(650,350),(900,350),(480,620),(1240,570),(330,540),(980,810),(750,220)]
        for i,(x,y) in enumerate(people):
            objs.append(WorldObject(oid, "human", x, y, 2, f"HUMAN-{i+1}", False, size=8)); oid += 1
        birds = [(280,180,12,8),(620,200,-10,7),(920,270,9,-8),(1280,430,-7,10)]
        for i,(x,y,vx,vy) in enumerate(birds):
            objs.append(WorldObject(oid, "bird", x, y, 75 + i*8, f"BIRD-{i+1}", True, vx, vy, 9)); oid += 1
        return objs

    def get_building_rects(self):
        return [
            (120,120,290,225),(380,90,590,210),(700,120,845,240),(1030,100,1220,225),
            (120,370,270,475),(400,360,620,480),(780,400,970,520),(1110,390,1290,510),
            (280,650,450,755),(590,690,800,810),(930,670,1140,795)
        ]

    # ------------------------- UI -------------------------
    def build_ui(self):
        top = tk.Frame(self.root, bg=PANEL, height=56)
        top.pack(fill="x")
        top.pack_propagate(False)
        tk.Label(top, text="SWARM COMMAND CENTER  |  V12", bg=PANEL, fg=TEXT, font=("Segoe UI", 17, "bold")).pack(side="left", padx=14)
        tk.Label(top, text="Predictive • Cooperative • Fault-Tolerant", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).pack(side="left")
        self.top_status = tk.Label(top, text="SYSTEM READY", bg=PANEL, fg=GOOD, font=("Segoe UI", 9, "bold"))
        self.top_status.pack(side="right", padx=12)

        # Navigation and dynamic drone selector added without replacing existing controls.
        nav = tk.Frame(top, bg=PANEL)
        nav.pack(side="right", padx=8)
        self.btn(nav, "DASHBOARD", self.show_dashboard, width=11).pack(side="left", padx=2)
        self.btn(nav, "MISSION", self.show_mission, width=9).pack(side="left", padx=2)
        self.btn(nav, "RESULTS", self.show_results, width=9).pack(side="left", padx=2)
        tk.Label(nav, text="SELECT UAV", bg=PANEL, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=(8,3))
        self.drone_select_var = tk.StringVar(value="UAV-1")
        self.drone_selector = ttk.Combobox(nav, textvariable=self.drone_select_var,
                                            values=[], state="readonly", width=11)
        self.drone_selector.pack(side="left", padx=(0,5))
        self.drone_selector.bind("<<ComboboxSelected>>", self.dropdown_select_drone)

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True)
        self.main_body = body
        self.current_page = "dashboard"
        self.results_page = None

        # Real Cesium map host. The Cesium native WebView is re-parented
        # into this Tkinter frame, so there is only one visible application window.
        self.map_frame = tk.Frame(body, bg="#07131e", highlightthickness=0)
        self.map_frame.pack(side="left", fill="both", expand=True)

        self.map_overlay = tk.Frame(
            self.map_frame,
            bg="#07131e",
            highlightthickness=0
        )
        self.map_overlay.place(relx=0.5, rely=0.5, anchor="center")

        tk.Label(
            self.map_overlay,
            text="AI DRONE 3D MAP",
            bg="#07131e",
            fg=CYAN,
            font=("Segoe UI", 20, "bold")
        ).pack()

        self.map_status_label = tk.Label(
            self.map_overlay,
            text="Starting Cesium 3D map...",
            bg="#07131e",
            fg=MUTED,
            font=("Segoe UI", 10)
        )
        self.map_status_label.pack(pady=(7, 0))

        self.map_frame.bind("<Configure>", self.on_cesium_host_resize)

        # Right side scrollable control panel.
        side_outer = tk.Frame(body, bg=PANEL, width=455)
        side_outer.pack(side="right", fill="y")
        side_outer.pack_propagate(False)
        self.side_canvas = tk.Canvas(side_outer, bg=PANEL, highlightthickness=0, width=455)
        self.side_scroll = ttk.Scrollbar(side_outer, orient="vertical", command=self.side_canvas.yview)
        self.side_canvas.configure(yscrollcommand=self.side_scroll.set)
        self.side_canvas.pack(side="left", fill="both", expand=True)
        self.side_scroll.pack(side="right", fill="y")
        self.panel = tk.Frame(self.side_canvas, bg=PANEL)
        self.panel_window = self.side_canvas.create_window((0, 0), window=self.panel, anchor="nw", width=438)
        self.panel.bind("<Configure>", lambda e: self.side_canvas.configure(scrollregion=self.side_canvas.bbox("all")))
        self.side_canvas.bind("<Configure>", lambda e: self.side_canvas.itemconfigure(self.panel_window, width=max(390, e.width-2)))

        self.build_panel_contents()

    def dropdown_select_drone(self, _event=None):
        """Select a drone from the dynamically populated top-bar dropdown."""
        label = self.drone_select_var.get().strip()
        try:
            idx = int(label.split("-")[-1]) - 1
        except (ValueError, IndexError):
            return
        if 0 <= idx < min(self.active_count, len(self.drones)):
            self.select_drone(idx)

    def _refresh_drone_dropdown(self):
        count = max(1, min(self.active_count, len(self.drones)))
        names = [self.drones[i].name for i in range(count)]
        self.drone_selector.configure(values=names)
        current = self.drones[self.selected].name if self.selected < count else names[0]
        self.drone_select_var.set(current)

    def show_dashboard(self):
        if self.results_page is not None:
            self.results_page.pack_forget()
        self.main_body.pack(fill="both", expand=True)
        self.current_page = "dashboard"
        self.root.title("Predictive & Fault-Tolerant Multi-UAV Swarm Controller V12")
        self.update_ui()

    def show_mission(self):
        # Keep the existing mission controls and map; bring mission setup into view.
        self.show_dashboard()
        self.side_canvas.yview_moveto(0)
        self.alert_text = "MISSION PAGE: use Mission Setup to set fleet size and target, then launch or start the operation."
        self.alert_level = "GOOD"
        self.update_ui()

    def show_results(self):
        self.main_body.pack_forget()
        if self.results_page is None:
            self.results_page = tk.Frame(self.root, bg=BG)
            header = tk.Frame(self.results_page, bg=PANEL)
            header.pack(fill="x", padx=12, pady=12)
            tk.Label(header, text="RESEARCH RESULTS", bg=PANEL, fg=CYAN,
                     font=("Segoe UI", 17, "bold")).pack(side="left", padx=12, pady=12)
            self.results_summary = tk.Label(self.results_page, text="", bg=BG, fg=TEXT,
                                            justify="left", anchor="w",
                                            font=("Consolas", 11))
            self.results_summary.pack(fill="x", padx=20, pady=(4, 12))
            self.results_canvas = tk.Canvas(self.results_page, bg="#081522",
                                            highlightbackground="#29465a",
                                            highlightthickness=1, height=390)
            self.results_canvas.pack(fill="both", expand=True, padx=20, pady=8)
            note = ("These metrics are calculated from the current simulation state. "
                    "They are not experimental validation or real-flight telemetry. "
                    "For publication-quality results, run repeatable trials and save each run.")
            tk.Label(self.results_page, text=note, bg=BG, fg=MUTED, wraplength=1100,
                     justify="left", font=("Segoe UI", 9)).pack(anchor="w", padx=20, pady=12)
            self.btn(self.results_page, "BACK TO MAIN DASHBOARD", self.show_dashboard,
                     width=25).pack(anchor="w", padx=20, pady=(0, 18))
        self.current_page = "results"
        self.root.title("Swarm Controller V12 | Research Results")
        self.results_page.pack(fill="both", expand=True)
        self._render_results()

    def _render_results(self):
        if self.results_page is None:
            return
        ds = self.drones[:self.active_count]
        launched = [d for d in ds if d.launched]
        active = [d for d in launched if not d.fault and not d.stopped]
        avg_battery = sum(d.energy for d in launched) / len(launched) if launched else 0.0
        avg_health = sum(d.health for d in launched) / len(launched) if launched else 0.0
        avg_signal = sum(d.comm for d in launched) / len(launched) if launched else 0.0
        avg_risk = sum(d.risk for d in launched) / len(launched) if launched else 0.0
        reached = sum(1 for d in launched if d.state in ("ARRIVED", "PATROL", "HOLD", "RETURNING", "LANDED"))
        completion = (100.0 * reached / len(launched)) if launched else 0.0
        summary = (
            f"Simulation time: {self.sim_time:.1f} s     Configured fleet: {self.active_count}     "
            f"Launched: {len(launched)}     Active/non-faulted: {len(active)}\\n"
            f"Average battery: {avg_battery:.1f}%     Average health: {avg_health:.1f}%     "
            f"Average communication: {avg_signal:.1f}%     Average risk: {avg_risk:.1f}%\\n"
            f"Mission-state indicator: {completion:.1f}%     Coordinator UAV: {self.leader}\\n"
            f"Target (simulation coordinates): X={self.mission_target[0]:.0f}, "
            f"Y={self.mission_target[1]:.0f}, Z={self.mission_target[2]:.0f} m"
        )
        self.results_summary.configure(text=summary)
        c = self.results_canvas
        c.delete("all")
        w = max(c.winfo_width(), 600)
        h = max(c.winfo_height(), 300)
        c.create_text(18, 18, text="CURRENT FLEET METRICS (SIMULATION)", anchor="nw",
                      fill=CYAN, font=("Segoe UI", 11, "bold"))
        metrics = [
            ("Battery", avg_battery, CYAN),
            ("Health", avg_health, GOOD),
            ("Signal", avg_signal, ACCENT),
            ("Mission-state indicator", completion, WARN),
        ]
        bar_top = 65
        for i, (label, value, color) in enumerate(metrics):
            y = bar_top + i * 62
            c.create_text(22, y, text=label, anchor="w", fill=TEXT,
                          font=("Segoe UI", 10, "bold"))
            c.create_rectangle(210, y-5, min(w-110, 210+max(1,w-360)), y+18,
                               fill="#1a3042", outline="")
            bar_w = max(0, (min(w-110, 210+max(1,w-360))-210) * max(0,min(100,value))/100)
            c.create_rectangle(210, y-5, 210+bar_w, y+18, fill=color, outline="")
            c.create_text(w-25, y+6, text=f"{value:.1f}%", anchor="e",
                          fill=color, font=("Consolas", 10, "bold"))
        # Per-drone battery bars
        c.create_text(18, bar_top+260, text="PER-DRONE BATTERY", anchor="nw",
                      fill=CYAN, font=("Segoe UI", 10, "bold"))
        visible = ds[:min(len(ds), 20)]
        cols = 2
        for i, d in enumerate(visible):
            col = i % cols
            row = i // cols
            x = 22 + col * (w//2)
            y = bar_top + 290 + row * 26
            c.create_text(x, y, text=f"{d.name}  {d.energy:.0f}%", anchor="w",
                          fill=TEXT, font=("Consolas", 8))
            c.create_rectangle(x+115, y-6, x+245, y+7, fill="#1a3042", outline="")
            c.create_rectangle(x+115, y-6, x+115+130*d.energy/100, y+7,
                               fill=GOOD if d.energy > 40 else WARN if d.energy > 20 else BAD,
                               outline="")

    def section(self, title):
        tk.Label(self.panel, text=title, bg=PANEL, fg=ACCENT, font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=12, pady=(10,4))

    def btn(self, parent, text, cmd, danger=False, width=16):
        return tk.Button(parent, text=text, command=cmd, width=width, bg="#1a3042", fg=(BAD if danger else TEXT),
                         activebackground="#2b4c63", activeforeground=TEXT, relief="flat", font=("Segoe UI", 8, "bold"), bd=0, pady=6)

    def build_panel_contents(self):
        # Home / navigation
        homef = tk.Frame(self.panel, bg=PANEL2, highlightbackground="#223c4f", highlightthickness=1)
        homef.pack(fill="x", padx=10, pady=(10, 4))
        tk.Label(homef, text="HOME / MISSION BASE", bg=PANEL2, fg=HOME, font=("Segoe UI", 10, "bold")).grid(row=0,column=0,columnspan=3,sticky="w",padx=8,pady=(7,3))
        self.btn(homef,"HOME VIEW",self.home_view,width=12).grid(row=1,column=0,padx=6,pady=5)
        self.btn(homef,"RETURN ALL",self.return_all_home,width=12).grid(row=1,column=1,padx=3,pady=5)
        self.btn(homef,"LAND AT HOME",self.land_at_home,width=12).grid(row=1,column=2,padx=3,pady=5)
        tk.Label(homef,text="Base: (180, 760) • Normal altitude: 55 m",bg=PANEL2,fg=MUTED,font=("Segoe UI",8)).grid(row=2,column=0,columnspan=3,sticky="w",padx=8,pady=(0,7))

        # Mission setup
        setup = tk.Frame(self.panel, bg=PANEL2, highlightbackground="#223c4f", highlightthickness=1)
        setup.pack(fill="x", padx=10, pady=4)
        tk.Label(setup,text="MISSION SETUP",bg=PANEL2,fg=ACCENT,font=("Segoe UI",10,"bold")).grid(row=0,column=0,columnspan=5,sticky="w",padx=8,pady=(7,4))
        tk.Label(setup,text="UAVs",bg=PANEL2,fg=MUTED,font=("Segoe UI",8)).grid(row=1,column=0,padx=8,sticky="w")
        self.count_var=tk.StringVar(value=str(self.active_count))
        self.count_entry=tk.Entry(setup,textvariable=self.count_var,width=9,bg="#1a3042",fg=TEXT,insertbackground=TEXT,relief="flat",justify="center")
        self.count_entry.grid(row=1,column=1,padx=3)
        self.count_entry.bind("<Return>", lambda _e: self.launch_fleet())
        self.btn(setup,"TAKEOFF",self.launch_fleet,width=11).grid(row=1,column=2,padx=3)
        self.btn(setup,"START OPERATION",self.start_operation,width=16).grid(row=1,column=3,padx=3)
        self.btn(setup,"LAND ALL",self.land_all,danger=True,width=11).grid(row=1,column=4,padx=3)
        self.btn(setup,"RESET",self.reset_scene,width=9).grid(row=1,column=5,padx=(2,7))
        tk.Label(setup,text="Target",bg=PANEL2,fg=MUTED,font=("Segoe UI",8)).grid(row=2,column=0,padx=8,pady=(7,3),sticky="w")
        self.target_mode_var=tk.StringVar(value="POINT")
        target_menu=ttk.Combobox(setup,textvariable=self.target_mode_var,values=["POINT","FOLLOW OBJECT"],state="readonly",width=13)
        target_menu.grid(row=2,column=1,pady=(7,3)); target_menu.bind("<<ComboboxSelected>>",lambda e:self.target_mode_changed())
        self.tx_var=tk.StringVar(value="1240"); self.ty_var=tk.StringVar(value="650"); self.tz_var=tk.StringVar(value="55")
        for col,var in [(2,self.tx_var),(3,self.ty_var),(4,self.tz_var)]:
            tk.Entry(setup,textvariable=var,width=7,bg="#182d3e",fg=TEXT,insertbackground=TEXT,relief="flat").grid(row=2,column=col,padx=2,pady=(7,3))
        self.btn(setup,"SET",self.set_target_fields,width=10).grid(row=3,column=4,padx=(3,7),pady=(3,7))
        tk.Label(setup,text="X / Y / Z(m)",bg=PANEL2,fg=MUTED,font=("Segoe UI",8)).grid(row=3,column=1,columnspan=2,sticky="w",padx=8,pady=(2,7))
        self.btn(setup,"FOLLOW OBJECT",self.follow_selected_object,width=15).grid(row=3,column=2,padx=3,pady=(2,7))
        self.object_var=tk.StringVar(value="No object selected")
        tk.Label(setup,textvariable=self.object_var,bg=PANEL2,fg=CYAN,font=("Segoe UI",8),anchor="w").grid(row=4,column=0,columnspan=5,sticky="we",padx=8,pady=(0,7))
        self.distance_var=tk.StringVar(value="Route distance: -- • ETA: --")
        tk.Label(setup,textvariable=self.distance_var,bg=PANEL2,fg=GOOD,font=("Consolas",8),anchor="w").grid(row=5,column=0,columnspan=6,sticky="we",padx=8,pady=(0,7))

        # Main controls
        self.section("MISSION CONTROL")
        row=tk.Frame(self.panel,bg=PANEL); row.pack(fill="x",padx=10)
        self.auto_btn=self.btn(row,"PREDICTIVE AUTO",self.toggle_auto,width=16); self.auto_btn.pack(side="left",padx=(0,5))
        self.follow_btn=self.btn(row,"FOLLOW UAV",self.toggle_follow,width=13); self.follow_btn.pack(side="left")
        row=tk.Frame(self.panel,bg=PANEL); row.pack(fill="x",padx=10,pady=4)
        self.cam_btn=self.btn(row,"DRONE CAMERA: ON",self.toggle_camera_preview,width=16); self.cam_btn.pack(side="left",padx=(0,5))
        row=tk.Frame(self.panel,bg=PANEL); row.pack(fill="x",padx=10,pady=4)
        self.stop_btn=self.btn(row,"EMERGENCY STOP",self.emergency_stop,danger=True,width=16); self.stop_btn.pack(side="left",padx=(0,5))
        self.fault_btn=self.btn(row,"SIMULATE SIGNAL LOSS",self.inject_fault,danger=True,width=17); self.fault_btn.pack(side="left")
        row=tk.Frame(self.panel,bg=PANEL); row.pack(fill="x",padx=10,pady=4)
        self.recover_btn=self.btn(row,"RECOVER UAV",self.recover_selected,width=13); self.recover_btn.pack(side="left",padx=(0,5))
        self.hazard_btn=self.btn(row,"SIMULATE HAZARD",self.simulate_hazard,danger=True,width=16); self.hazard_btn.pack(side="left")
        row=tk.Frame(self.panel,bg=PANEL); row.pack(fill="x",padx=10,pady=(0,4))
        self.low_bat_btn=self.btn(row,"TEST LOW BATTERY",self.test_low_battery,danger=True,width=16); self.low_bat_btn.pack(side="left",padx=(0,5))
        self.safe_climb_btn=self.btn(row,"TEST CRITICAL CLIMB",self.test_critical_climb,danger=True,width=17); self.safe_climb_btn.pack(side="left")
        row=tk.Frame(self.panel,bg=PANEL); row.pack(fill="x",padx=10,pady=(2,0))

        # Selected sensor view with independent scrollable text and camera thumbnail
        self.section("SELECTED UAV / SENSOR VIEW")
        sensor=tk.Frame(self.panel,bg=PANEL2,highlightbackground="#2a445a",highlightthickness=1)
        sensor.pack(fill="x",padx=10)
        self.sensor_header=tk.Label(sensor,text="UAV-1",bg=PANEL2,fg=CYAN,font=("Segoe UI",11,"bold")); self.sensor_header.pack(anchor="w",padx=10,pady=(8,2))
        self.sensor_info=tk.Text(sensor,height=8,bg="#091723",fg=TEXT,insertbackground=TEXT,font=("Consolas",8),relief="flat",wrap="word")
        self.sensor_info.pack(fill="x",padx=8,pady=4)
        self.sensor_info.configure(state="disabled")
        self.sensor_canvas=tk.Canvas(sensor,height=175,bg="#07131e",highlightthickness=1,highlightbackground="#29465a")
        self.sensor_canvas.pack(fill="x",padx=8,pady=(4,6))
        self.sensor_canvas.bind("<MouseWheel>",lambda e:"break")
        self.detect_label=tk.Label(sensor,text="Detections: --",bg=PANEL2,fg=MUTED,font=("Consolas",8),justify="left")
        self.detect_label.pack(anchor="w",padx=10,pady=(0,8))

        # Dynamic fleet monitor
        self.section("FLEET MONITOR")
        fleet_outer=tk.Frame(self.panel,bg=PANEL2,highlightbackground="#223c4f",highlightthickness=1)
        fleet_outer.pack(fill="x",padx=10)
        tk.Label(fleet_outer,text="Live fleet status (dynamic count)",bg=PANEL2,fg=MUTED,font=("Segoe UI",8)).pack(anchor="w",padx=8,pady=(6,3))
        self.fleet_tree=ttk.Treeview(fleet_outer,columns=("uav","state","role","alt","bat","comm","health","risk"),show="headings",height=9)
        headers=[("uav","UAV",70),("state","STATE",84),("role","ROLE",78),("alt","ALT",52),("bat","BAT",50),("comm","SIG",48),("health","HLTH",52),("risk","RISK",48)]
        for key,title,width in headers:
            self.fleet_tree.heading(key,text=title); self.fleet_tree.column(key,width=width,anchor="center",stretch=False)
        fleet_scroll=ttk.Scrollbar(fleet_outer,orient="vertical",command=self.fleet_tree.yview)
        self.fleet_tree.configure(yscrollcommand=fleet_scroll.set)
        self.fleet_tree.pack(side="left",fill="x",expand=True,padx=(7,0),pady=5)
        fleet_scroll.pack(side="right",fill="y",padx=(0,7),pady=5)
        self.fleet_tree.bind("<<TreeviewSelect>>",self.tree_select)

        self.chart_canvas=tk.Canvas(fleet_outer,height=155,bg="#081522",highlightthickness=1,highlightbackground="#29465a")
        self.chart_canvas.pack(fill="x",padx=7,pady=(2,7))

        self.alert_label=tk.Label(self.panel,text="",bg=PANEL,fg=TEXT,justify="left",wraplength=410,font=("Segoe UI",8))
        self.alert_label.pack(anchor="w",padx=12,pady=(6,12))

    # ------------------------- Input -------------------------
    def bind_keys(self):
        self.root.bind("<KeyPress>",self.on_key)

    def on_key(self,e):
        k=e.keysym.lower()
        if k=="escape":
            self.running=False; self.root.destroy(); return
        if k.isdigit():
            num=10 if k=="0" else int(k)
            if 1<=num<=len(self.drones): self.select_drone(num-1)
        elif k=="m": self.toggle_auto()
        elif k=="c": self.toggle_follow()
        elif k=="f": self.inject_fault()
        elif k=="r": self.recover_selected()
        elif k=="h": self.return_selected_home()
        elif k=="b": self.return_all_home()
        elif k=="space": self.emergency_stop()
        elif k in ("w","a","s","d","q","e","up","down","left","right"): self.manual_move(k)

    def select_drone(self,idx,quiet=False):
        if idx<0 or idx>=len(self.drones): return
        self.selected=idx
        for i,d in enumerate(self.drones): d.selected=(i==idx)
        if not quiet:
            self.alert_text=f"Selected {self.drones[idx].name}. Sensor view updated."
            self.alert_level="GOOD"
        self.update_ui()
        self.write_cesium_command("SELECT_UAV")
        self.draw()

    def tree_select(self,_=None):
        sel=self.fleet_tree.selection()
        if not sel: return
        iid=sel[0]
        try: idx=int(iid)-1
        except: return
        self.select_drone(idx)

    def start_pan(self,event):
        self._pan_start=(event.x,event.y,self.cam_x,self.cam_y)

    def drag_pan(self,event):
        if not hasattr(self,"_pan_start"): return
        sx,sy,cx,cy=self._pan_start
        dx=(event.x-sx)/max(self.map_zoom,0.01)
        dy=(event.y-sy)/max(self.map_zoom*0.58,0.01)
        c=math.cos(self.yaw); ss=math.sin(self.yaw)
        self.cam_x=clamp(cx-dx*c-dy*ss,0,WORLD_W)
        self.cam_y=clamp(cy+dx*ss-dy*c,0,WORLD_H)
        self.draw()

    def on_map_click(self,event):
        # Drone click -> select; object click -> select object-follow target; otherwise set point target.
        if self.canvas.winfo_width()<10: return
        for d in self.drones[:self.active_count]:
            if not d.launched: continue
            sx,sy=self.project(d.x,d.y,d.z)
            if math.hypot(event.x-sx,event.y-sy)<13:
                self.select_drone(d.idx-1); return
        if self.show_objects:
            for o in self.world_objects:
                if o.kind not in ("vehicle","human","bird","tree","building"): continue
                sx,sy=self.project(o.x,o.y,max(o.z,3))
                if math.hypot(event.x-sx,event.y-sy)<14:
                    self.follow_object_id=o.oid; self.target_kind="OBJECT"; self.target_mode_var.set("FOLLOW OBJECT")
                    self.object_var.set(f"Following: {o.label} ({o.kind})")
                    self.alert_text=f"Object target selected: {o.label}. Drones will follow, not collide with the object."
                    self.alert_level="GOOD"
                    self.draw(); return
        wx,wy=self.unproject_ground(event.x,event.y)
        self.target_kind="POINT"; self.target_mode_var.set("POINT"); self.follow_object_id=None
        self.mission_target=(wx,wy,self.target_z())
        self.tx_var.set(f"{wx:.0f}"); self.ty_var.set(f"{wy:.0f}")
        self.alert_text=f"Mission target set to ({wx:.0f},{wy:.0f},{self.mission_target[2]:.0f}m)."
        self.alert_level="GOOD"
        self.draw()

    def on_mousewheel_map(self,e): self.zoom_map(1 if e.delta>0 else -1)

    # ------------------------- Mission -------------------------
    def target_z(self):
        try: return clamp(float(self.tz_var.get()),MIN_ALT,SIM_MAX_ALT)
        except: return NORMAL_ALT

    def target_mode_changed(self):
        mode=self.target_mode_var.get()
        if mode=="POINT":
            self.target_kind="POINT"; self.follow_object_id=None; self.object_var.set("No object selected")
        else:
            self.target_kind="OBJECT"
            if self.follow_object_id is None:
                # choose a vehicle by default for quick demonstration
                candidates=[o for o in self.world_objects if o.kind in ("vehicle","human","bird")]
                if candidates:
                    self.follow_object_id=candidates[0].oid
                    o=candidates[0]; self.object_var.set(f"Following: {o.label} ({o.kind})")
        self.alert_text="Target mode changed."; self.alert_level="GOOD"

    def set_target_fields(self):
        try:
            x=float(self.tx_var.get()); y=float(self.ty_var.get()); z=float(self.tz_var.get())
        except ValueError:
            self.alert_text="Invalid target coordinates."; self.alert_level="BAD"; return
        self.target_kind="POINT"; self.target_mode_var.set("POINT"); self.follow_object_id=None
        self.mission_target=(clamp(x,40,WORLD_W-40),clamp(y,40,WORLD_H-40),clamp(z,MIN_ALT,SIM_MAX_ALT))
        self.object_var.set("No object selected")
        self.alert_text=f"Point target set: ({self.mission_target[0]:.0f}, {self.mission_target[1]:.0f}, {self.mission_target[2]:.0f}m)."
        self.alert_level="GOOD"

    def follow_selected_object(self):
        # Find nearest visible object to selected UAV if none was clicked.
        d=self.drones[self.selected]
        candidates=[o for o in self.world_objects if o.kind in ("vehicle","human","bird","tree","building")]
        if not candidates: return
        o=min(candidates,key=lambda obj:dist((obj.x,obj.y),(d.x,d.y)))
        self.follow_object_id=o.oid; self.target_kind="OBJECT"; self.target_mode_var.set("FOLLOW OBJECT")
        self.object_var.set(f"Following: {o.label} ({o.kind})")
        self.alert_text=f"Target lock acquired: {o.label}. Formation will maintain a safe following distance."
        self.alert_level="GOOD"

    def current_target(self):
        if self.target_kind=="OBJECT" and self.follow_object_id is not None:
            obj=self.get_object(self.follow_object_id)
            if obj:
                return (obj.x,obj.y,self.target_z()), obj
        return self.mission_target, None

    def get_object(self,oid):
        for o in self.world_objects:
            if o.oid==oid: return o
        return None

    def launch_fleet(self):
        try: n=int(clamp(int(self.count_var.get()),1,MAX_DRONES))
        except: n=12
        self.active_count=n; self.launched_count=0
        for i,d in enumerate(self.drones):
            d.launched=i<n; d.fault=False; d.stopped=False; d.safe_shutdown=False; d.health=100; d.energy=96-random.random()*4
            d.comm=98; d.confidence=94; d.mode="AUTO" if self.auto_mode else "MANUAL"; d.state="TAKEOFF" if d.launched else "READY"
            d.status_note="Launching" if d.launched else "Staged"
            d.x=self.home[0]+(i%8)*38; d.y=self.home[1]-(i//8)*34; d.z=22+min(i//8,4)*3
            d.trail.clear(); d.risk=0; d.vx=d.vy=d.vz=0
            if d.launched: self.launched_count+=1
        self.recalculate_leader(force=True)
        self.alert_text=f"TAKEOFF: {n} UAV(s) airborne. Fleet monitor generated dynamically."
        self.alert_level="GOOD"
        self.draw()
        self.write_cesium_command("TAKEOFF")

    def land_all(self):
        self.return_all_home(land=True)

    def return_selected_home(self):
        d=self.drones[self.selected]
        if not d.launched or d.fault: return
        d.state="RETURN HOME"; d.mode="RTH"; d.status_note="Returning to base"
        self.alert_text=f"{d.name} returning to home base."; self.alert_level="WARN"

    def return_all_home(self,land=False):
        for d in self.drones[:self.active_count]:
            if d.launched and not d.fault:
                d.state="RETURN HOME"; d.mode="RTH"; d.status_note="Returning to base"
                if land: d.status_note="Returning / land"
        self.alert_text="All airborne UAVs commanded to return home."; self.alert_level="WARN"

    def land_at_home(self):
        for d in self.drones[:self.active_count]:
            if dist((d.x,d.y),self.home[:2])<HOME_RADIUS and d.launched and not d.fault:
                d.z=max(0,d.z-12)
                if d.z<=5:
                    d.z=0; d.launched=False; d.state="LANDED"; d.mode="GROUND"; self.launched_count=max(0,self.launched_count-1)
        self.alert_text="UAVs inside the home zone were landed."; self.alert_level="GOOD"

    def reset_scene(self):
        self.active_count=12; self.count_var.set("12"); self.launched_count=0; self.auto_mode=True
        self.follow_object_id=None; self.target_kind="POINT"; self.target_mode_var.set("POINT")
        self.mission_target=(1240,650,NORMAL_ALT); self.tx_var.set("1240"); self.ty_var.set("650"); self.tz_var.set(str(int(NORMAL_ALT)))
        self.object_var.set("No object selected"); self.cam_x,self.cam_y=self.home[:2]
        for i,d in enumerate(self.drones):
            d.launched=False; d.state="READY"; d.mode="AUTO"; d.fault=False; d.safe_shutdown=False; d.stopped=False; d.health=100; d.energy=96; d.comm=98; d.confidence=94
            d.x=self.home[0]+(i%8)*38; d.y=self.home[1]-(i//8)*34; d.z=0; d.trail.clear(); d.risk=0
        self.alert_text="Reset complete. Set fleet size, set target/object, and launch."; self.alert_level="GOOD"
        self.recalculate_leader(force=True); self.draw()

    def toggle_auto(self):
        self.auto_mode=not self.auto_mode
        self.alert_text="Predictive AUTO enabled." if self.auto_mode else "Manual assistance enabled."
        self.alert_level="GOOD"

    def toggle_follow(self):
        self.follow_map=not self.follow_map
        self.cesium_camera_follow=self.follow_map
        self.alert_text="Cesium camera follows selected UAV." if self.follow_map else "Cesium map camera free view."
        self.write_cesium_command("FOLLOW_ON" if self.follow_map else "FOLLOW_OFF")

    def toggle_camera_preview(self):
        self.camera_preview_visible = not self.camera_preview_visible
        self.cesium_camera_follow = self.camera_preview_visible
        if self.camera_preview_visible:
            self.sensor_canvas.pack(fill="x",padx=8,pady=(4,6))
            self.cam_btn.configure(text="DRONE CAMERA: ON")
            self.alert_text = f"Live camera ON • {self.drones[self.selected].name} • Cesium camera following UAV."
        else:
            self.sensor_canvas.pack_forget()
            self.cam_btn.configure(text="DRONE CAMERA: OFF")
            self.alert_text = "Live camera OFF • Cesium map returned to free view."
        self.alert_level = "GOOD"
        self.write_cesium_command("CAMERA_ON" if self.camera_preview_visible else "CAMERA_OFF")
        self.update_ui()

    def emergency_stop(self):
        d=self.drones[self.selected]
        if not d.launched: return
        d.stopped=not d.stopped; d.state="STOPPED" if d.stopped else "TRANSIT"; d.mode="STOP" if d.stopped else "AUTO"
        self.alert_text=f"{d.name}: emergency stop." if d.stopped else f"{d.name}: resumed."
        self.alert_level="BAD" if d.stopped else "WARN"

    def inject_fault(self):
        d=self.drones[self.selected]
        if not d.launched or d.fault: return
        old=self.leader
        d.fault=True; d.state="SIGNAL LOST"; d.mode="FAULT"; d.health=0; d.comm=0; d.vx=d.vy=d.vz=0; d.status_note="Signal lost"
        self.recalculate_leader(force=True)
        if self.leader!=old:
            self.handover_message=f"INSTANT COORDINATOR HANDOVER: UAV-{old} → UAV-{self.leader}"
        else:
            self.handover_message="FAULT DETECTED: no alternate coordinator available"
        self.fault_flash=1.8; self.alert_text=f"{d.name} lost signal. Swarm reorganization triggered immediately."; self.alert_level="BAD"

    def recover_selected(self):
        d=self.drones[self.selected]
        d.fault=False; d.safe_shutdown=False; d.stopped=False; d.health=72; d.comm=72; d.confidence=74; d.energy=max(d.energy,35)
        d.launched=True; d.state="REJOINING"; d.mode="AUTO"; d.status_note="Rejoining swarm"
        self.alert_text=f"{d.name} is rejoining the swarm."; self.alert_level="WARN"; self.recalculate_leader(force=True)

    def test_low_battery(self):
        d=self.drones[self.selected]
        if not d.launched or d.fault: return
        d.energy=8.0
        self.alert_text=f"{d.name}: low-battery test set to 8%. Automatic return-to-home logic will trigger."
        self.alert_level="WARN"

    def test_critical_climb(self):
        d=self.drones[self.selected]
        if not d.launched or d.fault: return
        d.energy=max(d.energy,55.0)
        d.risk=100.0
        d.status_note="Critical hazard test → climb / separation"
        self.alert_text=f"{d.name}: critical-hazard test triggered. UAV will climb toward {SAFE_ALT:.0f} m and move away."
        self.alert_level="BAD"

    def simulate_hazard(self):
        d=self.drones[self.selected]
        if d.launched and not d.fault:
            d.risk=100; d.status_note="Critical hazard detected"
            self.alert_text=f"Critical hazard simulated near {d.name}: safety logic will climb and increase separation."
            self.alert_level="BAD"

    # ------------------------- Prediction / control -------------------------
    def recalculate_leader(self,force=False):
        eligible=[d for d in self.drones[:self.active_count] if d.launched and not d.fault and not d.stopped and not d.safe_shutdown]
        if not eligible:
            return
        # Reliability plus mission relevance, no permanent leader.
        scored=[]
        for d in eligible:
            center=0.0
            if self.target_kind=="OBJECT" and self.follow_object_id:
                obj=self.get_object(self.follow_object_id)
                if obj: center=max(0,100-dist((d.x,d.y),(obj.x,obj.y))/12)
            else:
                center=max(0,100-dist((d.x,d.y),self.mission_target[:2])/18)
            score=d.reliability*0.62+center*0.16+d.confidence*0.12+d.comm*0.10
            scored.append((score,d))
        scored.sort(key=lambda x:x[0],reverse=True)
        candidate=scored[0][1].idx
        current=next((d for d in eligible if d.idx==self.leader),None)
        if force or current is None:
            self.prev_leader=self.leader; self.leader=candidate
        elif candidate!=self.leader:
            cur_score=next(s for s,d in scored if d.idx==self.leader) if any(d.idx==self.leader for _,d in scored) else -1
            best_score=scored[0][0]
            if best_score>cur_score+6:
                self.prev_leader=self.leader; self.leader=candidate

    def line_hits_building(self,x1,y1,x2,y2,margin=18):
        # Samples a line; good enough for visual simulation.
        n=max(2,int(dist((x1,y1),(x2,y2))/12))
        for i in range(n+1):
            t=i/n; x=x1+(x2-x1)*t; y=y1+(y2-y1)*t
            for rx1,ry1,rx2,ry2 in self.building_rects:
                if rx1-margin<=x<=rx2+margin and ry1-margin<=y<=ry2+margin:
                    return True
        return False

    def nearest_hazard(self,d):
        risk=0.0; hazard=None
        for rx1,ry1,rx2,ry2 in self.building_rects:
            px=clamp(d.x,rx1,rx2); py=clamp(d.y,ry1,ry2)
            dd=dist((d.x,d.y),(px,py))
            if dd<SENSOR_RANGE:
                r=(SENSOR_RANGE-dd)/SENSOR_RANGE*80
                if r>risk: risk=r; hazard=(px,py)
        for o in self.world_objects:
            if o.kind in ("vehicle","human","bird"):
                dd=dist((d.x,d.y),(o.x,o.y))
                if dd<45:
                    r=(45-dd)/45*75
                    if r>risk: risk=r; hazard=(o.x,o.y)
        return clamp(risk,0,100),hazard

    def formation_offset(self,d):
        rel=d.idx-1
        side=((rel%5)-2.0)*22
        back=(rel//5)*34
        return side,back

    def neighbor_avoidance(self,d):
        ax=ay=0.0
        for other in self.drones[:self.active_count]:
            if other is d or not other.launched or other.fault: continue
            dd=dist((d.x,d.y),(other.x,other.y))
            if 1.0<dd<32.0:
                ux,uy=unit(d.x-other.x,d.y-other.y)
                strength=(32.0-dd)/32.0
                ax+=ux*strength; ay+=uy*strength
        return ax,ay

    def sensor_avoidance(self,d,tx,ty):
        # Predict the corridor ahead. Buildings are treated as solid obstacles
        # at low altitude; the UAV chooses the nearest safe corner instead of
        # waiting until it collides.
        dx,dy=tx-d.x,ty-d.y
        ux,uy=unit(dx,dy)
        if ux==0 and uy==0: return tx,ty,False
        look=min(max(55.0,d.max_speed*4.0),160.0)
        probe_x=d.x+ux*look; probe_y=d.y+uy*look
        blocking=[]
        for rect in self.building_rects:
            # At high altitude, allow a building to be overflown only if the
            # simulated building height is safely below the leader altitude.
            cx=(rect[0]+rect[2])/2; cy=(rect[1]+rect[3])/2
            bh=0.0
            for o in self.world_objects:
                if o.kind=="building" and abs(o.x-cx)<max(20,(rect[2]-rect[0])*0.55) and abs(o.y-cy)<max(20,(rect[3]-rect[1])*0.55):
                    bh=max(bh,o.z)
            if d.z>bh+12: continue
            if segment_intersects_rect(d.x,d.y,probe_x,probe_y,rect,SAFE_CLEARANCE):
                blocking.append((dist((d.x,d.y),(cx,cy)),rect,bh))
        if blocking:
            _,rect,_=min(blocking,key=lambda q:q[0])
            r=(rect[0]-SAFE_CLEARANCE,rect[1]-SAFE_CLEARANCE,rect[2]+SAFE_CLEARANCE,rect[3]+SAFE_CLEARANCE)
            corners=[(r[0],r[1]),(r[0],r[3]),(r[2],r[1]),(r[2],r[3])]
            valid=[]
            for c in corners:
                if not any(rx1<=c[0]<=rx2 and ry1<=c[1]<=ry2 for rx1,ry1,rx2,ry2 in self.building_rects):
                    score=dist((d.x,d.y),c)+dist(c,(tx,ty))
                    valid.append((score,c))
            if valid:
                _,wp=min(valid,key=lambda q:q[0])
                return wp[0],wp[1],True
        # Moving-object sensor avoidance.
        for o in self.world_objects:
            if not o.moving or o.kind not in ("vehicle","human","bird"): continue
            dd=dist((d.x,d.y),(o.x,o.y))
            if dd>SENSOR_RANGE: continue
            relx,rely=o.x-d.x,o.y-d.y
            forward=relx*ux+rely*uy
            lateral=abs(relx*uy-rely*ux)
            if 0<forward<look and lateral<22:
                sx,sy=unit(d.x-o.x,d.y-o.y)
                if sx==0 and sy==0: sx,sy=-uy,ux
                return d.x+sx*55,d.y+sy*55,True
        return tx,ty,False

    def safe_target_away(self,d,hazard):
        if hazard is None: return d.x,d.y
        ux,uy=unit(d.x-hazard[0],d.y-hazard[1])
        if ux==0 and uy==0: ux,uy=1,0
        return clamp(d.x+ux*90,40,WORLD_W-40), clamp(d.y+uy*90,40,WORLD_H-40)

    def control_drone(self,d,dt):
        if not d.launched: return
        if d.fault:
            d.state="SIGNAL LOST"; return
        if d.stopped:
            d.state="STOPPED"; d.vx=d.vy=d.vz=0; return

        # Energy-aware mission safety.
        if d.energy<=CRITICAL_BATTERY:
            d.state="RETURN HOME"; d.mode="RTH"; d.status_note="Critical battery → RTH"
        elif d.energy<=LOW_BATTERY and d.state not in ("RETURN HOME","SAFE SHUTDOWN"):
            d.state="RETURN HOME"; d.mode="RTH"; d.status_note="Low battery → RTH"

        risk,hazard=self.nearest_hazard(d); d.risk=risk
        if risk>=92 and d.state not in ("RETURN HOME","SAFE SHUTDOWN"):
            d.state="EMERGENCY AVOID"; d.mode="AVOID"; d.status_note="Sensor emergency avoidance"
        elif d.state=="EMERGENCY AVOID" and risk<45:
            d.state="TRANSIT"; d.mode="AUTO"; d.status_note="Obstacle cleared"

        leader=next((x for x in self.drones if x.idx==self.leader and x.launched),d)
        if d.state=="RETURN HOME":
            tx,ty,tz=self.home
            if dist((d.x,d.y),self.home[:2])<HOME_RADIUS:
                d.z=max(0,d.z-22*dt); d.vx=d.vy=0; d.vz=-22
                if d.z<=4:
                    d.z=0; d.launched=False; d.state="LANDED"; d.mode="GROUND"; d.status_note="Landed at home"; self.launched_count=max(0,self.launched_count-1)
                    return
        elif d.state=="EMERGENCY AVOID":
            tx,ty=safe_x,safe_y=self.safe_target_away(d,hazard); tz=LEADER_ALT if d.idx==self.leader else CRUISE_ALT+8
        elif self.target_kind=="OBJECT" and self.follow_object_id:
            obj=self.get_object(self.follow_object_id)
            if obj:
                target=(obj.x,obj.y); ux,uy=unit(d.x-target[0],d.y-target[1])
                if ux==0 and uy==0: ux,uy=1,0
                base_x=target[0]+ux*FOLLOW_DISTANCE; base_y=target[1]+uy*FOLLOW_DISTANCE
                side,back=self.formation_offset(d)
                tx=base_x-uy*side-ux*back; ty=base_y+ux*side-uy*back; tz=LEADER_ALT if d.idx==self.leader else CRUISE_ALT
                d.status_note=f"Sensor tracking {obj.label}"
            else:
                tx,ty,tz=self.mission_target
        elif d.idx==self.leader:
            target_distance=dist((d.x,d.y),self.mission_target[:2])
            if target_distance<=TARGET_PATROL_RADIUS+18:
                angle=self.patrol_phase
                tx=self.mission_target[0]+math.cos(angle)*TARGET_PATROL_RADIUS
                ty=self.mission_target[1]+math.sin(angle)*TARGET_PATROL_RADIUS
                tz=LEADER_ALT
                d.state="TARGET PATROL"; d.status_note="Navigator: target-area survey"
            else:
                tx,ty=self.mission_target[:2]; tz=LEADER_ALT
                d.state="NAVIGATING"; d.status_note="Coordinator: high-altitude navigation"
        else:
            # Members receive the coordinator's position and direction and
            # maintain a low-altitude formation behind/beside it.
            lh=math.atan2(leader.vy,leader.vx) if math.hypot(leader.vx,leader.vy)>1 else math.atan2(self.mission_target[1]-leader.y,self.mission_target[0]-leader.x)
            side,back=self.formation_offset(d)
            cs,sn=math.cos(lh),math.sin(lh)
            tx=leader.x-cs*back-sn*side; ty=leader.y-sn*back+cs*side; tz=clamp(leader.z-40+(d.idx%3-1)*2,CRUISE_ALT,CRUISE_ALT+8)
            d.state="FORMATION" if dist((d.x,d.y),(tx,ty))<35 else "TRANSIT"
            d.status_note=f"Shared nav: coordinator UAV-{self.leader}"

        # Predictive sensor avoidance is applied before the motion command.
        if d.state not in ("RETURN HOME","EMERGENCY AVOID"):
            tx,ty,avoiding=self.sensor_avoidance(d,tx,ty)
            if avoiding:
                d.state="OBSTACLE AVOID"; d.mode="AVOID"; d.status_note="Sensor detected obstacle → steering around"
            elif d.mode=="AVOID":
                d.mode="AUTO"

        # Separation is a shared swarm safety rule.
        nax,nay=self.neighbor_avoidance(d)
        tx+=nax*45; ty+=nay*45
        dx,dy=tx-d.x,ty-d.y; distance=math.hypot(dx,dy); ux,uy=unit(dx,dy)
        if d.state=="TARGET PATROL": desired_speed=PATROL_SPEED
        elif d.idx==self.leader: desired_speed=LEADER_SPEED
        else: desired_speed=CRUISE_SPEED
        desired_speed=min(desired_speed,d.max_speed)
        if distance<12: desired_speed*=distance/12
        if d.energy<25: desired_speed*=0.65
        d.vx=ux*desired_speed; d.vy=uy*desired_speed
        desired_z=tz
        d.vz=clamp((desired_z-d.z)*1.4,-12,12)
        d.x=clamp(d.x+d.vx*dt,30,WORLD_W-30); d.y=clamp(d.y+d.vy*dt,30,WORLD_H-30); d.z=clamp(d.z+d.vz*dt,8,SIM_MAX_ALT)

        # Shared telemetry: signal quality and confidence depend on swarm spacing.
        nearest=min((dist((d.x,d.y),(o.x,o.y)) for o in self.drones[:self.active_count] if o is not d and o.launched),default=1000)
        d.comm=clamp(99-nearest*0.15+random.uniform(-0.5,0.5),45,99)
        d.confidence=clamp(98-random.uniform(0,2)-max(0,d.risk-40)*0.3,50,99)
        d.energy=clamp(d.energy-(0.025+0.0009*(abs(d.vx)+abs(d.vy))+0.00035*d.z)*dt*4,0,100)
        d.health=clamp(d.health+(0.02 if d.energy>25 else -0.12)*dt,0,100)

    def manual_move(self,k):
        d=self.drones[self.selected]
        if not d.launched or d.fault: return
        d.mode="MANUAL"; d.state="MANUAL"
        step=55
        vx=vy=vz=0
        if k in ("w","up"): vy+=step
        if k in ("s","down"): vy-=step
        if k in ("a","left"): vx-=step
        if k in ("d","right"): vx+=step
        if k=="q": vz+=step
        if k=="e": vz-=step
        d.x=clamp(d.x+vx*0.08,30,WORLD_W-30); d.y=clamp(d.y+vy*0.08,30,WORLD_H-30); d.z=clamp(d.z+vz*0.08,0,SIM_MAX_ALT)
        d.vx,d.vy,d.vz=vx,vy,vz

    # ------------------------- Simulation -------------------------
    def update_objects(self,dt):
        for o in self.world_objects:
            if not o.moving: continue
            o.x+=o.vx*dt; o.y+=o.vy*dt
            if o.x<40 or o.x>WORLD_W-40: o.vx*=-1
            if o.y<40 or o.y>WORLD_H-40: o.vy*=-1

    def update(self,dt):
        self.sim_time+=dt
        self.patrol_phase=(self.patrol_phase + dt*0.32)%(2*math.pi)
        self.update_objects(dt)
        for d in self.drones[:self.active_count]:
            if d.launched:
                if self.auto_mode: self.control_drone(d,dt)
                else:
                    if d.state not in ("RETURN HOME","SAFE SHUTDOWN","SIGNAL LOST"): d.state="MANUAL"
                    if d.state=="RETURN HOME": self.control_drone(d,dt)
                if d.launched:
                    d.trail.append((d.x,d.y,d.z))
                    if len(d.trail)>90: d.trail.pop(0)
        old=self.leader; self.recalculate_leader()
        if self.leader!=old:
            self.handover_message=f"INSTANT COORDINATOR HANDOVER: UAV-{old} → UAV-{self.leader}"
            self.alert_text=self.handover_message; self.alert_level="WARN"; self.fault_flash=1.5
        self.fault_flash=max(0,self.fault_flash-dt)
        if self.follow_map and self.drones[self.selected].launched:
            d=self.drones[self.selected]; self.cam_x += (d.x-self.cam_x)*min(1,dt*2); self.cam_y+=(d.y-self.cam_y)*min(1,dt*2)
        if self.camera_win is not None and self.camera_win.winfo_exists(): self.update_camera()
        self.ui_update_accum+=dt
        if self.ui_update_accum>0.10:
            self.ui_update_accum=0; self.update_ui()
            if self.cesium_process is not None and self.cesium_process.poll() is None:
                self.write_cesium_command("UPDATE")

    # ------------------------- Map / drawing -------------------------
    def project(self,x,y,z=0):
        cw=max(1,self.canvas.winfo_width()); ch=max(1,self.canvas.winfo_height())
        dx=x-self.cam_x; dy=y-self.cam_y; c=math.cos(self.yaw); s=math.sin(self.yaw)
        rx=dx*c-dy*s; ry=dx*s+dy*c
        sx=cw*0.50+rx*self.map_zoom
        sy=ch*0.53+ry*self.map_zoom*0.58-z*self.map_zoom*0.92
        return sx,sy

    def unproject_ground(self,sx,sy):
        cw=max(1,self.canvas.winfo_width()); ch=max(1,self.canvas.winfo_height())
        rx=(sx-cw*0.50)/max(self.map_zoom,0.01); ry=(sy-ch*0.53)/max(self.map_zoom*0.58,0.01)
        c=math.cos(self.yaw); s=math.sin(self.yaw)
        dx=rx*c+ry*s; dy=-rx*s+ry*c
        return clamp(self.cam_x+dx,30,WORLD_W-30), clamp(self.cam_y+dy,30,WORLD_H-30)

    def zoom_map(self,delta):
        self.map_zoom=clamp(self.map_zoom+(0.09 if delta>0 else -0.09),0.35,2.2)
        self.alert_text=f"Map zoom: {self.map_zoom:.2f}x"; self.alert_level="GOOD"; self.draw()

    def home_view(self):
        self.cam_x,self.cam_y=self.home[:2]; self.map_zoom=0.62; self.follow_map=False
        self.alert_text="Map returned to HOME view."; self.alert_level="GOOD"; self.draw()

    def draw(self):
        # Legacy 2D simulation renderer disabled. Cesium is the only map.
        return

    def draw_world(self,c):
        corners=[self.project(0,0),self.project(WORLD_W,0),self.project(WORLD_W,WORLD_H),self.project(0,WORLD_H)]
        flat=sum(([x,y] for x,y in corners),[])
        c.create_polygon(*flat,fill=GRASS,outline="#3f6d50")
        # River / lake area.
        water=[self.project(1270,40,1),self.project(1490,40,1),self.project(1490,360,1),self.project(1320,420,1),self.project(1190,300,1)]
        c.create_polygon(*sum(([x,y] for x,y in water),[]),fill=WATER,outline="#4c90b5",width=2)
        # Roads.
        self.draw_road(c,[(40,300),(1460,300)])
        self.draw_road(c,[(490,30),(490,920)])
        self.draw_road(c,[(180,760),(800,420),(1360,780)])
        if self.show_grid:
            for x in range(80,1500,100):
                a=self.project(x,50,.5); b=self.project(x,900,.5); c.create_line(a[0],a[1],b[0],b[1],fill="#3c604b",width=1,dash=(2,8))
            for y in range(80,950,100):
                a=self.project(50,y,.5); b=self.project(1450,y,.5); c.create_line(a[0],a[1],b[0],b[1],fill="#3c604b",width=1,dash=(2,8))
        if self.show_lanes:
            c.create_text(80,60,text="SIMULATION MAP • LOW-ALTITUDE RESEARCH ZONE",fill=CYAN,font=("Segoe UI",9,"bold"),anchor="w")
        # Buildings from world objects.
        for o in self.world_objects:
            if o.kind=="building":
                # recover rough width/depth from size for perspective only.
                w=d=o.size*0.55
                self.draw_building(c,o.x-w/2,o.y-d/2,w,d,o.z,o.label)
            elif o.kind=="tree":
                self.draw_tree(c,o.x,o.y,o.z)
        if self.show_objects:
            for o in self.world_objects:
                if o.kind in ("vehicle","human","bird"): self.draw_object(c,o)
        # Home base marker.
        hx,hy=self.project(self.home[0],self.home[1],1)
        c.create_oval(hx-24,hy-24,hx+24,hy+24,outline=HOME,width=3)
        c.create_text(hx+30,hy,text="HOME / BASE",fill=HOME,anchor="w",font=("Segoe UI",8,"bold"))

    def draw_road(self,c,pts):
        coords=[]
        for x,y in pts:
            sx,sy=self.project(x,y,1); coords.extend([sx,sy])
        c.create_line(*coords,fill=ROAD_EDGE,width=54,smooth=True)
        c.create_line(*coords,fill=ROAD,width=46,smooth=True)
        for i in range(1,18,2):
            t=i/18; x=pts[0][0]+(pts[-1][0]-pts[0][0])*t; y=pts[0][1]+(pts[-1][1]-pts[0][1])*t
            sx,sy=self.project(x,y,2); c.create_rectangle(sx-4,sy-1,sx+4,sy+1,fill="#ded7aa",outline="")

    def draw_building(self,c,x,y,w,d,h,label):
        base=[self.project(x,y),self.project(x+w,y),self.project(x+w,y+d),self.project(x,y+d)]
        top=[self.project(x,y,h),self.project(x+w,y,h),self.project(x+w,y+d,h),self.project(x,y+d,h)]
        f=lambda pts:sum(([a,b] for a,b in pts),[])
        c.create_polygon(*f([base[0],base[1],top[1],top[0]]),fill="#566875",outline="#96aab5")
        c.create_polygon(*f([base[1],base[2],top[2],top[1]]),fill="#445a69",outline="#96aab5")
        c.create_polygon(*f(top),fill=BUILDING_TOP,outline="#c1ccd1")
        c.create_text(top[0][0],top[0][1]-9,text=label,fill=TEXT,font=("Segoe UI",7,"bold"),anchor="w")
        # Roof solar/vent details.
        for k in range(3):
            px=x+15+k*(w-30)/2; py=y+15+d*0.35; sx,sy=self.project(px,py,h+2); c.create_rectangle(sx-8,sy-4,sx+8,sy+4,fill="#4a6070",outline="")

    def draw_tree(self,c,x,y,size):
        g=self.project(x,y,0); p=self.project(x,y,size*0.2)
        c.create_polygon(g[0]-5,g[1],g[0]+5,g[1],p[0]+3,p[1],p[0]-3,p[1],fill="#725039",outline="")
        for dz,r in [(size*.38,size*.30),(size*.66,size*.38),(size*.88,size*.30)]:
            q=self.project(x,y,dz); c.create_oval(q[0]-r,q[1]-r*.75,q[0]+r,q[1]+r*.75,fill=GRASS2,outline="#5b9a69")

    def draw_object(self,c,o):
        sx,sy=self.project(o.x,o.y,max(o.z,3))
        if o.kind=="vehicle":
            color=ORANGE; c.create_rectangle(sx-9,sy-5,sx+9,sy+5,fill=color,outline="#fff2d4")
            c.create_oval(sx-6,sy+3,sx-2,sy+7,fill="#17232a",outline=""); c.create_oval(sx+2,sy+3,sx+6,sy+7,fill="#17232a",outline="")
        elif o.kind=="human":
            color="#f3f5f6"; c.create_oval(sx-3,sy-8,sx+3,sy-2,fill=color,outline=""); c.create_line(sx,sy-1,sx,sy+8,fill=color,width=2)
        else:
            color=PURPLE; c.create_oval(sx-8,sy-4,sx+8,sy+4,fill=color,outline="#eadbff"); c.create_line(sx-12,sy+1,sx+12,sy+1,fill=color,width=2)
        if self.follow_object_id==o.oid:
            c.create_rectangle(sx-17,sy-13,sx+17,sy+13,outline=CYAN,width=2)
            c.create_text(sx+20,sy-10,text=f"TARGET {o.label}",fill=CYAN,anchor="w",font=("Segoe UI",7,"bold"))
        else:
            c.create_text(sx+11,sy-11,text=o.label,fill=color,anchor="w",font=("Segoe UI",7))

    def draw_target(self,c):
        if self.target_kind=="OBJECT" and self.follow_object_id:
            obj=self.get_object(self.follow_object_id)
            if not obj: return
            x,y=obj.x,obj.y; z=max(obj.z,4)
            sx,sy=self.project(x,y,z); c.create_oval(sx-18,sy-18,sx+18,sy+18,outline=CYAN,width=2); c.create_text(sx+24,sy,text=f"FOLLOW TARGET: {obj.label}",fill=CYAN,anchor="w",font=("Segoe UI",8,"bold"))
            return
        x,y,z=self.mission_target; gx,gy=self.project(x,y,0); sx,sy=self.project(x,y,z*.25)
        c.create_line(sx,sy,gx,gy,fill=CYAN,width=1,dash=(3,5)); c.create_oval(gx-14,gy-14,gx+14,gy+14,outline=ACCENT,width=2); c.create_oval(gx-4,gy-4,gx+4,gy+4,fill=ACCENT,outline="")
        c.create_text(gx+20,gy,text=f"MISSION TARGET ({x:.0f},{y:.0f},{z:.0f}m)",anchor="w",fill=ACCENT,font=("Segoe UI",8,"bold"))

    def draw_paths(self,c):
        if not self.show_paths: return
        for d in self.drones[:self.active_count]:
            if not d.launched or len(d.trail)<2: continue
            coords=[]
            for x,y,z in d.trail[::2]:
                sx,sy=self.project(x,y,z*.25); coords.extend([sx,sy])
            if len(coords)>=4: c.create_line(*coords,fill=DRONE_COLORS[(d.idx-1)%len(DRONE_COLORS)],width=2,dash=(3,7),smooth=True)
        leader=next((d for d in self.drones if d.idx==self.leader and d.launched),None)
        if leader:
            for d in self.drones[:self.active_count]:
                if not d.launched or d.fault or d.idx==leader.idx: continue
                a=self.project(d.x,d.y,d.z); b=self.project(leader.x,leader.y,leader.z); c.create_line(a[0],a[1],b[0],b[1],fill="#547082",width=1,dash=(2,6))

    def draw_drones(self,c):
        items=sorted([d for d in self.drones[:self.active_count] if d.launched],key=lambda q:q.x+q.y)
        for d in items:
            sx,sy=self.project(d.x,d.y,d.z)
            color=DRONE_COLORS[(d.idx-1)%len(DRONE_COLORS)]
            if d.fault: color=BAD
            if d.safe_shutdown: color="#6b7880"
            if d.idx==self.leader: c.create_oval(sx-16,sy-16,sx+16,sy+16,outline=HOME,width=3)
            if d.selected: c.create_oval(sx-13,sy-13,sx+13,sy+13,outline=TEXT,width=2)
            c.create_polygon(sx,sy-8,sx+11,sy+7,sx,sy+4,sx-11,sy+7,fill=color,outline=TEXT)
            c.create_text(sx+13,sy-12,text=d.name,fill=color,anchor="w",font=("Segoe UI",7,"bold"))
            if d.idx==self.leader:
                c.create_text(sx,sy-25,text="COORDINATOR",fill=HOME,font=("Segoe UI",7,"bold"))
            # altitude marker
            c.create_line(sx,sy+8,sx,sy+18,fill=color,width=1)

    def draw_hud(self,c):
        cw=max(1,c.winfo_width())
        # Left status bar
        c.create_rectangle(12,12,520,72,fill="#081522",outline="#29465a")
        leader_name=f"UAV-{self.leader}" if self.leader else "NONE"
        objtxt=self.object_var.get() if self.target_kind=="OBJECT" else f"Target ({self.mission_target[0]:.0f},{self.mission_target[1]:.0f},{self.mission_target[2]:.0f}m)"
        c.create_text(24,28,text=f"FLEET {self.active_count} • AIRBORNE {self.launched_count} • COORDINATOR {leader_name}",anchor="w",fill=TEXT,font=("Segoe UI",10,"bold"))
        c.create_text(24,48,text=f"{objtxt} • ZOOM {self.map_zoom:.2f}x • {self.alert_text}",anchor="w",fill=(BAD if self.alert_level=="BAD" else WARN if self.alert_level=="WARN" else MUTED),font=("Segoe UI",8))
        if self.handover_message:
            c.create_rectangle(cw/2-240,82,cw/2+240,120,fill="#1f2d22",outline=HOME,width=2)
            c.create_text(cw/2,101,text=self.handover_message,fill=HOME,font=("Segoe UI",10,"bold"))

    # ------------------------- UI update / sensor -------------------------
    def update_ui(self):
        if not hasattr(self,"fleet_tree"): return
        self._refresh_drone_dropdown()
        # Tree rows
        existing=self.fleet_tree.get_children()
        for iid in existing: self.fleet_tree.delete(iid)
        for d in self.drones[:self.active_count]:
            state=d.state
            if d.idx==self.leader and d.launched and not d.fault: state="COORDINATOR"
            tag="selected" if d.selected else ""
            self.fleet_tree.insert("","end",iid=str(d.idx),values=(d.name,state,d.role,f"{d.z:.0f}",f"{d.energy:.0f}%",f"{d.comm:.0f}%",f"{d.health:.0f}%",f"{d.risk:.0f}"),tags=(tag,))
        self.fleet_tree.tag_configure("selected",background="#204a66",foreground=TEXT)

        d=self.drones[self.selected]
        self.sensor_header.configure(text=f"{d.name}  •  {d.role}  •  {'COORDINATOR' if d.idx==self.leader and d.launched else 'MEMBER'}",fg=DRONE_COLORS[(d.idx-1)%len(DRONE_COLORS)])
        info=(f"STATE      : {d.state}\nMODE       : {d.mode}\nPOSITION   : X {d.x:7.1f}  Y {d.y:7.1f}  Z {d.z:5.1f} m\n"
              f"VELOCITY   : {math.hypot(d.vx,d.vy):5.1f} m/s\nBATTERY    : {d.energy:5.1f}%   HEALTH: {d.health:5.1f}%\n"
              f"SIGNAL     : {d.comm:5.1f}%   CONFIDENCE: {d.confidence:5.1f}%\nRISK       : {d.risk:5.1f}%   NOTE: {d.status_note}")
        self.sensor_info.configure(state="normal"); self.sensor_info.delete("1.0","end"); self.sensor_info.insert("1.0",info); self.sensor_info.configure(state="disabled")
        route_distance=dist(self.home[:2],self.mission_target[:2])
        eta=route_distance/max(LEADER_SPEED,1.0)
        self.distance_var.set(f"Route distance: {route_distance:.0f} sim m • ETA: {eta:.0f}s • Leader {LEADER_ALT:.0f}m / Members {CRUISE_ALT:.0f}m")

        detections=self.get_detections(d)
        self.detect_label.configure(text="Detections: "+" • ".join(f"{o.label} [{o.kind}] {int(score)}%" for o,score in detections[:8]) if detections else "Detections: none")
        self.draw_sensor_view(d,detections)
        self.draw_chart()
        if self.current_page == "results":
            self._render_results()
        self.alert_label.configure(text=(f"{self.alert_text}\n\nControls: Click a UAV to select. Click an object to follow it. Mouse wheel / MAP +/- zoom. W/S/A/D move selected UAV. Q/E altitude. H=return home, B=return all, F=signal loss, R=recover, SPACE=stop."),fg=(BAD if self.alert_level=="BAD" else WARN if self.alert_level=="WARN" else TEXT))
        self.top_status.configure(text=("CRITICAL EVENT" if self.alert_level=="BAD" else "CAUTION" if self.alert_level=="WARN" else "SYSTEM NORMAL"),fg=(BAD if self.alert_level=="BAD" else WARN if self.alert_level=="WARN" else GOOD))

    def get_detections(self,d):
        arr=[]
        for o in self.world_objects:
            dd=dist((d.x,d.y),(o.x,o.y))
            if dd<280:
                score=clamp(98-dd/4-random.uniform(0,6),55,99)
                arr.append((o,score))
        arr.sort(key=lambda x:-x[1])
        return arr

    def draw_sensor_view(self,d,detections):
        c=self.sensor_canvas; c.delete("all"); w=max(1,c.winfo_width()); h=250
        c.configure(height=h)
        c.create_rectangle(0,0,w,h,fill="#6e91a1",outline="")
        # Low-altitude forward camera: sky, distant buildings, road corridor.
        horizon=h*0.40
        c.create_rectangle(0,horizon,w,h,fill="#1c2a25",outline="")
        heading=math.atan2(d.vy,d.vx) if math.hypot(d.vx,d.vy)>0.5 else 0.0
        c.create_text(8,8,text=f"LIVE DRONE CAMERA • {d.name} • ALT {d.z:.1f}m • {d.state}",anchor="nw",fill=TEXT,font=("Consolas",8,"bold"))
        c.create_text(w-8,8,text=f"SPD {math.hypot(d.vx,d.vy):.1f} m/s  •  SENSOR {SENSOR_RANGE:.0f}m",anchor="ne",fill=CYAN,font=("Consolas",8,"bold"))
        # Building corridor walls projected from the local sensor model.
        for idx,(rx1,ry1,rx2,ry2) in enumerate(self.building_rects):
            dx=rx1-d.x; dy=ry1-d.y; forward=dx*math.cos(heading)+dy*math.sin(heading); lateral=-dx*math.sin(heading)+dy*math.cos(heading)
            if 0<forward<160 and abs(lateral)<100:
                px=w/2+(lateral/100)*(w*.42); depth=max(0.15,1-forward/170); bw=max(20,110*depth); bh=max(30,150*depth)
                top=horizon-bh*.65
                c.create_rectangle(px-bw/2,top,px+bw/2,h*.82,fill="#384038",outline="#aab6ad",width=1)
                for yy in range(int(top+15),int(h*.80),18): c.create_line(px-bw/2+4,yy,px+bw/2-4,yy,fill="#59635d")
        # Road vanishing corridor.
        c.create_polygon(w*.12,h,w*.40,horizon,w*.60,horizon,w*.88,h,fill="#30373b",outline="#6f7b80")
        for lane in (-0.22,0.22): c.create_line(w*.5+lane*w*.18,horizon,w*.5+lane*w*.45,h,fill="#d0d0b0",width=2)
        c.create_line(w/2-18,h/2,w/2+18,h/2,fill=TEXT); c.create_line(w/2,h/2-18,w/2,h/2+18,fill=TEXT)
        # Sensor detections / bounding boxes.
        for o,score in detections[:8]:
            dx=o.x-d.x; dy=o.y-d.y; forward=dx*math.cos(heading)+dy*math.sin(heading); lateral=-dx*math.sin(heading)+dy*math.cos(heading)
            if forward<0 or forward>SENSOR_RANGE: continue
            px=clamp(w/2+(lateral/SENSOR_RANGE)*w*.75,40,w-40); py=clamp(horizon+(1-forward/SENSOR_RANGE)*h*.28,70,h-45)
            bw=72 if o.kind=="vehicle" else 48; bh=42 if o.kind=="vehicle" else 34
            col=CYAN if self.follow_object_id==o.oid else ORANGE if o.kind=="vehicle" else GOOD if o.kind=="human" else PURPLE
            c.create_rectangle(px-bw/2,py-bh/2,px+bw/2,py+bh/2,outline=col,width=2)
            c.create_text(px-bw/2,py-bh/2-2,text=f"{o.label} {score:.0f}%",anchor="sw",fill=col,font=("Consolas",7,"bold"))
        if d.state=="OBSTACLE AVOID":
            c.create_text(w/2,h-16,text="⚠ SENSOR OBSTACLE DETECTED • AVOIDING",fill=WARN,font=("Consolas",8,"bold"))
        elif d.idx==self.leader:
            c.create_text(w/2,h-16,text="COORDINATOR NAVIGATION • SHARING ROUTE WITH SWARM",fill=HOME,font=("Consolas",8,"bold"))
        else:
            c.create_text(w/2,h-16,text=f"LINKED TO COORDINATOR UAV-{self.leader} • SHARED POSITION/HEADING",fill=CYAN,font=("Consolas",8,"bold"))

    def draw_chart(self):
        c=self.chart_canvas; c.delete("all"); w=max(1,c.winfo_width()); h=155
        n=max(1,self.active_count); margin=24; gap=2; bar_w=max(6,(w-2*margin-gap*(n-1))/n)
        c.create_text(6,6,text="FLEET ENERGY / HEALTH / SIGNAL (auto-sized to fleet)",anchor="nw",fill=MUTED,font=("Segoe UI",7,"bold"))
        base=h-24
        for i,d in enumerate(self.drones[:self.active_count]):
            x=margin+i*(bar_w+gap)
            bh=105*d.energy/100; c.create_rectangle(x,base-bh,x+bar_w/2,base,fill=GOOD if d.energy>25 else WARN if d.energy>10 else BAD,outline="")
            bh2=105*d.comm/100; c.create_rectangle(x+bar_w/2,base-bh2,x+bar_w,base,fill=CYAN if d.comm>45 else BAD,outline="")
            c.create_text(x+bar_w/2,base+5,text=str(d.idx),fill=TEXT,font=("Segoe UI",7))
        c.create_line(0,base,w,base,fill="#355063")

    # ------------------------- Camera -------------------------
    def open_camera(self):
        if self.camera_win is not None and self.camera_win.winfo_exists():
            self.camera_win.lift(); return
        self.camera_win=tk.Toplevel(self.root); self.camera_win.title("UAV Camera / Perception View"); self.camera_win.geometry("720x470"); self.camera_win.configure(bg="#08131d")
        self.camera_win.protocol("WM_DELETE_WINDOW",self.close_camera)
        head=tk.Frame(self.camera_win,bg="#0d1e2b"); head.pack(fill="x")
        tk.Label(head,text="LIVE UAV CAMERA • PERCEPTION MONITOR",bg="#0d1e2b",fg=TEXT,font=("Segoe UI",11,"bold")).pack(side="left",padx=10,pady=8)
        tk.Button(head,text="CLOSE",command=self.close_camera,bg="#243d4e",fg=TEXT,relief="flat").pack(side="right",padx=10)
        self.camera_canvas=tk.Canvas(self.camera_win,bg="#07131d",highlightthickness=0); self.camera_canvas.pack(fill="both",expand=True,padx=8,pady=8)
        bottom=tk.Frame(self.camera_win,bg="#0d1e2b"); bottom.pack(fill="x")
        tk.Label(bottom,text="Object-following target is highlighted in CYAN. The controller maintains a safety distance and avoids collision.",bg="#0d1e2b",fg=MUTED,font=("Segoe UI",8)).pack(anchor="w",padx=10,pady=7)
        self.update_camera()

    def update_camera(self):
        if self.camera_canvas is None: return
        d=self.drones[self.selected]; c=self.camera_canvas; w=max(1,c.winfo_width()); h=max(1,c.winfo_height()); c.delete("all")
        # Live low-altitude perception preview.
        c.create_rectangle(0,0,w,h*.55,fill="#9cc1d1",outline="")
        c.create_rectangle(0,h*.55,w,h,fill="#1e3624",outline="")
        # distant trees
        for i in range(13):
            x=(i+1)*w/14; y=h*.53; r=18+(i%3)*6; c.create_oval(x-r,y-r,x+r,y+r,fill="#2e6844",outline="")
        # ground roads
        c.create_polygon(w*.0,h,w*.2,h*.55,w*.46,h*.55,w*.7,h,fill="#3a4145",outline="")
        c.create_line(w*.1,h,w*.32,h*.55,fill="#717b7f",width=16); c.create_line(w*.1,h,w*.32,h*.55,fill="#32383c",width=12)
        c.create_text(12,12,text=f"{d.name} • ALT {d.z:.1f}m • BAT {d.energy:.1f}% • STATE {d.state}",anchor="nw",fill=TEXT,font=("Consolas",9,"bold"))
        detections=self.get_detections(d)
        for o,score in detections[:8]:
            px=clamp(w/2+(o.x-d.x)*0.7,60,w-60); py=clamp(h*.55+(o.y-d.y)*0.45,90,h-55); bw=72 if o.kind=="vehicle" else 54; bh=42 if o.kind=="vehicle" else 34
            col=CYAN if self.follow_object_id==o.oid else ORANGE if o.kind=="vehicle" else GOOD if o.kind=="human" else PURPLE
            c.create_rectangle(px-bw/2,py-bh/2,px+bw/2,py+bh/2,outline=col,width=3)
            c.create_text(px-bw/2,py-bh/2-3,text=f"{o.label} {score:.0f}%",anchor="sw",fill=col,font=("Consolas",8,"bold"))
        if self.follow_object_id:
            o=self.get_object(self.follow_object_id)
            if o: c.create_text(w-12,12,text=f"TRACKING {o.label}",anchor="ne",fill=CYAN,font=("Consolas",9,"bold"))

    def close_camera(self):
        if self.camera_win is not None:
            try: self.camera_win.destroy()
            except: pass
        self.camera_win=None; self.camera_canvas=None

    # ------------------------- Toggles / maps -------------------------
    def toggle_objects(self):
        self.show_objects=not self.show_objects; self.show_obj_btn.configure(text="OBJECTS ON" if self.show_objects else "OBJECTS OFF"); self.draw()
    def toggle_paths(self):
        self.show_paths=not self.show_paths; self.show_path_btn.configure(text="PATHS ON" if self.show_paths else "PATHS OFF"); self.draw()
    def toggle_lanes(self):
        self.show_lanes=not self.show_lanes; self.lane_btn.configure(text="LANES ON" if self.show_lanes else "LANES OFF"); self.draw()
    # ------------------------- Embedded Cesium -------------------------
    def open_cesium_map(self):
        """Launch Cesium and embed its native window inside self.map_frame."""
        base_dir = os.path.dirname(os.path.abspath(__file__))
        # Prefer the V11 map bridge bundled with the project; retain V9 as fallback.
        candidates = [
            os.path.join(base_dir, "cesium_map_embedded_v11.py"),
            os.path.join(base_dir, "cesium_map_embedded_v10.py"),
            os.path.join(base_dir, "cesium_map_embedded_v9.py"),
        ]
        map_script = next((p for p in candidates if os.path.exists(p)), None)

        if map_script is None:
            self.map_status_label.config(
                text="No compatible cesium_map_embedded_v11/v10/v9.py file found.",
                fg=BAD
            )
            return

        try:
            if self.cesium_process is not None and self.cesium_process.poll() is None:
                return

            try:
                os.remove(self.cesium_selection_file)
            except OSError:
                pass

            parent_hwnd = int(self.map_frame.winfo_id())

            self.cesium_process = subprocess.Popen(
                [
                    sys.executable,
                    map_script,
                    "--parent-hwnd",
                    str(parent_hwnd),
                    "--selection-file",
                    self.cesium_selection_file,
                    "--command-file",
                    self.cesium_command_file,
                ],
                cwd=os.path.dirname(map_script),
            )

            self.map_status_label.config(
                text="Cesium 3D map loading...",
                fg=GOOD
            )

            self.root.after(600, self.poll_cesium_selection)
            self.root.after(350, self.check_cesium_process)

        except Exception as exc:
            self.map_status_label.config(
                text=f"Map launch failed: {exc}",
                fg=BAD
            )
            messagebox.showerror(
                "Cesium 3D Map",
                f"Could not launch the embedded Cesium map:\n{exc}"
            )

    def _cesium_position(self, d):
        # Map the controller simulation coordinates into a small real-world
        # area around the Cesium home location. This keeps the existing swarm
        # simulation and the real 3D map visually synchronized.
        lat = CESIUM_HOME_LAT + (self.home[1] - d.y) * CESIUM_LAT_SCALE
        lon = CESIUM_HOME_LON + (d.x - self.home[0]) * CESIUM_LON_SCALE
        alt = max(5.0, float(d.z))
        return lat, lon, alt

    def write_cesium_command(self, command="UPDATE"):
        try:
            drones = []
            for d in self.drones[:self.active_count]:
                if not d.launched:
                    continue
                lat, lon, alt = self._cesium_position(d)
                drones.append({
                    "id": d.idx,
                    "name": d.name,
                    "latitude": lat,
                    "longitude": lon,
                    "altitude": alt,
                    "state": d.state,
                    "role": d.role,
                    "health": round(d.health, 1),
                    "energy": round(d.energy, 1),
                    "leader": d.idx == self.leader,
                    "heading": math.atan2(-(d.vy), d.vx),
                })

            payload = {
                "command": command,
                "timestamp": time.time(),
                "drones": drones,
                "camera_follow": bool(self.cesium_camera_follow),
                "selected_uav": self.drones[self.selected].idx if self.drones[self.selected].launched else None,
            }
            if self.drones[self.selected].launched:
                cd=self.drones[self.selected]
                clat,clon,calt=self._cesium_position(cd)
                payload["camera"]={"latitude":clat,"longitude":clon,"altitude":calt,"heading":math.atan2(cd.vy,cd.vx)}
            if hasattr(self, "cesium_selected_lat"):
                payload["target"] = {
                    "latitude": self.cesium_selected_lat,
                    "longitude": self.cesium_selected_lon,
                    "height": self.cesium_selected_height,
                }

            tmp = self.cesium_command_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, separators=(",", ":"))
            os.replace(tmp, self.cesium_command_file)
        except (OSError, TypeError, ValueError):
            pass

    def check_cesium_process(self):
        if not self.running:
            return
        if self.cesium_process is not None:
            if self.cesium_process.poll() is None:
                self.map_status_label.config(
                    text="Cesium 3D map active. Click the map to select a location or building.",
                    fg=GOOD
                )
                self.cesium_parent_ready = True
            else:
                self.cesium_parent_ready = False
                self.map_status_label.config(
                    text="Cesium map process stopped.",
                    fg=WARN
                )
                return
        self.root.after(1000, self.check_cesium_process)

    def on_cesium_host_resize(self, _event=None):
        # The embedded Cesium process monitors the host HWND itself and
        # resizes its child window automatically. This callback only keeps
        # the Tk host active.
        pass

    def poll_cesium_selection(self):
        """Read the latest map click/building selection from Cesium."""
        if not self.running:
            return

        try:
            if os.path.exists(self.cesium_selection_file):
                with open(
                    self.cesium_selection_file,
                    "r",
                    encoding="utf-8"
                ) as f:
                    data = json.load(f)

                selection_id = data.get("selection_id")
                if selection_id and selection_id != self.cesium_last_selection:
                    self.cesium_last_selection = selection_id
                    self.apply_cesium_selection(data)
        except (OSError, ValueError, json.JSONDecodeError):
            pass

        self.root.after(250, self.poll_cesium_selection)

    def apply_cesium_selection(self, data):
        kind = str(data.get("kind", "POINT")).upper()
        lat = data.get("latitude")
        lon = data.get("longitude")
        height = data.get("height", 0.0)

        try:
            lat = float(lat)
            lon = float(lon)
            height = float(height)
        except (TypeError, ValueError):
            return

        # The real map uses geographic coordinates. The existing simulation
        # model still expects local X/Y/Z, so we record the geographic target
        # in the UI and use it as the mission selection for the next bridge step.
        self.target_kind = "POINT"
        self.follow_object_id = None
        self.target_mode_var.set("POINT")

        self.cesium_selected_lat = lat
        self.cesium_selected_lon = lon
        self.cesium_selected_height = height

        # Convert the real Cesium target into the controller's local
        # simulation coordinates. Previously the geographic target was only
        # displayed, while the UAV controller kept flying toward its old
        # local target (1240, 650).
        tx = self.home[0] + (lon - CESIUM_HOME_LON) / CESIUM_LON_SCALE
        ty = self.home[1] - (lat - CESIUM_HOME_LAT) / CESIUM_LAT_SCALE
        tz = clamp(max(MIN_ALT, height), MIN_ALT, SIM_MAX_ALT)
        self.mission_target = (
            clamp(tx, 40, WORLD_W - 40),
            clamp(ty, 40, WORLD_H - 40),
            tz,
        )
        self.tx_var.set(f"{self.mission_target[0]:.0f}")
        self.ty_var.set(f"{self.mission_target[1]:.0f}")
        self.tz_var.set(f"{self.mission_target[2]:.0f}")

        self.object_var.set(
            f"Cesium {kind}: {lat:.6f}, {lon:.6f}"
        )

        self.alert_text = (
            f"REAL MAP TARGET SELECTED: {kind} at "
            f"{lat:.6f}, {lon:.6f}"
        )
        self.alert_level = "GOOD"
        self.map_status_label.config(
            text=f"Selected {kind} • {lat:.6f}, {lon:.6f}",
            fg=CYAN
        )
        self.update_ui()

    def start_operation(self):
        """
        Start the swarm operation using the latest Cesium map selection.
        The actual geographic UAV-to-Cesium bridge will be added next.
        """
        if not hasattr(self, "cesium_selected_lat"):
            self.alert_text = (
                "Select a location or 3D building on the Cesium map first."
            )
            self.alert_level = "WARN"
            self.map_status_label.config(
                text="Select a real map location/building first.",
                fg=WARN
            )
            self.update_ui()
            return

        self.launch_fleet()
        self.alert_text = (
            "OPERATION STARTED: swarm launched toward the selected "
            f"Cesium target ({self.cesium_selected_lat:.6f}, "
            f"{self.cesium_selected_lon:.6f})."
        )
        self.alert_level = "GOOD"
        self.write_cesium_command("START_OPERATION")
        self.update_ui()

    def close_cesium_map(self):
        try:
            if self.cesium_process is not None and self.cesium_process.poll() is None:
                self.cesium_process.terminate()
                try:
                    self.cesium_process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.cesium_process.kill()
        except Exception:
            pass
        self.cesium_process = None

    def on_close(self):
        self.running = False
        self.close_cesium_map()
        self.root.destroy()

    # ------------------------- Loop -------------------------
    def tick(self):
        if not self.running: return
        now=time.perf_counter(); dt=clamp(now-self.last_tick,0.01,0.08); self.last_tick=now
        self.update(dt); self.root.after(45,self.tick)


if __name__ == "__main__":
    # Build/load Task 1 knowledge before opening the controller GUI.
    # The simulation remains usable if KG files or rdflib are unavailable.
    initialise_knowledge_graph()
    root=tk.Tk()
    style=ttk.Style()
    try: style.theme_use("clam")
    except: pass
    app=SwarmController(root)
    root.mainloop()
