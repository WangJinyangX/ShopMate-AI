FROM node:24.24.0-alpine3.24@sha256:0a86784c21bbebb1d901d01fcfb06659da580c0d7e81a712d93e4fa2fb3a89f0 AS build
WORKDIR /app/frontend
ARG ALPINE_MIRROR=https://dl-cdn.alpinelinux.org/alpine
RUN sed -i "s#https://dl-cdn.alpinelinux.org/alpine#${ALPINE_MIRROR%/}#g" /etc/apk/repositories \
    && apk --timeout 60 update \
    && apk --timeout 60 upgrade \
    && rm -rf /var/cache/apk/*
COPY frontend/package*.json ./
ARG NPM_REGISTRY=https://registry.npmjs.org
ARG NPM_PREFER_OFFLINE=false
RUN --mount=type=cache,id=shopmate-web-npm24,target=/root/.npm,sharing=locked \
    npm ci --registry="${NPM_REGISTRY}" --prefer-offline="${NPM_PREFER_OFFLINE}" && \
    node --input-type=module -e "await import('rolldown')"
COPY frontend/ ./
COPY shared/ /app/shared/
RUN npm run build

FROM nginx:1.30.9-alpine-slim@sha256:2192246648c6f5e77d39051cc572201eca0eb006a4bad0347eeab4768415b682
ARG ALPINE_MIRROR=https://dl-cdn.alpinelinux.org/alpine
# The official image supplies its own nginx package and config at this version.
RUN sed -i "s#https://dl-cdn.alpinelinux.org/alpine#${ALPINE_MIRROR%/}#g" /etc/apk/repositories \
    && apk --timeout 60 update \
    && apk --timeout 60 upgrade --ignore nginx \
    && apk --timeout 60 add 'libcrypto3>=3.5.9-r2' 'libssl3>=3.5.9-r2' \
    && rm -rf /var/cache/apk/*
ARG VCS_REF=local
LABEL org.opencontainers.image.source="https://github.com/WangJinyangX/ShopMate-AI" \
      org.opencontainers.image.revision=$VCS_REF
COPY frontend/nginx/nginx.conf /etc/nginx/conf.d/default.conf
RUN nginx -t
COPY --from=build /app/frontend/dist /usr/share/nginx/html
COPY LICENSE /usr/share/nginx/html/licenses/shopmate.txt
COPY THIRD_PARTY_NOTICES.md /usr/share/nginx/html/licenses/THIRD_PARTY_NOTICES.md
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 CMD wget -q -O /dev/null http://127.0.0.1/api/health || exit 1
EXPOSE 80
