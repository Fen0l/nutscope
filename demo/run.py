import argparse
import contextlib
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import prism_central

from nutscope.app import serve
from nutscope.prism import Client

INTERVAL = 60


def no_pause(seconds: float) -> None:
    pass


def main() -> int:
    parser = argparse.ArgumentParser(description="nutscope with example data, for the demo.")
    parser.add_argument("--address", default="127.0.0.1", help="address to listen on")
    parser.add_argument("--port", type=int, default=10065, help="port to listen on")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    client = Client("demo.example.com", {}, send=prism_central.send, sleep=no_pause)
    with contextlib.suppress(KeyboardInterrupt):
        serve(args.address, args.port, {"demo": client}, INTERVAL)
    return 0


if __name__ == "__main__":
    sys.exit(main())
