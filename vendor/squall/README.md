# squall

> built specifically for [slug](https://slug.lat/) but useful for anyone running
> a Discord bot that needs to ban faster than its rate limiter lets it.

a Go proxy that sits between your bot and discord.com. you point your bot at
`http://squall:7777`, drop the rate limiter in your library, and let squall
handle buckets, retries, the TLS handshake, and the priority bypass for
antinuke fast paths.

it pretends to be Chrome 131 over a single persistent HTTP/2 connection per
token. one TCP+TLS handshake at startup, every request after rides the same
multiplexed stream. there is no Nagle, no fresh certificate verify, no Go
stdlib fingerprint that Cloudflare can sort into the bot lane.

## what it does

- transparent: any Discord library that lets you change the base URL works.
  for discord.py, `discord.http.Route.BASE = "http://squall:7777"`
- one persistent uTLS H2 connection per bot token
- per-bucket rate limiting, learned from response headers, no hardcoded
  routes
- priority header. set `X-Squall-Priority: critical` and the request skips
  the pre-flight wait. 429s are still handled reactively
- multi-token. one process can sit in front of many bots; each token has
  its own connection pool and rate-limit map
- gzip / brotli / zstd are decoded transparently and the
  `Content-Encoding` header is removed so libraries do not double-decode
- 204 / 304 responses skip the read-all allocation
- prometheus metrics on a separate port
- `/healthz` for liveness probes

## what it does not do

- terminate TLS toward your bot. plain HTTP. terminate at a sidecar if you
  need it
- cluster across nodes. one box is fine for a few hundred req/s; clustering
  is in the maybe-pile
- guarantee strict ordering across priority levels. critical bypasses the
  wait, that is it. add an outer scheduler if you need hard ordering

## quick start

```sh
go build ./cmd/squall
./squall -addr :7777 -metrics-addr :9000 -token "Bot YOUR_TOKEN"
```

or with docker:

```yaml
services:
  squall:
    build: .
    environment:
      BOT_TOKEN: "Bot YOUR_TOKEN"
    ports:
      - "127.0.0.1:7777:7777"
      - "127.0.0.1:9000:9000"
```

then in your bot:

```python
import discord.http
discord.http.Route.BASE = "http://127.0.0.1:7777"
```

that is the whole integration.

## priority requests

```python
await bot.http.request(
    discord.http.Route("PUT", "/guilds/{gid}/bans/{uid}", gid=gid, uid=uid),
    json={"delete_message_seconds": 0},
    headers={"X-Squall-Priority": "critical"},
)
```

`critical` skips the pre-flight bucket wait on the first attempt. `high`
waits but is preferred over `normal`. omit the header for default.

## configuration

| flag / env | default | meaning |
| --- | --- | --- |
| `-addr` / `SQUALL_ADDR` | `:7777` | API listen address |
| `-metrics-addr` / `SQUALL_METRICS_ADDR` | `:9000` | Prometheus listen address |
| `-token` / `BOT_TOKEN` | `""` | optional. if set, requests without `Authorization` use this token. otherwise every request must carry its own |
| `-timeout-ms` / `SQUALL_TIMEOUT_MS` | `30000` | per-request timeout, including any rate-limit waits |

## metrics

scrape `http://squall:9000/metrics`.

| metric | labels | description |
| --- | --- | --- |
| `squall_requests_total` | method, status, priority, client | every forwarded request |
| `squall_request_duration_seconds` | method, priority | latency including bucket waits |
| `squall_ratelimit_hits_total` | scope | 429s by `user` / `global` / `shared` |
| `squall_client_connections` | | gauge of registered token pools |

## how priority works

each bucket has a budget that resets on a fixed window. squall reads
`X-Ratelimit-Remaining` and `X-Ratelimit-Reset-After` off every response and
uses that as the source of truth.

`PriorityCritical` only skips the pre-flight wait on attempt 0. the request
fires through whatever spare HTTP/2 capacity is on the hot connection. if
Discord still hits us with a 429, squall returns it to the client; you can
retry or abort. it does not hide 429s from you.

`PriorityHigh` waits for the bucket but is preferred over `Normal` if you
ever wire an outer scheduler. inside squall today there is no scheduler;
the priority is preserved end-to-end through headers and metrics so you
can see where time is going.

## license

MIT.
