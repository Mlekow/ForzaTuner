"""Launch the single-process local dashboard and UDP receiver."""

from pathlib import Path

import uvicorn


def main():
    root = Path(__file__).resolve().parents[1]
    print("ForzaTuner  |  http://127.0.0.1:8000  |  UDP 20777", flush=True)
    uvicorn.run("src.api.server:app", host="127.0.0.1", port=8000, app_dir=str(root))


if __name__ == "__main__":
    main()
