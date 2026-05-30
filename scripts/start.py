"""Launch ForzaTuner with one click All services"""
import subprocess
import sys
import os

if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    print("🏎  ForzaTuner Starting...")
    print("   API + Web Dashboard: http://127.0.0.1:8000")
    print("   MCP Server Ready (For Gemini CLI call)")
    print("   Press Ctrl+C Stop\n")

    result = subprocess.run([
        sys.executable, "-m", "uvicorn",
        "src.api.server:app",
        "--host", "0.0.0.0",
        "--port", "8000",
        "--reload",
    ])
