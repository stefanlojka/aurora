# Web UI: static React build served by unprivileged nginx, which also proxies
# /api to the API service (single origin: no CORS needed in the deployment).
FROM node:24-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS build
WORKDIR /web
COPY frontend/web-app/package.json frontend/web-app/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/web-app/ ./
RUN npm run build

# The official image on nginx's stable line (even minor version), run unprivileged:
# nginx-unprivileged lagged behind nginx security releases by weeks.
FROM nginx:1.30-alpine@sha256:f0727776f9401cbf050049551a438f4a5343b007220b14c9432af54a0bb9a849
# Security fixes Alpine has released since the base image was built (scripts/scan-images.sh).
# The entrypoint's IPv6 script edits the stock default.conf; ours sets its own listen ports.
RUN apk upgrade --no-cache && rm /docker-entrypoint.d/10-listen-on-ipv6-by-default.sh
COPY infrastructure/docker/nginx/nginx.conf /etc/nginx/nginx.conf
COPY infrastructure/docker/nginx/default.conf /etc/nginx/conf.d/default.conf
COPY infrastructure/docker/nginx/app.conf infrastructure/docker/nginx/headers.conf infrastructure/docker/nginx/http.conf infrastructure/docker/nginx/https.conf /etc/nginx/aurora/
COPY --chmod=755 infrastructure/docker/nginx/40-aurora-tls.sh /docker-entrypoint.d/
COPY --from=build /web/dist /usr/share/nginx/html
USER 101
EXPOSE 8080 8443
