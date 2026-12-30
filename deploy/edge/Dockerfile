FROM golang:1.27.5-alpine3.24@sha256:73ccbb50bd7aee45389a12248d61e76f144a841429551fd6208201b535b09868 AS build
# Preserve the complete selected module graph and metadata. Acquire source
# archives by the honest application/test package graph, not an indiscriminate
# download of every selected module's unused source. Retain all actual cache
# bytes in the exported stage; only /out's runtime artifacts enter final.
ENV CGO_ENABLED=0 GOTOOLCHAIN=local GOMODCACHE=/go/pkg/mod GOCACHE=/root/.cache/go-build GOPROXY=https://proxy.golang.org GOSUMDB=sum.golang.org GOENV=off GOPRIVATE="" GONOSUMDB="" GONOPROXY=""
WORKDIR /src
ARG ALPINE_MIRROR=https://dl-cdn.alpinelinux.org/alpine
RUN sed -i "s#https://dl-cdn.alpinelinux.org/alpine#${ALPINE_MIRROR%/}#g" /etc/apk/repositories \
    && apk --timeout 60 update \
    && apk --timeout 60 upgrade \
    && rm -rf /var/cache/apk/*
COPY deploy/edge/go.mod deploy/edge/go.sum deploy/edge/main.go ./
RUN mkdir -p /out/go-inputs && \
    sha256sum go.mod go.sum > /out/go-inputs/lock-before.txt && \
    go list -mod=readonly -m -f '{{if not .Main}}{{.Path}}@{{.Version}}{{end}}' all > /tmp/edge-selected-before.txt && \
    sed '/^$/d' /tmp/edge-selected-before.txt | LC_ALL=C sort -u > /out/go-inputs/selected-before.txt && \
    go list -mod=readonly -deps -test -f '{{if and .Module (not .Module.Main)}}{{.Module.Path}}@{{.Module.Version}}{{end}}' . > /tmp/edge-required-modules.txt && \
    sed '/^$/d' /tmp/edge-required-modules.txt | LC_ALL=C sort -u > /out/go-inputs/required-modules.txt && \
    test -s /out/go-inputs/required-modules.txt && \
    go list -mod=readonly -m -f '{{if and (not .Main) .Dir}}{{.Path}}@{{.Version}}{{end}}' all > /tmp/edge-existing-source-modules.txt && \
    cat /out/go-inputs/required-modules.txt /tmp/edge-existing-source-modules.txt > /tmp/edge-download-coordinate-input.txt && \
    sed '/^$/d' /tmp/edge-download-coordinate-input.txt | LC_ALL=C sort -u > /tmp/edge-explicit-downloads.txt && \
    xargs -r go mod download -json < /tmp/edge-explicit-downloads.txt > /out/go-inputs/downloads.json && \
    go mod verify > /out/go-inputs/download-verify.txt && \
    sha256sum -c /out/go-inputs/lock-before.txt
# Build, enumerate actual package roles and run existing package tests offline.
# JSON go-tool records plus physical cache within this same image bind the
# source/module/compile/test graph and the linked final binary separately.
RUN --network=none export GOPROXY=off GOSUMDB=off && \
    go env -json GOOS GOARCH GOHOSTOS GOHOSTARCH CGO_ENABLED GOTOOLCHAIN GOVERSION GOMODCACHE GOCACHE GOPROXY GOSUMDB GOENV GONOSUMDB GONOPROXY GOPRIVATE > /out/go-inputs/toolchain.json && \
    go list -mod=readonly -m -json all > /out/go-inputs/selected.json && \
    go list -mod=readonly -trimpath -deps -export -json . > /out/go-inputs/compile-packages.json && \
    go list -mod=readonly -trimpath -deps -test -json . > /out/go-inputs/test-packages.json && \
    go list -mod=readonly -trimpath -deps -export -f '{{if .Export}}{{.Export}}{{end}}' . > /tmp/edge-export-paths.txt && \
    sed '/^$/d' /tmp/edge-export-paths.txt | sort -u > /tmp/edge-export-paths-sorted.txt && \
    xargs -r sha256sum < /tmp/edge-export-paths-sorted.txt > /out/go-inputs/export-sha256.txt && \
    test -s /out/go-inputs/export-sha256.txt && \
    go test -mod=readonly -trimpath -json . > /out/go-inputs/test-result.json && \
    test -z "$(gofmt -l main.go)" && \
    go build -mod=readonly -trimpath -ldflags="-s -w" -o /out/caddy . && \
    sha256sum -c /out/go-inputs/export-sha256.txt && \
    go mod verify > /out/go-inputs/compile-verify.txt && \
    find "$GOMODCACHE" -path "$GOMODCACHE/cache" -prune -o -type d -name "*@v*" -print > /tmp/edge-extracted-roots.txt && \
    sort -u /tmp/edge-extracted-roots.txt > /out/go-inputs/extracted-roots.txt && \
    sha256sum -c /out/go-inputs/lock-before.txt && \
    cp go.mod go.sum /out/go-inputs/ && \
    go version -m /out/caddy > /out/build-info.txt && \
    go list -deps -f '{{if .Module}}{{.Module.Path}} {{.Module.Version}} {{.Module.Dir}}{{end}}' . | sort -u > /out/modules.txt && \
    while read -r module version directory; do \
      [ -n "$directory" ] || continue; \
      target="/out/licenses/$module@$version"; mkdir -p "$target"; \
      for file in "$directory"/LICENSE* "$directory"/NOTICE* "$directory"/COPYING* "$directory"/COPYRIGHT* "$directory"/PATENTS* "$directory"/AUTHORS*; do \
        if [ -f "$file" ]; then cp "$file" "$target/"; fi; \
      done; \
    done < /out/modules.txt && \
    mkdir -p /out/licenses/go && cp /usr/local/go/LICENSE /usr/local/go/PATENTS /out/licenses/go/
COPY LICENSE /out/licenses/shopmate-ai/LICENSE

FROM caddy:2.11.9-alpine@sha256:71d41fe4b1ae92a058abc87afe614178b996d8a6b96d0f4c71ae30606e5927e3
ARG ALPINE_MIRROR=https://dl-cdn.alpinelinux.org/alpine
RUN sed -i "s#https://dl-cdn.alpinelinux.org/alpine#${ALPINE_MIRROR%/}#g" /etc/apk/repositories \
    && apk --timeout 60 add --no-cache --upgrade zlib=1.4-r0 'libcrypto3>=3.5.9-r2' 'libssl3>=3.5.9-r2' \
    'busybox>=1.37.0-r32' 'busybox-binsh>=1.37.0-r32' 'ssl_client>=1.37.0-r32'
COPY --from=build /out/caddy /usr/bin/caddy
COPY --from=build /out/licenses/ /usr/share/licenses/shopmate-edge/
COPY --from=build /out/build-info.txt /out/modules.txt /usr/share/caddy/
ARG VCS_REF=local
LABEL org.opencontainers.image.title="ShopMate-AI dependency-updated Caddy edge" \
      org.opencontainers.image.source="https://github.com/WangJinyangX/ShopMate-AI" \
      org.opencontainers.image.revision=$VCS_REF
