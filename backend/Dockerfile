FROM node:24.24.0-alpine3.24@sha256:0a86784c21bbebb1d901d01fcfb06659da580c0d7e81a712d93e4fa2fb3a89f0 AS dependencies
WORKDIR /app/backend
ARG ALPINE_MIRROR=https://dl-cdn.alpinelinux.org/alpine
RUN sed -i "s#https://dl-cdn.alpinelinux.org/alpine#${ALPINE_MIRROR%/}#g" /etc/apk/repositories \
    && apk --timeout 60 update \
    && apk --timeout 60 upgrade \
    && apk --timeout 60 add --no-cache poppler-utils \
    && rm -rf /var/cache/apk/* \
    && awk 'BEGIN { RS=""; FS="\n" } /(^|\n)P:poppler-utils(\n|$)/ { for (i=1; i<=NF; i++) if ($i ~ /^[PVLoc]:/) print $i }' /lib/apk/db/installed > /tmp/poppler-utils.apk-info \
    && grep -qx 'P:poppler-utils' /tmp/poppler-utils.apk-info \
    && for f in /usr/bin/pdfinfo /usr/bin/pdftotext /usr/bin/pdftoppm; do apk info --who-owns "$f" | grep -q 'poppler-utils-' || exit 1; done \
    && sha256sum /usr/bin/pdfinfo /usr/bin/pdftotext /usr/bin/pdftoppm > /tmp/poppler-utils.SHA256SUMS
COPY backend/package*.json ./
COPY backend/vendor ./vendor
ARG NPM_REGISTRY=https://registry.npmjs.org
ARG NPM_PREFER_OFFLINE=false
RUN --mount=type=cache,id=shopmate-api-npm24,target=/root/.npm,sharing=locked \
    npm ci --omit=dev --registry="${NPM_REGISTRY}" --prefer-offline="${NPM_PREFER_OFFLINE}"

# Copy only the original runtime executables; never carry npm/Yarn in released lower layers.
FROM alpine:3.24.4@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf
WORKDIR /app/backend
ENV NODE_VERSION=24.24.0 YARN_VERSION=1.22.22
ARG ALPINE_MIRROR=https://dl-cdn.alpinelinux.org/alpine
RUN sed -i "s#https://dl-cdn.alpinelinux.org/alpine#${ALPINE_MIRROR%/}#g" /etc/apk/repositories \
    && apk --timeout 60 update \
    && apk --timeout 60 upgrade \
    && apk --timeout 60 add 'libcrypto3>=3.5.9-r2' 'libssl3>=3.5.9-r2' poppler poppler-data font-noto-cjk \
        libatomic=15.2.0-r5 libgcc=15.2.0-r5 libstdc++=15.2.0-r5 \
    && rm -rf /var/cache/apk/* \
    && addgroup -g 1000 node && adduser -u 1000 -G node -s /bin/sh -D node
COPY --from=dependencies /usr/local/bin/node /usr/local/bin/node
COPY --from=dependencies /usr/local/bin/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
COPY --from=dependencies /usr/local/LICENSE /usr/local/LICENSE
ENTRYPOINT ["docker-entrypoint.sh"]
COPY --from=dependencies /app/backend/node_modules ./node_modules
# These three tools use Poppler's Splash renderer; pdftocairo and its Cairo/X11 dependencies are unused.
COPY --from=dependencies /usr/bin/pdfinfo /usr/bin/pdftotext /usr/bin/pdftoppm /usr/bin/
COPY --from=dependencies /tmp/poppler-utils.apk-info /tmp/poppler-utils.SHA256SUMS /app/licenses/
COPY backend/package*.json ./
COPY backend/src ./src
COPY shared/domain /app/shared/domain
COPY LICENSE /app/LICENSE
COPY THIRD_PARTY_NOTICES.md /app/licenses/THIRD_PARTY_NOTICES.md
COPY third_party/sharp-libvips-1.3.4-NOTICES.txt /app/licenses/sharp-libvips-NOTICES.txt
COPY backend/scripts/admin-password.ts backend/scripts/reset-mfa.ts ./scripts/
RUN mkdir -p /app/data /app/backups && chown node:node /app/data /app/backups
USER node
ENV HOST=0.0.0.0 PORT=3001 DATABASE_PATH=/app/data/shopmate.sqlite
ARG VCS_REF=local
ENV VCS_REF=$VCS_REF
LABEL org.opencontainers.image.source="https://github.com/WangJinyangX/ShopMate-AI" \
      org.opencontainers.image.revision=$VCS_REF
HEALTHCHECK --interval=15s --timeout=3s --start-period=15s --retries=3 CMD node -e "fetch('http://127.0.0.1:3001/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
EXPOSE 3001
CMD ["node", "--import", "tsx", "src/index.ts"]
