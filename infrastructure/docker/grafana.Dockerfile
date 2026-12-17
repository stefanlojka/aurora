# Grafana with only the plugins AURORA uses: the Prometheus data source and the canvas panel.
# Each bundled data source is a Go program of its own, and the unused ones carried most of the
# image's fixable findings (ADR 0013). What remains is in .trivyignore until Grafana releases a fix.
FROM grafana/grafana:13.4.0@sha256:0dcf4655bb133fe9f477dadc16c89b28d3da234b4598221ea693c391ac0d68b2
USER root
# upgrade: security fixes Alpine has released since the base image was built (scripts/scan-images.sh).
RUN apk upgrade --no-cache \
    && cd /usr/share/grafana/data/plugins-bundled \
    && find . -mindepth 1 -maxdepth 1 ! -name prometheus ! -name canvas -exec rm -rf {} +
USER 472
