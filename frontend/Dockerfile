# Frontend (React + Vite) image: the site is built, then served by nginx,
# which also forwards /api to the backend.
# Build from the frontend folder:   docker build -t translator-web .
# The backend address is set with API_UPSTREAM (default: http://api:8000, the compose service).

FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
ENV API_UPSTREAM=http://api:8000
# nginx fills ${API_UPSTREAM} into the config when the container starts
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80

# Healthy = nginx is serving (its own /healthz; the backend has a check of its own)
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1/healthz"]
