# Air-gapped install

nutscope talks to Prism Central only. Nothing is downloaded at run time, and the
dashboards use built-in Grafana panels, no plugin.

The examples use a registry at `registry.example.com`.

## 1. Download

On a machine with internet:

```sh
VERSION=0.1.0

docker pull ghcr.io/fen0l/nutscope:$VERSION
docker save ghcr.io/fen0l/nutscope:$VERSION --output nutscope-$VERSION.tar
helm pull oci://ghcr.io/fen0l/charts/nutscope --version $VERSION
```

Carry `nutscope-$VERSION.tar` (image, linux/amd64) and `nutscope-$VERSION.tgz` (chart)
inside. The chart is only needed for Kubernetes, or for the dashboards and alert rules.

## 2. Push

```sh
docker load --input nutscope-$VERSION.tar
docker tag ghcr.io/fen0l/nutscope:$VERSION registry.example.com/nutscope:$VERSION
docker push registry.example.com/nutscope:$VERSION
```

## 3. Run

### Kubernetes

```sh
kubectl create secret generic nutscope-credential \
  --from-literal=api_key='...'

helm install nutscope ./nutscope-$VERSION.tgz \
  --set image.registry=registry.example.com \
  --set prismCentral.host=pc.example.com \
  --set prismCentral.credentialSecret=nutscope-credential
```

`image.registry` is the only image value to change. A registry with projects takes the
project in the same value, e.g. `registry.example.com/monitoring`.

| Case | Add |
|---|---|
| Registry with a login | `--set 'imagePullSecrets[0].name=<pull secret>'` |
| Prism Central with a private CA | `--set caConfigMap=<ConfigMap with the key ca.crt>` |
| Prometheus Operator and Grafana sidecar | `--set serviceMonitor.enabled=true --set prometheusRule.enabled=true --set dashboards.enabled=true` |

### Docker

```sh
read -s NUTSCOPE_API_KEY
export NUTSCOPE_API_KEY

docker run --detach --publish 10065:10065 \
  --env NUTSCOPE_HOST=pc.example.com \
  --env NUTSCOPE_API_KEY \
  registry.example.com/nutscope:$VERSION
```

Dashboards and alert rules are in the chart file:

```sh
tar -xzf nutscope-$VERSION.tgz nutscope/dashboards nutscope/alerts
```

Load them as in [Use your own Prometheus and Grafana](../README.md#use-your-own-prometheus-and-grafana).

## Upgrade

Same three steps with the new version, with `helm upgrade` in place of `helm install`.
