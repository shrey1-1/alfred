package squall

import "strings"

type Priority uint8

const (
	PriorityLow Priority = iota
	PriorityNormal
	PriorityHigh
	PriorityCritical
)

const PriorityHeader = "X-Squall-Priority"

func PriorityFromHeader(v string) Priority {
	switch strings.ToLower(strings.TrimSpace(v)) {
	case "critical":
		return PriorityCritical
	case "high":
		return PriorityHigh
	case "low", "bulk":
		return PriorityLow
	default:
		return PriorityNormal
	}
}

func (p Priority) String() string {
	switch p {
	case PriorityCritical:
		return "critical"
	case PriorityHigh:
		return "high"
	case PriorityLow:
		return "low"
	default:
		return "normal"
	}
}
