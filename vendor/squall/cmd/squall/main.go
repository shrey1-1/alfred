package main

import (
	"context"
	"flag"
	"log"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/wanderer-npm/squall"
)

func main() {
	var opts squall.Options

	flag.StringVar(&opts.Addr, "addr", envOr("SQUALL_ADDR", ":7777"), "API listen address")
	flag.StringVar(&opts.MetricsAddr, "metrics-addr", envOr("SQUALL_METRICS_ADDR", ":9000"), "Prometheus listen address")
	flag.StringVar(&opts.BindAuthToken, "token", os.Getenv("BOT_TOKEN"), "single-token mode: pre-bound Authorization value (optional)")

	timeoutMs := envOrInt("SQUALL_TIMEOUT_MS", 30000)
	flag.IntVar(&timeoutMs, "timeout-ms", timeoutMs, "per-request timeout in milliseconds")
	flag.IntVar(&opts.Workers, "workers", envOrInt("SQUALL_WORKERS", 16), "concurrent workers for non-critical traffic")
	flag.IntVar(&opts.Reserved, "reserved", envOrInt("SQUALL_RESERVED", 0), "workers reserved for interactive (non-low) traffic; 0 = workers/4")
	flag.Parse()

	opts.RequestTimeout = time.Duration(timeoutMs) * time.Millisecond
	if opts.BindAuthToken != "" && !strings.HasPrefix(opts.BindAuthToken, "Bot ") &&
		!strings.HasPrefix(opts.BindAuthToken, "Bearer ") {
		opts.BindAuthToken = "Bot " + opts.BindAuthToken
	}

	p := squall.New(opts)
	resolved := squall.ResolveOptions(opts)
	if err := p.Start(context.Background()); err != nil {
		log.Fatalf("squall: start: %v", err)
	}
	log.Println(squall.FormatBootLine(resolved.Addr, resolved.MetricsAddr, resolved.Workers, resolved.Reserved))

	sig := make(chan os.Signal, 1)
	signal.Notify(sig, syscall.SIGINT, syscall.SIGTERM)
	<-sig

	log.Println("squall: draining")
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	_ = p.Shutdown(ctx)
}

func envOr(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func envOrInt(key string, fallback int) int {
	v := strings.TrimSpace(os.Getenv(key))
	if v == "" {
		return fallback
	}
	n, err := strconv.Atoi(v)
	if err != nil {
		return fallback
	}
	return n
}
