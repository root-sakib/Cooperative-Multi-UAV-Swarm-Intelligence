from __future__ import annotations
import argparse, csv, json, re, hashlib
from pathlib import Path
from datetime import datetime, timezone
from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, RDFS, XSD

BASE = Namespace("https://example.org/uavkg/")
SCHEMA = Namespace("https://example.org/uavkg/schema/")
EUROC_SOURCE = "SRC-EUROC-MAV-DATASET"

def safe_id(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value).strip())
    return value.strip("-") or "unknown"

def uri(kind: str, ident: str) -> URIRef:
    return BASE[kind + "/" + safe_id(ident)]

def read_csv(path: Path):
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def add(g, subject, predicate, value, datatype=None):
    if value is None or str(value).strip() == "":
        return
    lit = Literal(value, datatype=datatype) if datatype else Literal(value)
    g.add((subject, predicate, lit))

def add_source(g, source_id, title, url_value, source_type="Dataset/source documentation", accessed_date=""):
    s = uri("source", source_id)
    g.add((s, RDF.type, SCHEMA.Source))
    add(g, s, SCHEMA.sourceId, source_id)
    add(g, s, RDFS.label, title)
    add(g, s, SCHEMA.url, url_value)
    add(g, s, SCHEMA.sourceType, source_type)
    add(g, s, SCHEMA.accessedDate, accessed_date)
    return s

def source_registry(g, source_dir: Path):
    registry = {}
    p = source_dir / "holybro_px4_sources.csv"
    if p.exists():
        for row in read_csv(p):
            sid = row.get("source_id", "").strip()
            if not sid:
                continue
            registry[sid] = add_source(g, sid, row.get("title",""), row.get("url",""),
                                       row.get("source_type",""), row.get("accessed_date",""))
    euroc_url = "https://doi.org/10.3929/ethz-b-000690084"
    registry[EUROC_SOURCE] = add_source(
        g, EUROC_SOURCE, "The EuRoC micro aerial vehicle datasets", euroc_url,
        "Research dataset", "2026-12-01")
    return registry

def import_holybro(g, data_dir: Path, sources):
    count = {"platforms":0, "components":0}
    hp = data_dir / "holybro" / "holybro_x500v2_platform.csv"
    if hp.exists():
        for row in read_csv(hp):
            pid = row.get("platform_id","").strip()
            if not pid: continue
            p = uri("platform", pid)
            g.add((p, RDF.type, SCHEMA.Platform))
            add(g,p,SCHEMA.platformId,pid); add(g,p,RDFS.label,row.get("model"))
            for key in ("manufacturer","model","wheelbase_mm","frame_weight_g",
                        "hover_time_minutes_approx","hover_time_condition","payload_g",
                        "payload_condition","battery_recommendation"):
                add(g,p,SCHEMA[key],row.get(key))
            sid=row.get("source_id","")
            if sid in sources: g.add((p,SCHEMA.supportedBySource,sources[sid]))
            count["platforms"] += 1
    cp = data_dir / "holybro" / "holybro_x500v2_components.csv"
    if cp.exists():
        for row in read_csv(cp):
            cid=row.get("component_id","").strip()
            if not cid: continue
            c=uri("component",cid); platform=uri("platform",row.get("platform_id",""))
            g.add((c,RDF.type,SCHEMA.Component))
            add(g,c,SCHEMA.componentId,cid); add(g,c,RDFS.label,row.get("component"))
            for key in ("component","category","status_on_PX4_Development_Kit","notes"):
                add(g,c,SCHEMA[key],row.get(key))
            g.add((platform,SCHEMA.hasComponent,c))
            sid=row.get("source_id","")
            if sid in sources: g.add((c,SCHEMA.supportedBySource,sources[sid]))
            count["components"] += 1
    return count

def import_px4(g, data_dir: Path, sources):
    count={"technical_facts":0,"radio_options":0}
    p=data_dir/"px4"/"px4_data_link_facts.csv"
    if p.exists():
        for row in read_csv(p):
            fid=row.get("fact_id","").strip()
            if not fid: continue
            f=uri("technical-fact",fid); g.add((f,RDF.type,SCHEMA.TechnicalFact))
            add(g,f,SCHEMA.factId,fid); add(g,f,RDFS.label,row.get("topic"))
            for key in ("topic","fact","data_examples","protocol","physical_medium","evidence_type","not_a_measurement"):
                add(g,f,SCHEMA[key],row.get(key))
            sid=row.get("source_id","")
            if sid in sources: g.add((f,SCHEMA.supportedBySource,sources[sid]))
            count["technical_facts"]+=1
    p=data_dir/"px4"/"px4_telemetry_radio_options.csv"
    if p.exists():
        for row in read_csv(p):
            rid=safe_id(row.get("radio_type",""))
            if not rid: continue
            r=uri("radio-option",rid); g.add((r,RDF.type,SCHEMA.RadioOption))
            add(g,r,RDFS.label,row.get("radio_type"))
            for key in ("radio_type","examples","connection_context","notes"):
                add(g,r,SCHEMA[key],row.get(key))
            sid=row.get("source_id","")
            if sid in sources: g.add((r,SCHEMA.supportedBySource,sources[sid]))
            count["radio_options"]+=1
    return count

def locate_euroc_root(project_root: Path, explicit: str|None):
    if explicit:
        p=Path(explicit)
        return p if p.is_absolute() else (project_root/p).resolve()
    candidates=[
        project_root/"knowledge_graph"/"raw"/"euroc",
        project_root/"knowledge_graph"/"data"/"raw"/"euroc",
        project_root/"raw"/"euroc",
        project_root/"data"/"raw"/"euroc",
    ]
    for p in candidates:
        if p.exists(): return p
    return candidates[0]

def find_sequences(root: Path):
    if not root.exists(): return []
    found=[]
    for imu in root.rglob("imu0/data.csv"):
        mav0=imu.parent.parent
        seq_dir=mav0.parent
        # Handle archive extraction with repeated V1_01_easy/V1_01_easy nesting.
        seq_name=seq_dir.name
        while seq_name.lower()=="mav0":
            seq_dir=seq_dir.parent
            seq_name=seq_dir.name
        found.append((seq_name,mav0,imu))
    # Unique path list
    seen=set(); out=[]
    for item in found:
        if str(item[2]) not in seen:
            seen.add(str(item[2])); out.append(item)
    return out

def import_euroc(g, euroc_root: Path, max_rows: int):
    report={"sequences_found":0,"sensors_registered":0,"imu_measurements_imported":0,"sequence_details":[]}
    for seq_name,mav0,imu_csv in find_sequences(euroc_root):
        seq_id=f"EUROC-{safe_id(seq_name)}"
        ds=uri("dataset","EUROC-MAV")
        seq=uri("sequence",seq_id)
        g.add((ds,RDF.type,SCHEMA.Dataset)); add(g,ds,RDFS.label,"EuRoC MAV Dataset")
        add(g,ds,SCHEMA.datasetId,"EUROC-MAV")
        g.add((seq,RDF.type,SCHEMA.Sequence)); add(g,seq,RDFS.label,seq_name)
        add(g,seq,SCHEMA.sequenceId,seq_id); g.add((ds,SCHEMA.hasSequence,seq))
        src=uri("source",EUROC_SOURCE); g.add((seq,SCHEMA.supportedBySource,src))
        sensors=[]
        for sensor_name in ("imu0","cam0","cam1","vicon0","state_groundtruth_estimate0","pointcloud0"):
            folder=mav0/sensor_name
            if folder.exists():
                sensor=uri("sensor",seq_id+"-"+sensor_name)
                g.add((sensor,RDF.type,SCHEMA.Sensor))
                add(g,sensor,RDFS.label,sensor_name)
                add(g,sensor,SCHEMA.sensorType,sensor_name)
                add(g,sensor,SCHEMA.dataPath,str(folder))
                g.add((seq,SCHEMA.hasSensor,sensor)); g.add((sensor,SCHEMA.supportedBySource,src))
                sensors.append(sensor_name); report["sensors_registered"]+=1
        imu_sensor=uri("sensor",seq_id+"-imu0")
        imported=0; malformed=0
        with imu_csv.open("r",encoding="utf-8-sig",newline="") as f:
            reader=csv.DictReader(f)
            # EuRoC headers include units, e.g. "w_RS_S_x [rad s^-1]".
            # Normalize the header names by removing the trailing unit text,
            # while preserving the original CSV and accepting timestamp variants.
            raw_fields = reader.fieldnames or []
            normalized = {}
            for field in raw_fields:
                key = re.sub(r"\s*\[[^]]*\]\s*$", "", (field or "")).strip()
                normalized[key] = field
            timestamp_key = next((normalized[k] for k in ("#timestamp", "timestamp", "#timestamp [ns]") if k in normalized), None)
            value_keys = ("w_RS_S_x", "w_RS_S_y", "w_RS_S_z", "a_RS_S_x", "a_RS_S_y", "a_RS_S_z")
            missing_columns = [k for k in value_keys if k not in normalized]
            if timestamp_key is None or missing_columns:
                raise ValueError(f"Unexpected EuRoC IMU CSV header in {imu_csv}. Fields: {raw_fields}")
            for idx,row in enumerate(reader):
                if max_rows and idx>=max_rows: break
                try:
                    ts=int(row[timestamp_key])
                    vals={k:float(row[normalized[k]]) for k in value_keys}
                except (KeyError,ValueError,TypeError):
                    malformed+=1; continue
                mid=f"{seq_id}-imu0-{idx}-{ts}"
                m=uri("measurement",mid)
                g.add((m,RDF.type,SCHEMA.Measurement))
                g.add((m,SCHEMA.fromSensor,imu_sensor)); g.add((m,SCHEMA.inSequence,seq))
                add(g,m,SCHEMA.timestampNs,ts,XSD.integer); add(g,m,SCHEMA.rowIndex,idx,XSD.integer)
                for key,val in vals.items(): add(g,m,SCHEMA[key],val,XSD.double)
                g.add((m,SCHEMA.supportedBySource,src))
                imported+=1
        report["sequences_found"]+=1
        report["imu_measurements_imported"]+=imported
        report["sequence_details"].append({"sequence":seq_name,"mav0_path":str(mav0),"imu_csv":str(imu_csv),
                                           "sensors_found":sensors,"imu_rows_imported":imported,"malformed_rows_skipped":malformed})
    return report

def validate(g):
    issues=[]
    # Check every measurement has source, sensor, sequence and timestamp.
    for m in g.subjects(RDF.type,SCHEMA.Measurement):
        for pred,label in ((SCHEMA.supportedBySource,"source"),(SCHEMA.fromSensor,"sensor"),(SCHEMA.inSequence,"sequence"),(SCHEMA.timestampNs,"timestamp")):
            if (m,pred,None) not in g: issues.append(f"Measurement {m} missing {label}")
    # Check object relationships point to existing typed nodes.
    type_map={s:set(g.objects(s,RDF.type)) for s in set(g.subjects())}
    for s,p,o in g:
        if p in (SCHEMA.hasSequence,SCHEMA.hasSensor,SCHEMA.hasComponent,SCHEMA.fromSensor,SCHEMA.inSequence,SCHEMA.supportedBySource):
            if isinstance(o,URIRef) and o not in type_map:
                issues.append(f"Relationship target has no typed node: {s} -> {p} -> {o}")
    return issues

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--project-root",default=".",help="Main project directory")
    ap.add_argument("--euroc-root",default=None,help="Optional EuRoC root directory")
    ap.add_argument("--max-imu-rows",type=int,default=30000,help="0 imports all IMU rows per sequence")
    args=ap.parse_args()
    project=Path(args.project_root).resolve()
    kg=project/"knowledge_graph"
    data=kg/"data"/"source_datasets"
    (kg/"results").mkdir(parents=True,exist_ok=True); (kg/"reports").mkdir(parents=True,exist_ok=True)
    g=Graph(); g.bind("uav",BASE); g.bind("kg",SCHEMA); g.bind("rdf",RDF); g.bind("rdfs",RDFS)
    sources=source_registry(g,data/"sources")
    counts={}
    counts.update(import_holybro(g,data,sources))
    counts.update(import_px4(g,data,sources))
    euroc_root=locate_euroc_root(project,args.euroc_root)
    euroc=import_euroc(g,euroc_root,args.max_imu_rows)
    issues=validate(g)
    ttl=kg/"results"/"uav_knowledge_graph.ttl"
    g.serialize(destination=str(ttl),format="turtle")
    stats={"created_utc":datetime.now(timezone.utc).isoformat(),"triples":len(g),"typed_nodes":len(set(g.subjects(RDF.type,None))),
           "sources":len(set(g.subjects(RDF.type,SCHEMA.Source))),"counts":counts,"euroc":euroc}
    (kg/"results"/"graph_statistics.json").write_text(json.dumps(stats,indent=2),encoding="utf-8")
    report={"validation_status":"PASS" if not issues else "FAIL","issue_count":len(issues),"issues":issues[:500],
            "input_euroc_root":str(euroc_root),"max_imu_rows_per_sequence":args.max_imu_rows}
    (kg/"reports"/"validation_report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    (kg/"reports"/"validation_report.txt").write_text(
        f"Validation status: {report['validation_status']}\nIssues: {len(issues)}\n"
        f"Triples: {len(g)}\nEuRoC sequences: {euroc['sequences_found']}\n"
        f"IMU measurements imported: {euroc['imu_measurements_imported']}\n",encoding="utf-8")
    (kg/"results"/"import_report.json").write_text(json.dumps({"counts":counts,"euroc":euroc},indent=2),encoding="utf-8")
    print(json.dumps({"triples":len(g),"counts":counts,"euroc":euroc,"validation_issues":len(issues),"ttl":str(ttl)},indent=2))

if __name__=="__main__": main()
