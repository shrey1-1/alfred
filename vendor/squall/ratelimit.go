package squall

import (
	"context"
	"net/http"
	"strconv"
	"sync"
	"time"
)

type bucket struct {
	mu       sync.Mutex
	bucket   string
	resetAt  time.Time
	tokens   int
	limit    int
	exhausted bool
}

func (b *bucket) acquire(ctx context.Context) error {
	b.mu.Lock()
	if !b.exhausted || time.Now().After(b.resetAt) {
		if b.tokens > 0 {
			b.tokens--
		}
		b.exhausted = false
		b.mu.Unlock()
		return nil
	}
	wait := time.Until(b.resetAt)
	b.mu.Unlock()

	if wait <= 0 {
		return nil
	}
	t := time.NewTimer(wait)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-t.C:
		return nil
	}
}

func (b *bucket) ingest(h http.Header) {
	resetAfter := h.Get("X-Ratelimit-Reset-After")
	remaining := h.Get("X-Ratelimit-Remaining")
	limit := h.Get("X-Ratelimit-Limit")

	b.mu.Lock()
	defer b.mu.Unlock()

	if limit != "" {
		if n, err := strconv.Atoi(limit); err == nil {
			b.limit = n
		}
	}
	if remaining != "" {
		if n, err := strconv.Atoi(remaining); err == nil {
			b.tokens = n
			b.exhausted = n == 0
		}
	}
	if resetAfter != "" {
		if f, err := strconv.ParseFloat(resetAfter, 64); err == nil {
			b.resetAt = time.Now().Add(time.Duration(f * float64(time.Second)))
		}
	}
}

func (b *bucket) markExhausted(until time.Time) {
	b.mu.Lock()
	b.exhausted = true
	b.tokens = 0
	if until.After(b.resetAt) {
		b.resetAt = until
	}
	b.mu.Unlock()
}

type rateLimiter struct {
	mu      sync.Mutex
	buckets map[string]*bucket
	global  *bucket
}

func newRateLimiter() *rateLimiter {
	return &rateLimiter{
		buckets: make(map[string]*bucket),
		global:  &bucket{bucket: "global", limit: 50, tokens: 50},
	}
}

func (r *rateLimiter) bucketFor(key string) *bucket {
	r.mu.Lock()
	defer r.mu.Unlock()
	b, ok := r.buckets[key]
	if !ok {
		b = &bucket{bucket: key, limit: 1, tokens: 1}
		r.buckets[key] = b
	}
	return b
}

func (r *rateLimiter) wait(ctx context.Context, key string) error {
	if err := r.global.acquire(ctx); err != nil {
		return err
	}
	return r.bucketFor(key).acquire(ctx)
}

func (r *rateLimiter) ingest(key string, h http.Header) {
	r.bucketFor(key).ingest(h)
	if scope := h.Get("X-Ratelimit-Scope"); scope == "global" {
		if reset := h.Get("Retry-After"); reset != "" {
			if f, err := strconv.ParseFloat(reset, 64); err == nil {
				r.global.markExhausted(time.Now().Add(time.Duration(f * float64(time.Second))))
			}
		}
	}
}
