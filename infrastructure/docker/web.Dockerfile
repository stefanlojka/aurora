# Web UI: static React build served by unprivileged nginx, which also proxies
# /api to the API service (single origin: no CORS needed in the deployment).
FROM node:24-slim AS build
WORKDIR /web
COPY frontend/web-app/package.json frontend/web-app/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/web-app/ ./
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY infrastructure/docker/nginx/default.conf /etc/nginx/conf.d/default.conf
COPY infrastructure/docker/nginx/app.conf infrastructure/docker/nginx/http.conf infrastructure/docker/nginx/https.conf /etc/nginx/aurora/
COPY --chmod=755 infrastructure/docker/nginx/40-aurora-tls.sh /docker-entrypoint.d/
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 8080 8443
