import csv
import json
import os

def merge_cars_csv():
    csv_path = os.path.join(os.path.dirname(__file__), '..', 'temp_repo6', 'vehicles.csv')
    out_path = os.path.join(os.path.dirname(__file__), '..', 'src', 'telemetry', 'cars.json')
    
    # Load existing cars
    existing = {}
    if os.path.exists(out_path):
        with open(out_path, 'r', encoding='utf-8') as f:
            existing = json.load(f)
            
    added = 0
    with open(csv_path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            # Columns: ignore,name,id,manufacturer,type
            ordinal = str(row.get('id', '')).strip()
            if not ordinal:
                continue
                
            name = row.get('name', '').strip()
            manufacturer = row.get('manufacturer', '').strip()
            
            # Construct a full name if it's not already in the name
            full_name = name
            if manufacturer and not name.startswith(manufacturer):
                full_name = f"{manufacturer} {name}"
                
            # If not in existing, add it
            if ordinal not in existing:
                existing[ordinal] = full_name
                added += 1

    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)
        
    print(f"Merged {added} cars from FH4 CSV. Total cars now: {len(existing)}")

if __name__ == "__main__":
    merge_cars_csv()
