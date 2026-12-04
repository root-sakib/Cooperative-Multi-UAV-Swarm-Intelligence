#!/usr/bin/env python3
"""
Build the expanded, readable UAV master dataset used for Task 1.

Run from the main project folder:
  .\.venv\Scripts\python.exe .\build_master_uav_dataset.py

If your EuRoC IMU CSV is elsewhere:
  .\.venv\Scripts\python.exe .\build_master_uav_dataset.py --imu "FULL_PATH_TO_data.csv"

Default inputs:
  knowledge_graph\\raw\\euroc\\vicon_room1\\V1_01_easy\\V1_01_easy\\mav0\\imu0\\data.csv
  Multi_UAV_Task1_Proposal_Aligned_Dataset\\data\\task1_structured_dataset.csv
  Multi_UAV_Task1_Proposal_Aligned_Dataset\\data\\sources.csv

Default output:
  knowledge_graph\\data\\data.csv
"""
import argparse
import csv
from pathlib import Path
import pandas as pd

def category_for(predicate, subject_type, object_type):
    p = str(predicate).lower()
    st, ot = str(subject_type), str(object_type)
    if "sensor" in p or st == "Sensor" or ot == "Sensor":
        return "Sensors"
    if any(x in p for x in ("measurement", "samplerate", "imageformat", "framerate", "unit")):
        return "Sensor measurements"
    if any(x in p for x in ("communication", "protocol", "endpoint", "transport", "microservice")):
        return "Communication protocols"
    if "battery" in p or "failsafe" in p or "threshold" in p:
        return "Battery and failsafe"
    if "capability" in p or "groundtruth" in p or "missionbehavior" in p:
        return "Capabilities"
    if "mission" in p or "role" in p:
        return "Mission roles"
    if any(x in p for x in ("component", "wheelbase", "frame", "payload", "hover", "manufacturer")):
        return "UAV model and hardware"
    if "dataset" in p or "measurementfile" in p or "airframe" in p:
        return "Dataset and platform information"
    return "Other technical information"

def display_item(predicate):
    names = {
        "hassensor": "Sensor installed / identified for platform",
        "usescommunicationprotocol": "Communication protocol",
        "batteryrecommendation": "Battery recommendation",
        "requirescapability": "Required capability",
        "usesmissionmode": "Mission mode",
        "rolepolicy": "Proposed mission role policy",
        "measurement": "Measured quantity",
        "samplerate": "Sensor sample rate",
        "framerate": "Camera frame rate",
        "imageformat": "Camera image format",
        "hascomponent": "Hardware component",
        "communicationprotocol": "Communication protocol",
    }
    return names.get(str(predicate).lower(), str(predicate))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--imu", default=r"knowledge_graph\raw\euroc\vicon_room1\V1_01_easy\V1_01_easy\mav0\imu0\data.csv")
    ap.add_argument("--facts", default=r"Multi_UAV_Task1_Proposal_Aligned_Dataset\data\task1_structured_dataset.csv")
    ap.add_argument("--sources", default=r"Multi_UAV_Task1_Proposal_Aligned_Dataset\data\sources.csv")
    ap.add_argument("--out", default=r"knowledge_graph\data\data.csv")
    args = ap.parse_args()

    for name in ("imu", "facts", "sources"):
        if not Path(getattr(args, name)).is_file():
            raise FileNotFoundError(
                f"Cannot find {name} input: {getattr(args, name)}\n"
                "Check the path or pass the correct path using the corresponding -- argument."
            )

    imu = pd.read_csv(args.imu)
    required = [
        "#timestamp [ns]", "w_RS_S_x [rad s^-1]", "w_RS_S_y [rad s^-1]",
        "w_RS_S_z [rad s^-1]", "a_RS_S_x [m s^-2]",
        "a_RS_S_y [m s^-2]", "a_RS_S_z [m s^-2]"
    ]
    missing = [c for c in required if c not in imu.columns]
    if missing:
        raise ValueError("This is not the expected EuRoC IMU CSV. Missing columns: " + ", ".join(missing))

    facts = pd.read_csv(args.facts, keep_default_na=False)
    sources = pd.read_csv(args.sources, keep_default_na=False)

    columns = [
        "record_type","record_id","data_category","uav_id","uav_model",
        "sensor_id","sensor_type","data_item","data_value","unit",
        "timestamp_ns","gyro_x_rad_s","gyro_y_rad_s","gyro_z_rad_s",
        "accel_x_m_s2","accel_y_m_s2","accel_z_m_s2",
        "predicate","object_type","object_id","object_name",
        "source_id","source_title","source_url","source_location",
        "evidence_status","notes"
    ]

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with out_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()

        for _, s in sources.iterrows():
            writer.writerow({
                "record_type": "SOURCE_REFERENCE",
                "record_id": s["source_id"],
                "data_category": "Source references",
                "data_item": s["source_title"],
                "source_id": s["source_id"],
                "source_title": s["source_title"],
                "source_url": s["source_url"],
                "source_location": s["source_location"],
                "evidence_status": "source_registry",
                "notes": s["source_scope_note"],
            })

        for _, r in facts.iterrows():
            category = category_for(r["predicate"], r["subject_type"], r["object_type"])
            value = r["literal_value"] if str(r["literal_value"]).strip() else r["object_name"]
            if not str(value).strip() and str(r["object_id"]).strip():
                value = r["object_id"]
            writer.writerow({
                "record_type": "STRUCTURED_FACT",
                "record_id": r["fact_id"],
                "data_category": category,
                "uav_id": r["subject_id"] if r["subject_type"] == "UAV" else "",
                "uav_model": r["subject_name"] if r["subject_type"] == "UAV" else "",
                "sensor_id": r["subject_id"] if r["subject_type"] == "Sensor" else (
                    r["object_id"] if r["object_type"] == "Sensor" else ""),
                "sensor_type": r["subject_name"] if r["subject_type"] == "Sensor" else (
                    r["object_name"] if r["object_type"] == "Sensor" else ""),
                "data_item": display_item(r["predicate"]),
                "data_value": value,
                "unit": r["unit"],
                "predicate": r["predicate"],
                "object_type": r["object_type"],
                "object_id": r["object_id"],
                "object_name": r["object_name"],
                "source_id": r["source_id"],
                "source_location": r["source_location"],
                "evidence_status": r["evidence_status"],
                "notes": r["notes"],
            })

        for i, r in imu.iterrows():
            writer.writerow({
                "record_type": "RAW_SENSOR_MEASUREMENT",
                "record_id": f"EUROC-IMU-{i+1:06d}",
                "data_category": "Sensor measurements",
                "uav_id": "UAV-EUROC-MAV-DATASET",
                "uav_model": "EuRoC MAV dataset platform (specific airframe model not reported in cited dataset record)",
                "sensor_id": "SENSOR-EUROC-IMU",
                "sensor_type": "MEMS IMU (ADIS16448)",
                "data_item": "IMU sample: angular rate and acceleration",
                "timestamp_ns": int(r["#timestamp [ns]"]),
                "gyro_x_rad_s": repr(float(r["w_RS_S_x [rad s^-1]"])),
                "gyro_y_rad_s": repr(float(r["w_RS_S_y [rad s^-1]"])),
                "gyro_z_rad_s": repr(float(r["w_RS_S_z [rad s^-1]"])),
                "accel_x_m_s2": repr(float(r["a_RS_S_x [m s^-2]"])),
                "accel_y_m_s2": repr(float(r["a_RS_S_y [m s^-2]"])),
                "accel_z_m_s2": repr(float(r["a_RS_S_z [m s^-2]"])),
                "source_id": "SRC-EUROC-ASL",
                "source_title": "EuRoC MAV Dataset - ETHZ ASL",
                "source_url": "https://projects.asl.ethz.ch/datasets/euroc-mav/",
                "source_location": f"{Path(args.imu).name}; original row {i+1}",
                "evidence_status": "raw_uploaded_measurement",
                "notes": "Original measurement row copied without resampling or changing values.",
            })

    print(f"Created: {out_path.resolve()}")
    print(f"IMU samples: {len(imu)}")
    print(f"Structured facts: {len(facts)}")
    print(f"Source records: {len(sources)}")
    print(f"Total data rows: {len(imu) + len(facts) + len(sources)}")

if __name__ == "__main__":
    main()
