import argparse
import contextlib
import logging
import sys

from nutscope import __version__
from nutscope.app import COLLECTORS, Collector, serve
from nutscope.config import ConfigError, PrismCentral, load
from nutscope.prism import Client, api_key, basic, https_sender

DEFAULT_PORT = 10065
DEFAULT_INTERVAL = 300
DEFAULT_SLOW_EVERY = 6

log = logging.getLogger("nutscope")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="nutscope",
        description="Prometheus exporter for Nutanix Prism Central.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--config", help="configuration file, see nutscope.example.toml")
    parser.add_argument("--address", default="127.0.0.1", help="address to listen on")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="port to listen on")
    parser.add_argument(
        "--interval",
        type=float,
        default=DEFAULT_INTERVAL,
        help="seconds between two readings of Prism Central",
    )
    parser.add_argument(
        "--slow-every",
        type=int,
        default=DEFAULT_SLOW_EVERY,
        metavar="N",
        help="read the settings that rarely change, such as licences, users and policies, "
        "at one reading out of N; 1 reads everything every time",
    )
    parser.add_argument(
        "--skip",
        action="append",
        default=[],
        choices=sorted(COLLECTORS),
        metavar="COLLECTOR",
        help="a collector not to run, such as capacity_host_stats; may be given several times",
    )
    return parser.parse_args(argv)


def client_for(pc: PrismCentral) -> Client:
    if pc.api_key:
        credential = api_key(pc.api_key)
    elif pc.username and pc.password:
        credential = basic(pc.username, pc.password)
    else:
        raise ConfigError("password is not set: use NUTSCOPE_PASSWORD or the file")
    return Client(pc.host, credential, pc.port, send=https_sender(pc.ca_file, pc.insecure))


def collectors_for(pc: PrismCentral, skip: list[str]) -> dict[str, Collector]:
    unknown = sorted(set(pc.skip) - set(COLLECTORS))
    if unknown:
        raise ConfigError(f"unknown collector in skip of {pc.name}: {', '.join(unknown)}")
    left_out = {*skip, *pc.skip}
    return {name: run for name, run in COLLECTORS.items() if name not in left_out}


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        prism_centrals = load(args.config)
        clients = {pc.name: client_for(pc) for pc in prism_centrals}
        collectors = {pc.name: collectors_for(pc, args.skip) for pc in prism_centrals}
    except ConfigError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2
    for pc in prism_centrals:
        if pc.insecure:
            log.warning("the certificate of Prism Central %s is not verified", pc.name)

    with contextlib.suppress(KeyboardInterrupt):
        serve(args.address, args.port, clients, args.interval, collectors, args.slow_every)
    return 0


if __name__ == "__main__":
    sys.exit(main())
