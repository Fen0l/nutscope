# nutscope Helm chart

Installs the nutscope exporter in Kubernetes. It can also install the alert rules and
the Grafana dashboards of this repository.

The chart always runs one pod. Two pods would send every request to Prism Central twice.

## One Prism Central

Create the Secret with the credential of the read-only account. The chart never creates
it, so the credential is never written in a values file.

```sh
kubectl create namespace monitoring
kubectl --namespace monitoring create secret generic nutscope-credential \
  --from-literal=api_key='...'
```

For a user name and a password, the keys are `username` and `password`.

```sh
helm install nutscope oci://ghcr.io/<owner>/charts/nutscope \
  --namespace monitoring \
  --set prismCentral.host=pc.example.com \
  --set prismCentral.credentialSecret=nutscope-credential
```

`<owner>` is the GitHub account that publishes nutscope.

## Several Prism Centrals

Write a configuration file with one `[[prism_central]]` block for each, as in
[nutscope.example.toml](../../nutscope.example.toml). Put it in a Secret under the key
`nutscope.toml`.

```sh
kubectl --namespace monitoring create secret generic nutscope-config \
  --from-file=nutscope.toml
```

```sh
helm install nutscope oci://ghcr.io/<owner>/charts/nutscope \
  --namespace monitoring \
  --set configSecret=nutscope-config
```

## The certificate of Prism Central

nutscope verifies the certificate of Prism Central. When a private certificate authority
signed it, put that authority in a ConfigMap under the key `ca.crt` and set `caConfigMap`
to the name of the ConfigMap.

With several Prism Centrals, the files of the ConfigMap are in `/etc/nutscope/ca`. Name
one of them with `ca_file` in each block of the configuration file.

`prismCentral.insecure=true` turns the verification off. The credential then goes to
whoever answers at that address.

## Scraping, alert rules and dashboards

All three are off by default.

| Value | What it adds | What it needs |
|---|---|---|
| `serviceMonitor.enabled` | a ServiceMonitor for the exporter | the Prometheus Operator |
| `prometheusRule.enabled` | the rules of `alerts/` as one PrometheusRule | the Prometheus Operator |
| `dashboards.enabled` | the dashboards of `dashboards/`, one ConfigMap each | the dashboard sidecar of the Grafana chart |

If your Prometheus selects ServiceMonitors and rules by label, give the label in
`serviceMonitor.labels` and `prometheusRule.labels`. The dashboards carry the label
`grafana_dashboard: "1"`. Change it in `dashboards.labels` if your sidecar looks for
another one.

## Other values

| Value | Default | Meaning |
|---|---|---|
| `image.registry` | set by the release | registry of the image |
| `image.repository` | `nutscope` | name of the image in the registry |
| `image.tag` | the version of the chart | tag of the image |
| `prismCentral.port` | `9440` | port of Prism Central |
| `interval` | `300` | seconds between two readings of Prism Central |
| `slowEvery` | `6` | settings that rarely change are read at one reading out of this many; `1` reads everything every time |
| `skip` | `[]` | collectors not to run, for every Prism Central. For one Prism Central only, write `skip` in its block of the configuration file |
| `port` | `10065` | port of `/metrics` |
| `resources` | `{}` | requests and limits of the pod |

`nodeSelector`, `tolerations`, `affinity`, `imagePullSecrets`, `podSecurityContext` and
`securityContext` are passed to the pod as they are. The comments in
[values.yaml](values.yaml) describe every value.

## A rejected credential

When Prism Central rejects the credential, nutscope stops sending requests and the metric
`nutscope_credential_rejected` is 1. The pod is not restarted, because a restart would
send the same credential again. Correct the Secret, then restart the pod yourself:

```sh
kubectl --namespace monitoring rollout restart deployment nutscope
```

A changed Secret is also only read after a restart.

## From a checkout

`image.registry` is empty in the repository. Build the image and give its tag:

```sh
make image
helm install nutscope charts/nutscope --set image.tag=dev ...
```

The folders `dashboards` and `alerts` of the chart are links to the folders of the
repository, so each file exists once.
