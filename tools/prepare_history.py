"""Normalize a private, already filtered local Recorder export for offline replay."""
import gzip
import json
import sys

with gzip.open(sys.argv[1]) as stream:
    source = json.load(stream)
keys = {"soc": "battery", "dc": "battery_power", "ac": "power", "grid": "grid_power",
        "charged": "total_battery_charge", "discharged": "total_battery_discharge"}
columns = {"buy": "mIn", "sell": "mUit", "import": "imp", "export": "exp",
           "charged": "laden", "discharged": "ontladen"}
print(json.dumps({
    "series": {k: source[v] for k,v in keys.items()},
    "public": {str(int(k)//1000): v for k,v in source["public"].items()},
    "days": {label: {str(int(k)//1000): {a: row[b] for a,b in columns.items()}
                     for k,row in rows.items()} for label, rows in source["days"].items()},
    "fee": float(sys.argv[2]), "multiplier": float(sys.argv[3]),
    "valid_from": sys.argv[4], "valid_until": sys.argv[5]}))
