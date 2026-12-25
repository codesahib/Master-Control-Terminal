FROM node:20-alpine AS personal-website
WORKDIR /app
COPY personal-website/frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY personal-website/frontend/ ./
ENV PUBLIC_URL=/ REACT_APP_ROUTER_MODE=browser REACT_APP_ENABLE_BACKEND=false
RUN npm run build

FROM node:20-alpine AS terminal
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
ENV VITE_BASE_PATH=/master-control-terminal/ VITE_API_URL=/master-control-terminal/api VITE_ACCESS_ENABLED=true
RUN npm run build

FROM nginx:stable-alpine
ARG WEBSITE_REVISION=unknown
LABEL com.codesahib.website-revision=$WEBSITE_REVISION
COPY deployment/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=personal-website /app/build/ /srv/website/
COPY --from=terminal /app/dist/ /srv/private/master-control-terminal/
