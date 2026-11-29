package squall

import (
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promauto"
)

var (
	requestsTotal = promauto.NewCounterVec(prometheus.CounterOpts{
		Namespace: "squall",
		Name:      "requests_total",
		Help:      "Total HTTP requests forwarded to Discord, by method, status, and priority.",
	}, []string{"method", "status", "priority", "client"})

	requestDuration = promauto.NewHistogramVec(prometheus.HistogramOpts{
		Namespace: "squall",
		Name:      "request_duration_seconds",
		Help:      "Wall-clock duration of forwarded requests, including rate-limit waits.",
		Buckets:   []float64{0.025, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2, 6.4, 12.8},
	}, []string{"method", "priority"})

	rateLimitHits = promauto.NewCounterVec(prometheus.CounterOpts{
		Namespace: "squall",
		Name:      "ratelimit_hits_total",
		Help:      "429 responses returned by Discord, by scope.",
	}, []string{"scope"})

	openConns = promauto.NewGaugeVec(prometheus.GaugeOpts{
		Namespace: "squall",
		Name:      "client_connections",
		Help:      "Number of registered token connections.",
	}, []string{})
)
