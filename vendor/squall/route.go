package squall

import "strings"

// bucketize collapses a Discord API path into a stable key for rate-limit
// tracking. Snowflake IDs are replaced with {id}; the major-parameter routes
// (guilds, channels, webhooks) keep their first ID intact so each major target
// gets its own bucket as Discord intends.
func bucketize(path string) string {
	if path == "" {
		return path
	}
	if i := strings.IndexByte(path, '?'); i >= 0 {
		path = path[:i]
	}

	parts := strings.Split(strings.TrimPrefix(path, "/"), "/")
	keepFirstID := false
	switch findMajor(parts) {
	case "guilds", "channels", "webhooks":
		keepFirstID = true
	}

	var b strings.Builder
	seenID := false
	for _, seg := range parts {
		b.WriteByte('/')
		if isSnowflake(seg) {
			if keepFirstID && !seenID {
				b.WriteString(seg)
				seenID = true
			} else {
				b.WriteString("{id}")
			}
		} else {
			b.WriteString(seg)
		}
	}
	return b.String()
}

func findMajor(parts []string) string {
	for _, p := range parts {
		switch p {
		case "guilds", "channels", "webhooks":
			return p
		}
	}
	return ""
}

func isSnowflake(s string) bool {
	if len(s) < 15 || len(s) > 21 {
		return false
	}
	for i := 0; i < len(s); i++ {
		if s[i] < '0' || s[i] > '9' {
			return false
		}
	}
	return true
}
