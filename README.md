<p align="center">
  <img src="site/logo.svg" width="96" alt="">
</p>

<h1 align="center">nutscope</h1>

<p align="center">
  A Prometheus exporter for Nutanix Prism Central,<br>
  with its Grafana dashboards and its alert rules.
</p>

<p align="center">
  <a href="https://fen0l.github.io/nutscope/">Website</a> ·
  <a href="https://fen0l.github.io/nutscope/dashboards.html">Dashboards</a> ·
  <a href="https://fen0l.github.io/nutscope/build.html">Build your dashboard</a> ·
  <a href="docs/coverage.md">Coverage</a>
</p>

<p align="center">
  <a href="https://github.com/Fen0l/nutscope/actions/workflows/ci.yml"><img src="https://github.com/Fen0l/nutscope/actions/workflows/ci.yml/badge.svg" alt="ci"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-7c3aed" alt="MIT licence"></a>
</p>

<p align="center">
  <a href="https://fen0l.github.io/nutscope/dashboards.html"><img src="site/screenshots/overview.png" width="860" alt="The overview dashboard in Grafana"></a>
</p>

Reads the Prism Central v4 REST API with a read-only account. GET requests only. One
exporter can read several Prism Centrals.

## What you get

- The exporter: 77 collectors, one per list of the v4 API.
- 16 Grafana dashboards, 244 panels.
- 46 Prometheus alert rules, one file per area.
- A [page](https://fen0l.github.io/nutscope/build.html) to build one dashboard from the
  panels you pick.

Coverage: [docs/coverage.md](docs/coverage.md).

## Install

You need the address of Prism Central and a read-only account with the Prism Viewer and
Security Viewer roles. The credential is an API key, or a user name and a password.

The credential is sent once. After that nutscope uses the session that Prism Central
opens, so Prism Central does not write an audit entry for every request. With these two
roles the list of object stores comes back empty: the role that shows them is not found
yet.

### Kubernetes

```sh
kubectl create secret generic nutscope-credential \
  --from-literal=api_key='...'

helm install nutscope oci://ghcr.io/fen0l/charts/nutscope \
  --set prismCentral.host=pc.example.com \
  --set prismCentral.credentialSecret=nutscope-credential
```

With the Prometheus Operator and the Grafana dashboard sidecar, add:

```sh
  --set serviceMonitor.enabled=true \
  --set prometheusRule.enabled=true \
  --set dashboards.enabled=true
```

Values: [charts/nutscope/README.md](charts/nutscope/README.md).
No internet in the cluster: [docs/airgap.md](docs/airgap.md).

### Docker

```sh
read -s NUTSCOPE_API_KEY
export NUTSCOPE_API_KEY

docker run --detach --publish 10065:10065 \
  --env NUTSCOPE_HOST=pc.example.com \
  --env NUTSCOPE_API_KEY \
  ghcr.io/fen0l/nutscope
```

### From source

Needs [uv](https://docs.astral.sh/uv/) and Python 3.11+.

```sh
git clone https://github.com/Fen0l/nutscope
cd nutscope
uv sync
cp nutscope.example.toml nutscope.toml
chmod 600 nutscope.toml      # address and credential go here
make run                     # http://127.0.0.1:10065/metrics
```

### Several Prism Centrals

One `[[prism_central]]` block each in `nutscope.toml`, see
[nutscope.example.toml](nutscope.example.toml). Metrics get a `pc` label and the
dashboards a picker.

## Use your own Prometheus and Grafana

The exporter is all you have to run. Dashboards and alert rules are plain files.

**Prometheus**: add a scrape job.

```yaml
scrape_configs:
  - job_name: nutscope
    static_configs:
      - targets: ["nutscope.example.com:10065"]
```

The exporter reads Prism Central every 300 seconds on its own timer. A scrape never
triggers a request to Prism Central, so any scrape interval is safe. Settings that rarely
change, such as licences, users and policies, are read at one reading out of six.

**Alert rules**: copy the files of [alerts/](alerts) next to your Prometheus configuration
and load them.

```yaml
rule_files:
  - /etc/prometheus/nutscope/*.yaml
```

Thresholds and durations are starting points. Change them to fit your site.

**Grafana**: import the JSON files of [dashboards/](dashboards) (Dashboards > New >
Import). Each one has a data source picker, choose your Prometheus. To provision them from
files instead, see [dev/grafana/](dev/grafana).

For a single dashboard with only the panels you want, use the
[builder](https://fen0l.github.io/nutscope/build.html).

## Options

| Option | Default | |
|---|---|---|
| `--config` | | configuration file |
| `--address` | 127.0.0.1 | address to listen on, the image uses 0.0.0.0 |
| `--port` | 10065 | port to listen on |
| `--interval` | 300 | seconds between two readings of Prism Central |
| `--slow-every` | 6 | settings that rarely change are read at one reading out of this many, 1 reads everything every time |
| `--skip` | | collector to leave out, may be repeated. `skip = [...]` in a `[[prism_central]]` block does it for one Prism Central |

## Behaviour toward Prism Central

- GET requests only.
- One request per second.
- A rejected credential (401) is never retried, because retries lock accounts. The
  exporter keeps serving and sets `nutscope_credential_rejected`.
- A refused list (403) fails that collector only. Dashboards show "Not read", not zero.

## Demo

```sh
make demo        # Grafana on http://127.0.0.1:3001
make demo-down
```

Example data, no Prism Central needed. Needs Docker. See [demo/README.md](demo/README.md).

## Development

```sh
uv sync
make ci          # format check, lint, tests
make dev         # exporter + local Prometheus and Grafana
make image
make chart
```

Adding a collector: [docs/adding-a-collector.md](docs/adding-a-collector.md).
Releasing: [docs/releasing.md](docs/releasing.md).

## TODO

- Register port 10065 on the Prometheus default port list.

## Licence

MIT. See [LICENSE](LICENSE).
