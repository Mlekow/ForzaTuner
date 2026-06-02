import json
import re
import os

def parse_readme():
    readme_path = os.path.join(os.path.dirname(__file__), '..', 'temp_repo', 'README.md')
    out_path = os.path.join(os.path.dirname(__file__), '..', 'src', 'telemetry', 'cars.json')
    
    car_dict = {}
    
    with open(readme_path, 'r', encoding='utf-8') as f:
        for line in f:
            # Match lines like: "- McLaren 765LT, ID - 3482"
            match = re.match(r'^\s*-\s*(.+?),\s*ID\s*-\s*(\d+)', line)
            if match:
                name = match.group(1).strip()
                ordinal = match.group(2).strip()
                car_dict[ordinal] = name
                
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(car_dict, f, ensure_ascii=False, indent=2)
        
    print(f"Successfully parsed {len(car_dict)} cars into {out_path}")

if __name__ == "__main__":
    parse_readme()
