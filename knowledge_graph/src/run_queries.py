from pathlib import Path
import argparse, csv
from rdflib import Graph, Namespace

SCHEMA=Namespace("https://example.org/uavkg/schema/")
PREFIXES="""
PREFIX kg: <https://example.org/uavkg/schema/>
PREFIX uav: <https://example.org/uavkg/>
"""

QUERIES={
"query_1_platform_components": PREFIXES+"""
SELECT ?platform ?component ?category WHERE {
  ?platform a kg:Platform ; kg:hasComponent ?component .
  ?component kg:category ?category .
}
ORDER BY ?platform ?component
""",
"query_2_sequence_sensor_measurements": PREFIXES+"""
SELECT ?sequence ?sensorName (COUNT(?measurement) AS ?measurementCount) WHERE {
  ?sequence a kg:Sequence ; kg:hasSensor ?sensor .
  ?sensor <http://www.w3.org/2000/01/rdf-schema#label> ?sensorName .
  OPTIONAL { ?measurement a kg:Measurement ; kg:inSequence ?sequence ; kg:fromSensor ?sensor . }
}
GROUP BY ?sequence ?sensorName
ORDER BY ?sequence ?sensorName
""",
"query_3_measurement_to_source_path": PREFIXES+"""
SELECT ?measurement ?sequence ?timestamp ?source WHERE {
  ?measurement a kg:Measurement ;
      kg:inSequence ?sequence ;
      kg:timestampNs ?timestamp ;
      kg:supportedBySource ?source .
  ?sequence kg:supportedBySource ?source .
}
ORDER BY ?sequence ?timestamp
LIMIT 100
""",
"query_4_px4_communication_facts": PREFIXES+"""
SELECT ?factId ?topic ?protocol ?medium ?source WHERE {
  ?fact a kg:TechnicalFact ;
        kg:factId ?factId ;
        kg:topic ?topic ;
        kg:supportedBySource ?source .
  OPTIONAL { ?fact kg:protocol ?protocol . }
  OPTIONAL { ?fact kg:physical_medium ?medium . }
}
ORDER BY ?factId
"""
}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--project-root",default=".")
    args=ap.parse_args()
    kg=Path(args.project_root).resolve()/"knowledge_graph"
    graph_path=kg/"results"/"uav_knowledge_graph.ttl"
    if not graph_path.exists():
        raise SystemExit(f"Graph not found: {graph_path}. Run build_graph.py first.")
    g=Graph(); g.parse(str(graph_path),format="turtle")
    out=kg/"results"; out.mkdir(exist_ok=True)
    for name,query in QUERIES.items():
        rows=g.query(query)
        path=out/f"{name}.csv"
        with path.open("w",newline="",encoding="utf-8-sig") as f:
            writer=csv.writer(f); writer.writerow([str(v) for v in rows.vars])
            for row in rows: writer.writerow(["" if v is None else str(v) for v in row])
        print(f"{name}: saved {path}")
if __name__=="__main__": main()
