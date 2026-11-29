package squall

import "context"

type dispatcher struct {
	registry *Registry
	high     chan dispatchJob
	normal   chan dispatchJob
	low      chan dispatchJob
	close_   chan struct{}
}

type dispatchJob struct {
	ctx    context.Context
	auth   string
	req    *request
	result chan dispatchResult
}

type dispatchResult struct {
	resp *response
	err  error
}

// newDispatcher starts `workers` goroutines. `reserved` of them never pull from
// the low (bulk) lane, guaranteeing that interactive traffic (normal/high)
// always has dedicated capacity even while a flood of low-priority requests —
// e.g. antinuke mass channel deletes — is in flight.
func newDispatcher(reg *Registry, workers, reserved int) *dispatcher {
	if workers < 1 {
		workers = 1
	}
	if reserved < 0 {
		reserved = 0
	}
	if reserved > workers {
		reserved = workers
	}
	d := &dispatcher{
		registry: reg,
		high:     make(chan dispatchJob, 512),
		normal:   make(chan dispatchJob, 512),
		low:      make(chan dispatchJob, 2048),
		close_:   make(chan struct{}),
	}
	for i := 0; i < reserved; i++ {
		go d.worker(false)
	}
	for i := 0; i < workers-reserved; i++ {
		go d.worker(true)
	}
	return d
}

func (d *dispatcher) run(job dispatchJob) {
	resp, err := d.registry.execute(job.ctx, job.auth, job.req)
	job.result <- dispatchResult{resp, err}
}

// worker drains lanes strictly by priority: high, then normal, then (only when
// takeLow is set) low. The non-blocking pre-checks ensure a ready high/normal
// job is always taken before a low job.
func (d *dispatcher) worker(takeLow bool) {
	for {
		select {
		case <-d.close_:
			return
		case job := <-d.high:
			d.run(job)
			continue
		default:
		}

		select {
		case <-d.close_:
			return
		case job := <-d.high:
			d.run(job)
			continue
		case job := <-d.normal:
			d.run(job)
			continue
		default:
		}

		if takeLow {
			select {
			case <-d.close_:
				return
			case job := <-d.high:
				d.run(job)
			case job := <-d.normal:
				d.run(job)
			case job := <-d.low:
				d.run(job)
			}
		} else {
			select {
			case <-d.close_:
				return
			case job := <-d.high:
				d.run(job)
			case job := <-d.normal:
				d.run(job)
			}
		}
	}
}

func (d *dispatcher) submit(ctx context.Context, auth string, req *request) (*response, error) {
	result := make(chan dispatchResult, 1)
	job := dispatchJob{
		ctx:    ctx,
		auth:   auth,
		req:    req,
		result: result,
	}

	lane := d.normal
	switch req.Priority {
	case PriorityHigh:
		lane = d.high
	case PriorityLow:
		lane = d.low
	}

	select {
	case lane <- job:
	case <-ctx.Done():
		return nil, ctx.Err()
	}
	select {
	case r := <-result:
		return r.resp, r.err
	case <-ctx.Done():
		return nil, ctx.Err()
	}
}

func (d *dispatcher) shutdown() {
	close(d.close_)
}
