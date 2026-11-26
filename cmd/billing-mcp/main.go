// Command billing-mcp serves only the synthetic billing MCP endpoint.
package main

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"mcpbench/internal/billing"
	"mcpbench/internal/catalog/served"
	"mcpbench/internal/mcp"
	"mcpbench/internal/store"
)

func main() {
	if err := execute(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, "mcpbench: service unavailable")
		os.Exit(1)
	}
}
func execute(args []string) (returned error) {
	if len(args) == 1 && args[0] == "health" {
		client := &http.Client{Timeout: 5 * time.Second, Transport: &http.Transport{Proxy: nil}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
		response, err := client.Get("http://127.0.0.1:8080/healthz")
		if err != nil {
			return err
		}
		defer response.Body.Close()
		raw, err := io.ReadAll(io.LimitReader(response.Body, 64))
		if err != nil || response.StatusCode != 200 || string(raw) != "ready\n" {
			return fmt.Errorf("health")
		}
		return nil
	}
	scaled, err := catalogSelection(args)
	if err != nil {
		return err
	}
	source, err := mcp.ServiceSource()
	if err != nil {
		return err
	}
	traces := &mcp.TraceFiles{Config: "/run/mcpbench/trace/config.json", Output: "/run/mcpbench/events"}
	defer func() {
		if err := traces.Close(); err != nil {
			returned = err
		}
	}()
	handler, err := mcp.New(mcp.Options{Service: &billing.Service{Repo: store.New(source)}, Ready: source.Ready, Events: traces.Events, Diagnostic: func(run, attempt string, unknown bool) {
		if unknown {
			fmt.Fprintln(os.Stderr, "mcpbench: settlement_unknown", run, attempt)
		}
	}, Scaled: scaled})
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	err = source.Ready(ctx)
	cancel()
	if err != nil {
		return err
	}
	server := &http.Server{Addr: ":8080", Handler: handler, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 5 * time.Second, WriteTimeout: 6 * time.Second, IdleTimeout: 10 * time.Second, MaxHeaderBytes: 16384}
	stopped, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	done := make(chan struct{})
	go func() {
		select {
		case <-stopped.Done():
			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			server.Shutdown(ctx)
		case <-done:
		}
	}()
	err = server.ListenAndServe()
	close(done)
	if err == http.ErrServerClosed {
		return nil
	}
	return err
}

// catalogSelection is the operator's trusted catalog choice: no arguments
// serve the frozen ten tools; "--catalog-size 100|1000" adds that hash-pinned
// scaled catalog's mocked distractors, verified before listening. T049:
// "--catalog-family 2 --catalog-size 10|100|1000" serves the breadth catalog
// family (real tools with the v2 description overlay, read-only breadth mocks
// and the run-level workspace:read grant).
func catalogSelection(args []string) (*served.Catalog, error) {
	switch {
	case len(args) == 0:
		return nil, nil
	case len(args) == 2 && args[0] == "--catalog-size" && (args[1] == "100" || args[1] == "1000"):
		n := 100
		if args[1] == "1000" {
			n = 1000
		}
		return served.Load(n)
	case len(args) == 4 && args[0] == "--catalog-family" && args[1] == served.FamilyV2 && args[2] == "--catalog-size":
		for _, n := range served.SizesFamily(served.FamilyV2) {
			if args[3] == fmt.Sprint(n) {
				return served.LoadFamily(served.FamilyV2, n)
			}
		}
	}
	return nil, fmt.Errorf("arguments")
}
