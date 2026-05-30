import urllib.request
import csv
import json
import os

URL = 'https://raw.githubusercontent.com/addidotlol/FH4-Car-ID-List/master/vehicles.csv'
TARGET_JSON = os.path.join(os.path.dirname(__file__), '..', 'src', 'telemetry', 'cars.json')

def main():
    print(f"Downloading car database from {URL} ...")
    req = urllib.request.Request(URL, headers={'User-Agent': 'Mozilla/5.0'})
    
    db = {}
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            lines = [line.decode('utf-8-sig') for line in response.readlines()]
            reader = csv.DictReader(lines)
            
            for row in reader:
                try:
                    car_id = int(row['id'])
                    # manufacturer is sometimes combined with name, let's keep it clean
                    name = row['name'].strip()
                    manufacturer = row['manufacturer'].strip()
                    
                    full_name = f"{manufacturer} {name}" if manufacturer not in name else name
                    db[str(car_id)] = full_name
                except (ValueError, KeyError):
                    continue
                    
        with open(TARGET_JSON, 'w', encoding='utf-8') as f:
            json.dump(db, f, indent=2, ensure_ascii=False)
            
        print(f"Successfully generated {TARGET_JSON} with {len(db)} cars.")
        
    except Exception as e:
        print(f"Failed to update car database: {e}")

if __name__ == '__main__':
    main()
