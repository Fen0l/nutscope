import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "site" / "screenshots"
VIEW = "kiosk&theme=light&from=now-24h&to=now"
DRAWING_TIME = 30000

# Size cust conf
WIDTH = 1600
TOP_HEIGHT = 1000
LEFT = 16 
TOP = 65
GAP = 8
UNIT = 30
COLUMN = (WIDTH - 2 * LEFT - 23 * GAP) / 24


def place(grid: dict) -> str:
    x = LEFT + grid["x"] * (COLUMN + GAP)
    y = TOP + grid["y"] * (UNIT + GAP)
    width = grid["w"] * (COLUMN + GAP) - GAP
    height = grid["h"] * (UNIT + GAP) - GAP

    return f"{round(width)}x{round(height)}+{round(x)}+{round(y)}"


def cut(whole: Path, where: str, picture: Path) -> None:
    subprocess.run(
        ["convert", whole, "-crop", where, "+repage", "-colors", "256", "-strip", picture],
        check=True,
    )


def take(grafana: str, name: str, dashboard: dict) -> None:
    lines = max(panel["gridPos"]["y"] + panel["gridPos"]["h"] for panel in dashboard["panels"])
    height = max(TOP_HEIGHT, TOP + lines * (UNIT + GAP) + 40)
    whole = OUT / f"{name}-whole.png"
    subprocess.run(
        [
            "chromium-browser",
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            f"--window-size={WIDTH},{height}",
            f"--virtual-time-budget={DRAWING_TIME}",
            f"--screenshot={whole}",
            f"{grafana}/d/{dashboard['uid']}?{VIEW}",
        ],
        check=True,
        capture_output=True,
    )
    cut(whole, f"{WIDTH}x{TOP_HEIGHT}+0+0", OUT / f"{name}.png")
    for panel in dashboard["panels"]:
        cut(whole, place(panel["gridPos"]), OUT / "panels" / f"{name}-{panel['id']}.png")
        
    whole.unlink()


def main() -> None:
    grafana = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:3000"
    (OUT / "panels").mkdir(parents=True, exist_ok=True)
    for path in sorted((REPO / "dashboards").glob("*.json")):
        take(grafana, path.stem, json.loads(path.read_text()))
        print(path.stem)


if __name__ == "__main__":
    main()
