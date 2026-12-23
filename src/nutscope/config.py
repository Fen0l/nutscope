import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field

KEYS = ("host", "port", "api_key", "username", "password", "ca_file", "insecure")
FILE_KEYS = ("name", "skip", *KEYS)
DEFAULT_PORT = 9440


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class PrismCentral:
    host: str
    api_key: str | None = field(default=None, repr=False)
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    port: int = DEFAULT_PORT
    ca_file: str | None = None
    insecure: bool = False
    name: str = ""
    skip: tuple[str, ...] = ()


def load(config_file: str | None, environ: Mapping[str, str] = os.environ) -> list[PrismCentral]:
    config_file = config_file or environ.get("NUTSCOPE_CONFIG")
    tables = read_file(config_file) if config_file else []
    from_environment = {
        key: environ["NUTSCOPE_" + key.upper()]
        for key in KEYS
        if environ.get("NUTSCOPE_" + key.upper())
    }

    if len(tables) > 1:
        if from_environment:
            variables = ", ".join("NUTSCOPE_" + key.upper() for key in from_environment)
            raise ConfigError(f"{variables} cannot be used with several [[prism_central]]")
        found = [prism_central(table) for table in tables]
    else:
        found = [prism_central({**(tables[0] if tables else {}), **from_environment})]

    names = [pc.name for pc in found]
    if len(set(names)) < len(names):
        raise ConfigError("two [[prism_central]] have the same name: give each its own name")
    return found


def prism_central(values: dict) -> PrismCentral:
    if not values.get("host"):
        raise ConfigError("host is not set: use NUTSCOPE_HOST or the file")
    if values.get("api_key") and (values.get("username") or values.get("password")):
        raise ConfigError("give an api_key, or a username and a password, not both")
    if not values.get("api_key") and not values.get("username"):
        raise ConfigError("no credential: set api_key, or username and password")
    skip = values.get("skip", [])
    if not isinstance(skip, list) or not all(isinstance(name, str) for name in skip):
        raise ConfigError('skip must be a list of collector names, such as ["vms_stats"]')
    try:
        port = int(values.get("port", DEFAULT_PORT))
    except ValueError:
        raise ConfigError("port is not a number") from None

    return PrismCentral(
        host=values["host"],
        api_key=values.get("api_key"),
        username=values.get("username"),
        password=values.get("password"),
        port=port,
        ca_file=values.get("ca_file"),
        insecure=as_bool(values.get("insecure", False)),
        name=values.get("name") or values["host"],
        skip=tuple(skip),
    )


def as_bool(value: bool | str) -> bool:
    if isinstance(value, bool):
        return value
    if value.lower() in ("true", "1", "yes"):
        return True
    if value.lower() in ("false", "0", "no"):
        return False
    raise ConfigError(f"insecure must be true or false, not {value!r}")


def read_file(path: str) -> list[dict]:
    try:
        with open(path, "rb") as file:
            found = tomllib.load(file).get("prism_central", [])
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"cannot read {path}: {error}") from None

    tables = found if isinstance(found, list) else [found]
    for table in tables:
        unknown = sorted(set(table) - set(FILE_KEYS))
        if unknown:
            raise ConfigError(f"unknown key in [prism_central] of {path}: {', '.join(unknown)}")
    return tables
