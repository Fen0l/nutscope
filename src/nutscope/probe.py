import argparse
import getpass
import json
import sys

from nutscope.config import ConfigError, load
from nutscope.prism import Client, CredentialRejected, Reply, api_key, basic, https_sender

ONE = "?$limit=1"

ENDPOINTS: tuple[str, ...] = (
    "/api/licensing/v4.3/agreements/eula",
    "/api/licensing/v4.3/config/license-keys" + ONE,
    "/api/licensing/v4.3/config/reclaim-license-tokens" + ONE,
    "/api/licensing/v4.3/config/features" + ONE,
    "/api/licensing/v4.3/config/licenses" + ONE,
    "/api/licensing/v4.3/config/settings" + ONE,
    "/api/licensing/v4.3/config/violations" + ONE,
    "/api/licensing/v4.3/config/allowances" + ONE,
    "/api/licensing/v4.3/config/entitlements" + ONE,
    "/api/licensing/v4.3/config/compliances" + ONE,
    "/api/licensing/v4.3/config/recommendations" + ONE,
    "/api/lifecycle/v4.2/resources/bundles" + ONE,
    "/api/lifecycle/v4.2/resources/config",
    "/api/lifecycle/v4.2/resources/entities" + ONE,
    "/api/lifecycle/v4.2/resources/images" + ONE,
    "/api/lifecycle/v4.2/resources/lcm-histories" + ONE,
    "/api/lifecycle/v4.2/resources/lcm-summaries" + ONE,
    "/api/lifecycle/v4.2/resources/status",
    "/api/lifecycle/v4.2/resources/upgrade-selections" + ONE,
    "/api/security/v4.1/management/approval-policies",
    "/api/security/v4.1/report/stig-summaries" + ONE,
    "/api/security/v4.1/report/stigs" + ONE,
    "/api/security/v4.1/report/security-summaries" + ONE,
    "/api/security/v4.1/report/vulnerabilities" + ONE,
    "/api/dataprotection/v4.2/config/consistency-groups" + ONE,
    "/api/dataprotection/v4.2/config/cluster-capabilities" + ONE,
    "/api/dataprotection/v4.2/config/recovery-plan-jobs" + ONE,
    "/api/dataprotection/v4.2/config/recovery-points" + ONE,
    "/api/security/v4.1/config/key-management-servers",
)


def describe(path: str, reply: Reply) -> dict:
    answer = reply.json()
    data = answer.get("data")
    metadata = answer.get("metadata")
    first = data[0] if isinstance(data, list) and data else data

    return {
        "path": path,
        "status": reply.status,
        "seconds": round(reply.seconds, 3),
        "total": metadata.get("totalAvailableResults") if isinstance(metadata, dict) else None,
        "data": type(data).__name__,
        "fields": sorted(first) if isinstance(first, dict) else [],
        "rate_limit": {name: value for name, value in reply.headers.items() if "ratelimit" in name},
    }


def run(client: Client, paths: tuple[str, ...] = ENDPOINTS) -> list[dict]:
    results = []
    for number, path in enumerate(paths, start=1):
        result = ask(client, path)
        results.append(result)
        outcome = result.get("status") or result.get("error")
        print(f"[{number}/{len(paths)}] {outcome} {path}", file=sys.stderr, flush=True)
        if outcome != result.get("status") or outcome in (401, 429):
            break
    return results


def ask(client: Client, path: str) -> dict:
    try:
        return describe(path, client.get(path))
    except CredentialRejected:
        return {"path": path, "status": 401}
    except OSError as error:
        cause = getattr(error, "reason", error)
        return {"path": path, "error": type(cause).__name__}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m nutscope.probe",
        description="Ask a Prism Central once what its endpoints return. Prints no value.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--config", help="configuration file, see nutscope.example.toml")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        pc = load(args.config)
    except ConfigError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2
    if pc.api_key:
        credential = api_key(pc.api_key)
    else:
        password = pc.password or getpass.getpass(f"Password for {pc.username}: ")
        credential = basic(pc.username, password)
    if pc.insecure:
        print("Warning: the Prism Central certificate is not verified.", file=sys.stderr)
    send = https_sender(pc.ca_file, pc.insecure)
    client = Client(pc.host, credential, pc.port, send=send)

    print(f"Probing {pc.host}: {len(ENDPOINTS)} requests, one per second.", file=sys.stderr)
    results = run(client)
    print(json.dumps(results, indent=2))

    if client.rejected:
        print(
            "Prism Central rejected the credential (401). Stopped after that one attempt. "
            "Check the account before running again.",
            file=sys.stderr,
        )
        return 2
    return 0 if len(results) == len(ENDPOINTS) else 1


if __name__ == "__main__":
    sys.exit(main())
