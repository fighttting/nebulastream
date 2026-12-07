import json
from pathlib import Path

# Load and parse dataset rows
dataset_dir = Path("TestDatasets-BerlinMobility/S")
file_path = dataset_dir / "vbb_updates.jsonl"

lines = [line.strip() for line in file_path.read_text().splitlines() if line.strip()]
rows = [json.loads(line) for line in lines]

# Verify total rows and inspect the first record
print(f"Successfully parsed {len(rows)} vehicle updates!")
print(f"First row vehicle ID: {rows[0]['ID']}")
print(f"First row coordinates: LON={rows[0].get('LON')}, LAT={rows[0].get('LAT')}")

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

# Write output to positions.geojson
output_file = Path("positions.geojson")
output_file.write_text(json.dumps(geojson_data))

print(f"Successfully created {output_file.name} with {len(features)} GeoJSON features!")




