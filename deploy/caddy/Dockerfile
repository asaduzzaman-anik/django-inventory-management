# Build context is the repository root (see docker-compose.prod.yml).
FROM node:22-alpine AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# Same origin as the API, so no CORS is needed.
ENV VITE_API_URL=/api/v1
RUN npm run build

FROM caddy:2-alpine
COPY deploy/caddy/Caddyfile /etc/caddy/Caddyfile
COPY --from=frontend /frontend/dist /srv/frontend
