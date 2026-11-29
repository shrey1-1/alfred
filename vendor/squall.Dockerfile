# squall at commit 40dbe0126414, vendored because the upstream repo is private.
# Same build as upstream minus BuildKit cache mounts, so the classic builder works too.
FROM golang:1.24 AS builder
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /out/squall ./cmd/squall

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=builder /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=builder /out/squall /squall
EXPOSE 7777 9000
USER nonroot:nonroot
ENTRYPOINT ["/squall"]
