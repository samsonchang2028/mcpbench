package retrieval

import (
	"context"
	"time"
)

// FullContextSelector exposes every authorized schema, untruncated, in tool-ID
// order (all scores tie at zero). It uses no index, embedding or model call.
// Context overflow is an outcome for the caller, never grounds for truncation.
type FullContextSelector struct{}

func (FullContextSelector) Strategy() string { return FullContext }

func (FullContextSelector) Select(ctx context.Context, req Request) (Selection, error) {
	start := time.Now()
	if ctx.Err() != nil {
		return Selection{}, ErrBudget
	}
	candidates, denied, err := Prepare(req)
	if err != nil {
		return Selection{}, err
	}
	trace := NewTrace(FullContext, req, candidates, denied)
	scores := make([]float64, len(candidates))
	trace.ExposedIDs = append([]string{}, trace.CandidateIDs...)
	trace.Scores = append([]float64{}, scores...)
	trace.DurationUS = time.Since(start).Microseconds()
	return Selection{Tools: candidates, Scores: scores, Trace: trace}, nil
}
