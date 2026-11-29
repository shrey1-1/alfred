package squall

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"sync"
	"time"
)

const maxAttempts = 4

type Registry struct {
	mu    sync.RWMutex
	conns map[string]*tokenConn
}

func newRegistry() *Registry {
	return &Registry{conns: make(map[string]*tokenConn)}
}

func (r *Registry) get(auth string) *tokenConn {
	r.mu.RLock()
	tc, ok := r.conns[auth]
	r.mu.RUnlock()
	if ok {
		return tc
	}

	r.mu.Lock()
	defer r.mu.Unlock()
	if tc, ok = r.conns[auth]; ok {
		return tc
	}
	tc = newTokenConn(auth)
	r.conns[auth] = tc
	return tc
}

func (r *Registry) close() {
	r.mu.Lock()
	defer r.mu.Unlock()
	for _, tc := range r.conns {
		tc.close()
	}
	r.conns = nil
}

func (r *Registry) execute(ctx context.Context, auth string, req *request) (*response, error) {
	tc := r.get(auth)
	bucketKey := req.Method + " " + bucketize(req.Path)
	skipFirstWait := req.Priority == PriorityCritical

	for attempt := 0; attempt < maxAttempts; attempt++ {
		if !(attempt == 0 && skipFirstWait) {
			if err := tc.limiter.wait(ctx, bucketKey); err != nil {
				return nil, err
			}
		}

		resp, err := tc.do(ctx, req)
		if err != nil {
			if attempt < maxAttempts-1 {
				_ = tc.connect()
				continue
			}
			return nil, err
		}

		tc.limiter.ingest(bucketKey, resp.Headers)

		if resp.Status == http.StatusTooManyRequests {
			var body struct {
				RetryAfter float64 `json:"retry_after"`
			}
			_ = json.Unmarshal(resp.Body, &body)
			wait := time.Duration(body.RetryAfter*float64(time.Second)) + 75*time.Millisecond
			if wait < 100*time.Millisecond {
				wait = 100 * time.Millisecond
			}
			tc.limiter.bucketFor(bucketKey).markExhausted(time.Now().Add(wait))

			select {
			case <-ctx.Done():
				return nil, ctx.Err()
			case <-time.After(wait):
			}
			continue
		}

		// Retry transient Discord-side errors with capped exponential backoff.
		// 500 / 502 / 503 / 504 are common during traffic bursts and almost
		// always succeed on the next attempt.
		if resp.Status >= 500 && resp.Status <= 504 && attempt < maxAttempts-1 {
			wait := time.Duration(75*(1<<attempt)) * time.Millisecond
			select {
			case <-ctx.Done():
				return nil, ctx.Err()
			case <-time.After(wait):
			}
			continue
		}

		return resp, nil
	}
	return nil, fmt.Errorf("squall: %s %s exhausted %d attempts", req.Method, req.Path, maxAttempts)
}
