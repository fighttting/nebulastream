import argparse
import json
import tempfile
import time
from pathlib import Path

from serve import ROOT, run_queries, worker

def replay_dataset(dataset_dir: Path):
    # Ensure output directory exists inside repository root
    output_dir = ROOT / "Output"
    output_dir.mkdir(parents=True, exist_ok=True)

    # Load and parse dataset rows
    file_path = dataset_dir / "vbb_updates.jsonl"
    lines = [line.strip() for line in file_path.read_text().splitlines() if line.strip()]
    rows = [json.loads(line) for line in lines]

    print(f"Successfully parsed {len(rows)} vehicle updates!")

    # Convert rows into GeoJSON features
    features = [
        {
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [r.get("LON") or 0.0, r.get("LAT") or 0.0]
            },
            "properties": {
                "id": r.get("ID") or 0,
                "delay_s": r.get("DELAY_S") or 0
            }
        }
        for r in rows
    ]

    geojson_data = {
        "type": "FeatureCollection",
        "metadata": {"feed_timestamp": rows[0]["TS"] if rows and "TS" in rows[0] else 0},
        "features": features
    }

    # Stage files in a temporary directory and execute NebulaStream queries
    with tempfile.TemporaryDirectory(dir=output_dir) as tmp_dir:
        stage = Path(tmp_dir)
        # Write positions.geojson and positions.jsonl to stage
        (stage / "positions.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
        (stage / "positions.geojson").write_text(json.dumps(geojson_data))

        print("\nDispatching baseline queries (Q1, Q2, Q3) to NebulaStream...")
        start_time = time.monotonic()

        with worker() as container:
            run_queries(stage, container)

        elapsed_ms = round((time.monotonic() - start_time) * 1000, 2)

        result_geojson = json.loads((stage / "positions.geojson").read_text())
        counts = result_geojson.get("metadata", {}).get("query_result_counts", {})

        print(f"Replay complete in {elapsed_ms} ms!")
        print(f"Total Input Rows: {len(rows)}")
        print(f"Match Counts (Q1-Q3): {counts}")



if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path, help="Path to dataset folder")
    args = parser.parse_args()

    replay_dataset(args.dataset)




