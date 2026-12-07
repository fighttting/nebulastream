import json
from pathlib import Path

# Locate the update file
dataset_dir = Path("TestDatasets-BerlinMobility/S")
file_path = dataset_dir / "vbb_updates.jsonl"

# Read all lines and convert each JSON string into a Python dictionary
lines = [line.strip() for line in file_path.read_text().splitlines() if line.strip()]
rows = [json.loads(line) for line in lines]

# Verify total rows and inspect the first record
print(f"Successfully parsed {len(rows)} vehicle updates!")
print(f"First row vehicle ID: {rows[0]['ID']}")
print(f"First row coordinates: LON={rows[0].get('LON')}, LAT={rows[0].get('LAT')}")