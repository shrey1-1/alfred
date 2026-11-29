// Package squall is a transparent proxy for the Discord REST API.
//
// It accepts unmodified discord.com requests, forwards them over a persistent
// HTTP/2 connection per token using a Chrome 131 uTLS fingerprint, and tracks
// rate-limit buckets so clients can fire requests without internal limiter
// logic. A priority header lets antinuke-style critical requests skip the
// pre-flight wait and dispatch immediately.
package squall

import (
	"context"
	"fmt"
	"io"
	"log"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/prometheus/client_golang/prometheus/promhttp"
)

// Options configures a Proxy.
type Options struct {
	Addr           string
	MetricsAddr    string
	RequestTimeout time.Duration
	BindAuthToken  string
	Workers        int
	Reserved       int
}

func (o Options) withDefaults() Options {
	if o.Addr == "" {
		o.Addr = ":7777"
	}
	if o.MetricsAddr == "" {
		o.MetricsAddr = ":9000"
	}
	if o.RequestTimeout == 0 {
		o.RequestTimeout = 30 * time.Second
	}
	if o.Workers <= 0 {
		o.Workers = 16
	}
	if o.Reserved <= 0 {
		o.Reserved = o.Workers / 4
		if o.Reserved < 1 {
			o.Reserved = 1
		}
	}
	if o.Reserved >= o.Workers {
		o.Reserved = o.Workers - 1
		if o.Reserved < 0 {
			o.Reserved = 0
		}
	}
	return o
}

// ResolveOptions returns opts with defaults applied. Useful for logging the
// effective configuration after New has normalized it.
func ResolveOptions(opts Options) Options {
	return opts.withDefaults()
}

// Proxy is the transparent Discord REST proxy.
type Proxy struct {
	opts        Options
	registry    *Registry
	disp        *dispatcher
	server      *http.Server
	metricsHTTP *http.Server
}

// New constructs a Proxy with the provided options.
func New(opts Options) *Proxy {
	opts = opts.withDefaults()
	reg := newRegistry()
	p := &Proxy{
		opts:     opts,
		registry: reg,
		disp:     newDispatcher(reg, opts.Workers, opts.Reserved),
	}

	mux := http.NewServeMux()
	mux.HandleFunc("/", p.handle)
	mux.HandleFunc("/healthz", p.health)
	p.server = &http.Server{
		Addr:              opts.Addr,
		Handler:           mux,
		ReadHeaderTimeout: 5 * time.Second,
		IdleTimeout:       2 * time.Minute,
	}

	mmux := http.NewServeMux()
	mmux.Handle("/metrics", promhttp.Handler())
	p.metricsHTTP = &http.Server{
		Addr:              opts.MetricsAddr,
		Handler:           mmux,
		ReadHeaderTimeout: 5 * time.Second,
	}

	return p
}

// Start binds the proxy and metrics listeners.
func (p *Proxy) Start(ctx context.Context) error {
	if p.opts.BindAuthToken != "" {
		// Pre-warm the canonical token so the first protective action does not
		// pay the dial cost.
		_ = p.registry.get(p.opts.BindAuthToken).connect()
	}
	go func() {
		if err := p.server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			fmt.Fprintf(io.Discard, "squall: api listener exited: %v\n", err)
		}
	}()
	go func() {
		if err := p.metricsHTTP.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			fmt.Fprintf(io.Discard, "squall: metrics listener exited: %v\n", err)
		}
	}()
	return nil
}

// Shutdown gracefully stops the proxy.
func (p *Proxy) Shutdown(ctx context.Context) error {
	_ = p.metricsHTTP.Shutdown(ctx)
	err := p.server.Shutdown(ctx)
	p.disp.shutdown()
	p.registry.close()
	return err
}

func (p *Proxy) health(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	_, _ = w.Write([]byte(`{"status":"ok"}`))
}

func (p *Proxy) handle(w http.ResponseWriter, r *http.Request) {
	started := time.Now()

	auth := r.Header.Get("Authorization")
	if auth == "" && p.opts.BindAuthToken != "" {
		auth = p.opts.BindAuthToken
	}
	if auth == "" {
		http.Error(w, "missing Authorization header", http.StatusUnauthorized)
		return
	}

	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 25<<20))
	if err != nil {
		http.Error(w, "request body too large or aborted", http.StatusBadRequest)
		return
	}

	priority := PriorityFromHeader(r.Header.Get(PriorityHeader))

	// Strip hop-by-hop and authorization headers; we set those ourselves.
	headers := http.Header{}
	for k, vals := range r.Header {
		lk := strings.ToLower(k)
		if hopByHop[lk] || lk == "authorization" || lk == PriorityHeader {
			continue
		}
		for _, v := range vals {
			headers.Add(lk, v)
		}
	}

	req := &request{
		Method:   r.Method,
		Path:     r.URL.RequestURI(),
		Body:     body,
		Headers:  headers,
		Priority: priority,
	}

	ctx, cancel := context.WithTimeout(r.Context(), p.opts.RequestTimeout)
	defer cancel()

	var resp *response
	if priority == PriorityCritical {
		resp, err = p.registry.execute(ctx, auth, req)
	} else {
		resp, err = p.disp.submit(ctx, auth, req)
	}
	if err != nil {
		log.Println(formatErrorLine(req.Method, req.Path, req.Priority, err, time.Since(started)))
		http.Error(w, err.Error(), http.StatusBadGateway)
		recordMetrics(req, started, "error")
		return
	}

	if resp.Status == http.StatusTooManyRequests {
		if scope := resp.Headers.Get("X-Ratelimit-Scope"); scope != "" {
			rateLimitHits.WithLabelValues(scope).Inc()
		} else {
			rateLimitHits.WithLabelValues("user").Inc()
		}
	}

	for k, vals := range resp.Headers {
		if hopByHop[strings.ToLower(k)] {
			continue
		}
		for _, v := range vals {
			w.Header().Add(k, v)
		}
	}
	w.WriteHeader(resp.Status)
	if resp.Body != nil {
		_, _ = w.Write(resp.Body)
	}

	log.Println(formatRequestLine(req.Method, req.Path, req.Priority, resp.Status, time.Since(started)))
	recordMetrics(req, started, strconv.Itoa(resp.Status))
}

func recordMetrics(req *request, started time.Time, status string) {
	priority := req.Priority.String()
	requestsTotal.WithLabelValues(req.Method, status, priority, "default").Inc()
	requestDuration.WithLabelValues(req.Method, priority).Observe(time.Since(started).Seconds())
}

var hopByHop = map[string]bool{
	"connection":          true,
	"keep-alive":          true,
	"proxy-authenticate":  true,
	"proxy-authorization": true,
	"te":                  true,
	"trailers":            true,
	"transfer-encoding":   true,
	"upgrade":             true,
}
