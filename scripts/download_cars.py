import urllib.request
import json
import csv
import io
import os

urls = [
    # Forza Motorsport Ordinals CSV
    "https://raw.githubusercontent.com/bluemanos/forza-motorsport-car-track-ordinal/main/ForzaMotorsport_CarOrdinal.csv",
    # Alternative raw CSV links could be added here
]

def download_cars():
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            data = urllib.request.urlopen(req, timeout=10).read().decode('utf-8')
            reader = csv.DictReader(io.StringIO(data))
            d = {}
            for row in reader:
                if 'ID' in row:
                    make = row.get('Make', '')
                    model = row.get('Model', '')
                    year = row.get('Year', '')
                    name = f"{make} {model} {year}".strip()
                    d[row['ID']] = name
            
            if d:
                out_path = os.path.join(os.path.dirname(__file__), '..', 'src', 'telemetry', 'cars.json')
                with open(out_path, 'w', encoding='utf-8') as f:
                    json.dump(d, f, ensure_ascii=False, indent=2)
                print(f"Successfully downloaded and saved {len(d)} cars to {out_path}")
                return
        except Exception as e:
            print(f"Failed to fetch {url}: {e}")
            
    print("Could not download car ordinals, writing a small mock JSON.")
    mock = {
        "2795": "Chevrolet Corvette Stingray Coupe 2020",
        "1171": "Ferrari 599XX 2010"
    }
    out_path = os.path.join(os.path.dirname(__file__), '..', 'src', 'telemetry', 'cars.json')
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(mock, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    download_cars()
