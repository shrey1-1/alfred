package squall

import (
	"bytes"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"

	"github.com/andybalholm/brotli"
	"github.com/klauspost/compress/zstd"
	utls "github.com/refraction-networking/utls"
	"golang.org/x/net/http2"
)

const (
	discordHost  = "discord.com"
	discordPort  = "443"
	botUserAgent = "DiscordBot (https://github.com/wanderer-npm/squall, 1.0)"
)

var sessionCache = utls.NewLRUClientSessionCache(64)

var h2transport = &http2.Transport{
	MaxHeaderListSize: 262144,
	MaxReadFrameSize:  1 << 18,
	ReadIdleTimeout:   15 * time.Second,
	PingTimeout:       5 * time.Second,
}

type tokenConn struct {
	auth string
	id   string

	mu  sync.Mutex
	raw net.Conn
	tls *utls.UConn
	h2  *http2.ClientConn

	limiter *rateLimiter
	stop    chan struct{}
}

func newTokenConn(auth string) *tokenConn {
	sum := sha256.Sum256([]byte(auth))
	tc := &tokenConn{
		auth:    auth,
		id:      hex.EncodeToString(sum[:6]),
		limiter: newRateLimiter(),
		stop:    make(chan struct{}),
	}
	go tc.keepalive()
	return tc
}

func (tc *tokenConn) keepalive() {
	t := time.NewTicker(10 * time.Second)
	defer t.Stop()
	for {
		select {
		case <-tc.stop:
			return
		case <-t.C:
			tc.mu.Lock()
			dead := tc.h2 == nil || !tc.h2.CanTakeNewRequest()
			tc.mu.Unlock()
			if dead {
				_ = tc.connect()
			}
		}
	}
}

func (tc *tokenConn) connect() error {
	tc.mu.Lock()
	defer tc.mu.Unlock()
	if tc.h2 != nil && tc.h2.CanTakeNewRequest() {
		return nil
	}
	return tc.dial()
}

func (tc *tokenConn) dial() error {
	tc.teardownLocked()

	d := net.Dialer{Timeout: 8 * time.Second, KeepAlive: 30 * time.Second}
	raw, err := d.Dial("tcp", net.JoinHostPort(discordHost, discordPort))
	if err != nil {
		return fmt.Errorf("dial: %w", err)
	}
	if t, ok := raw.(*net.TCPConn); ok {
		_ = t.SetNoDelay(true)
	}

	tlsConn := utls.UClient(raw, &utls.Config{
		ServerName:         discordHost,
		NextProtos:         []string{"h2", "http/1.1"},
		ClientSessionCache: sessionCache,
	}, utls.HelloChrome_131)

	if err := tlsConn.HandshakeContext(context.Background()); err != nil {
		_ = raw.Close()
		return fmt.Errorf("tls: %w", err)
	}
	if tlsConn.ConnectionState().NegotiatedProtocol != "h2" {
		_ = tlsConn.Close()
		return fmt.Errorf("alpn: server did not negotiate h2")
	}

	cc, err := h2transport.NewClientConn(tlsConn)
	if err != nil {
		_ = tlsConn.Close()
		return fmt.Errorf("h2: %w", err)
	}

	tc.raw, tc.tls, tc.h2 = raw, tlsConn, cc
	log.Println(formatDialLine(tc.id))
	return nil
}

func (tc *tokenConn) teardownLocked() {
	if tc.h2 != nil {
		_ = tc.h2.Close()
		tc.h2 = nil
	}
	if tc.tls != nil {
		_ = tc.tls.Close()
		tc.tls = nil
	}
	if tc.raw != nil {
		_ = tc.raw.Close()
		tc.raw = nil
	}
}

func (tc *tokenConn) close() {
	close(tc.stop)
	tc.mu.Lock()
	tc.teardownLocked()
	tc.mu.Unlock()
}

type request struct {
	Method   string
	Path     string
	Body     []byte
	Headers  http.Header
	Priority Priority
}

type response struct {
	Status  int
	Headers http.Header
	Body    []byte
}

func (tc *tokenConn) do(ctx context.Context, req *request) (*response, error) {
	tc.mu.Lock()
	if tc.h2 == nil || !tc.h2.CanTakeNewRequest() {
		if err := tc.dial(); err != nil {
			tc.mu.Unlock()
			return nil, err
		}
	}
	cc := tc.h2
	tc.mu.Unlock()

	u := buildURL(req.Path)
	hreq, err := http.NewRequestWithContext(ctx, req.Method, u.String(), nil)
	if err != nil {
		return nil, fmt.Errorf("build request: %w", err)
	}

	hreq.Header.Set("authorization", tc.auth)
	hreq.Header.Set("user-agent", botUserAgent)
	hreq.Header.Set("accept", "*/*")
	hreq.Header.Set("accept-encoding", "gzip, br, zstd")
	if len(req.Body) > 0 {
		hreq.Body = io.NopCloser(bytes.NewReader(req.Body))
		hreq.ContentLength = int64(len(req.Body))
		if hreq.Header.Get("content-type") == "" {
			hreq.Header.Set("content-type", "application/json")
		}
	}
	for k, vals := range req.Headers {
		for _, v := range vals {
			hreq.Header.Set(strings.ToLower(k), v)
		}
	}

	resp, err := cc.RoundTrip(hreq)
	if err != nil {
		tc.mu.Lock()
		tc.h2 = nil
		tc.mu.Unlock()
		return nil, fmt.Errorf("roundtrip: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode == http.StatusNoContent || resp.StatusCode == http.StatusNotModified {
		_, _ = io.Copy(io.Discard, resp.Body)
		hdr := resp.Header.Clone()
		hdr.Del("Content-Encoding")
		return &response{Status: resp.StatusCode, Headers: hdr, Body: nil}, nil
	}

	raw, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, fmt.Errorf("read body: %w", err)
	}
	body, decoded := decompress(resp.Header.Get("Content-Encoding"), raw)
	hdr := resp.Header
	if decoded {
		hdr = resp.Header.Clone()
		hdr.Del("Content-Encoding")
		hdr.Set("Content-Length", fmt.Sprintf("%d", len(body)))
	}
	return &response{Status: resp.StatusCode, Headers: hdr, Body: body}, nil
}

func buildURL(path string) *url.URL {
	u := &url.URL{Scheme: "https", Host: discordHost}
	rawPath := path
	if i := strings.IndexByte(path, '?'); i >= 0 {
		rawPath = path[:i]
		u.RawQuery = path[i+1:]
	}
	u.RawPath = rawPath
	if decoded, err := url.PathUnescape(rawPath); err == nil {
		u.Path = decoded
	} else {
		u.Path = rawPath
	}
	return u
}

func decompress(enc string, in []byte) (out []byte, decoded bool) {
	if len(in) == 0 {
		return in, false
	}
	switch enc {
	case "gzip":
		r, err := gzip.NewReader(bytes.NewReader(in))
		if err != nil {
			return in, false
		}
		defer r.Close()
		b, err := io.ReadAll(r)
		if err != nil {
			return in, false
		}
		return b, true
	case "br":
		b, err := io.ReadAll(brotli.NewReader(bytes.NewReader(in)))
		if err != nil {
			return in, false
		}
		return b, true
	case "zstd":
		r, err := zstd.NewReader(bytes.NewReader(in))
		if err != nil {
			return in, false
		}
		defer r.Close()
		b, err := io.ReadAll(r)
		if err != nil {
			return in, false
		}
		return b, true
	}
	return in, false
}
