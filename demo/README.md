# The demonstration

nutscope with example data, a Prometheus and a Grafana, to show the dashboards without a
Prism Central.

```sh
make demo        # then open http://127.0.0.1:3001
make demo-down
```

## What runs

| Service | Address | What it is |
|---|---|---|
| nutscope | http://127.0.0.1:9780/metrics | the real collectors, reading the files in `data/` |
| Prometheus | http://127.0.0.1:9091 | scrapes nutscope and loads `alerts/` |
| Grafana | http://127.0.0.1:3001 | loads `dashboards/`. A visitor can look and cannot change anything |

`run.py` starts the exporter with `prism_central.send` in place of the HTTPS transport.
It reads no configuration and holds no credential, so it cannot reach a real Prism
Central.

## The data

`data/` holds one file per path of the API: the answer to
`/api/clustermgmt/v4.2/config/hosts` is `data/api/clustermgmt/v4.2/config/hosts.json`.
Every name, identifier and figure in it is invented. To show more clusters, hosts or
virtual machines, edit these files. A collector added to nutscope needs its files here:
`tests/test_demo.py` fails until every collector reads its data.

Three things move with the clock, and nothing is random:

- every date moves forward by whole days, so the inventory always looks written today
- in the statistics, the load figures follow a wave of six hours, between 75 % and 125 %
  of the value in the file
- a list of tasks holds only the status the request asks for

Two things do not move. The two certificates in `data/` have a fixed end date. The
filter on the creation time of failed tasks is not applied.

## Showing it to others

Only Grafana is meant to be reached from outside. `DEMO_BIND=0.0.0.0 make demo` opens its
port on every address of the machine. A reverse proxy with TLS in front of it is the
better way. Nobody can sign in to this Grafana, by design.
