package squall

import (
	"fmt"
	"os"
	"time"
)

const (
	ansiReset   = "\x1b[0m"
	ansiBold    = "\x1b[1m"
	ansiDim     = "\x1b[2m"
	ansiRed     = "\x1b[31m"
	ansiGreen   = "\x1b[32m"
	ansiYellow  = "\x1b[33m"
	ansiBlue    = "\x1b[34m"
	ansiMagenta = "\x1b[35m"
	ansiCyan    = "\x1b[36m"
	ansiGray    = "\x1b[90m"
)

var colorEnabled = func() bool {
	if _, ok := os.LookupEnv("NO_COLOR"); ok {
		return false
	}
	if _, ok := os.LookupEnv("FORCE_COLOR"); ok {
		return true
	}
	return isTerminal(os.Stderr.Fd())
}()

func paint(color, s string) string {
	if !colorEnabled {
		return s
	}
	return color + s + ansiReset
}

func methodColor(method string) string {
	switch method {
	case "GET":
		return ansiGreen
	case "POST":
		return ansiBlue
	case "PUT":
		return ansiYellow
	case "PATCH":
		return ansiMagenta
	case "DELETE":
		return ansiRed
	}
	return ansiGray
}

func statusColor(status int) string {
	switch {
	case status >= 200 && status < 300:
		return ansiGreen
	case status >= 300 && status < 400:
		return ansiBlue
	case status == 429:
		return ansiMagenta
	case status >= 400 && status < 500:
		return ansiYellow
	case status >= 500:
		return ansiRed
	}
	return ansiGray
}

func priorityColor(p Priority) string {
	switch p {
	case PriorityCritical:
		return ansiRed + ansiBold
	case PriorityHigh:
		return ansiYellow
	}
	return ansiGray
}

func elapsedColor(d time.Duration) string {
	switch {
	case d < 100*time.Millisecond:
		return ansiGreen
	case d < 500*time.Millisecond:
		return ansiYellow
	case d < 2*time.Second:
		return ansiMagenta
	}
	return ansiRed
}

func formatRequestLine(method, path string, p Priority, status int, elapsed time.Duration) string {
	return fmt.Sprintf(
		"%s %s %s %s %s",
		paint(methodColor(method), pad(method, 6)),
		paint(ansiCyan, path),
		paint(priorityColor(p), p.String()),
		paint(statusColor(status), fmt.Sprintf("%d", status)),
		paint(elapsedColor(elapsed), elapsed.String()),
	)
}

func formatErrorLine(method, path string, p Priority, err error, elapsed time.Duration) string {
	return fmt.Sprintf(
		"%s %s %s %s %s",
		paint(methodColor(method), pad(method, 6)),
		paint(ansiCyan, path),
		paint(priorityColor(p), p.String()),
		paint(ansiRed+ansiBold, "ERR "+err.Error()),
		paint(elapsedColor(elapsed), elapsed.String()),
	)
}

func formatDialLine(tokenID string) string {
	return fmt.Sprintf(
		"%s %s %s",
		paint(ansiCyan+ansiBold, "dial"),
		paint(ansiGreen, "discord.com"),
		paint(ansiDim, "token="+tokenID),
	)
}

func FormatBootLine(addr, metricsAddr string, workers, reserved int) string {
	return fmt.Sprintf(
		"%s api=%s metrics=%s workers=%d reserved=%d",
		paint(ansiCyan+ansiBold, "squall up"),
		paint(ansiGreen, addr),
		paint(ansiGreen, metricsAddr),
		workers,
		reserved,
	)
}

func pad(s string, w int) string {
	if len(s) >= w {
		return s
	}
	return s + spaces[:w-len(s)]
}

const spaces = "          "
