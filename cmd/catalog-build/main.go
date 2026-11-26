// Command catalog-build freezes catalog snapshots and builds/verifies their
// in-process retrieval indexes (T028). It is offline: no network, database,
// model or container. Embedders: the frozen lexical development embedder "dev"
// (not semantic findings) and "prod", a lookup over vectors precomputed by
// tools/embedder from embed-inputs output (see prod.go); Go never runs a model.
//
//	catalog-build snapshot --contract-catalog contracts/v1/catalog.json \
//	    --contract-schema contracts/v1/schema.json --out catalog/v1/ten-tool.snapshot.json
//	catalog-build build --catalog catalog/v1/ten-tool.snapshot.json --embedder dev \
//	    --out catalog/v1/ten-tool.dev-index.json --manifest catalog/v1/ten-tool.dev-index.manifest.json
//	catalog-build verify --index catalog/v1/ten-tool.dev-index.json \
//	    --catalog catalog/v1/ten-tool.snapshot.json --embedder dev \
//	    --manifest catalog/v1/ten-tool.dev-index.manifest.json
//
// Limits (--max-tools, --max-schema-bytes, --max-dims) may only be lowered
// below index.DefaultLimits; inputs over a limit fail.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"time"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
)

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

var errUsage = errors.New("usage: catalog-build snapshot|build|verify|embed-inputs [flags]")

func run(args []string, stdout, stderr io.Writer) int {
	if len(args) == 0 {
		fmt.Fprintln(stderr, errUsage)
		return 2
	}
	var err error
	switch args[0] {
	case "snapshot":
		err = cmdSnapshot(args[1:], stdout)
	case "build":
		err = cmdBuild(args[1:], stdout, stderr)
	case "verify":
		err = cmdVerify(args[1:], stdout, stderr)
	case "embed-inputs":
		err = cmdEmbedInputs(args[1:], stdout, stderr)
	default:
		err = errUsage
	}
	if errors.Is(err, errUsage) || errors.Is(err, flag.ErrHelp) {
		fmt.Fprintln(stderr, err)
		return 2
	}
	if err != nil {
		fmt.Fprintf(stderr, "catalog-build: %v (failure_code=%s)\n", err, retrieval.FailureCode(err))
		return 1
	}
	return 0
}

type limitFlags struct{ tools, schema, dims int }

func addLimits(fs *flag.FlagSet) *limitFlags {
	d, l := index.DefaultLimits(), &limitFlags{}
	fs.IntVar(&l.tools, "max-tools", d.MaxTools, "maximum tools (may only be lowered)")
	fs.IntVar(&l.schema, "max-schema-bytes", d.MaxSchemaBytes, "maximum bytes per input schema (may only be lowered)")
	fs.IntVar(&l.dims, "max-dims", d.MaxDims, "maximum vector dimension (may only be lowered)")
	return l
}

func (l *limitFlags) limits() (index.Limits, error) {
	d := index.DefaultLimits()
	if l.tools <= 0 || l.tools > d.MaxTools || l.schema <= 0 || l.schema > d.MaxSchemaBytes || l.dims <= 0 || l.dims > d.MaxDims {
		return index.Limits{}, fmt.Errorf("%w: limits must be positive and at most the defaults", errUsage)
	}
	return index.Limits{MaxTools: l.tools, MaxSchemaBytes: l.schema, MaxDims: l.dims, MaxIndexBytes: d.MaxIndexBytes}, nil
}

func parse(fs *flag.FlagSet, args []string, required ...string) error {
	fs.SetOutput(io.Discard)
	if err := fs.Parse(args); err != nil {
		return fmt.Errorf("%w: %v", errUsage, err)
	}
	if fs.NArg() != 0 {
		return fmt.Errorf("%w: unexpected argument %q", errUsage, fs.Arg(0))
	}
	for _, name := range required {
		if fs.Lookup(name).Value.String() == "" {
			return fmt.Errorf("%w: --%s is required", errUsage, name)
		}
	}
	return nil
}

// prodFlags select the production lookup embedder's inputs.
type prodFlags struct{ vectors, tasks *string }

func addProd(fs *flag.FlagSet) prodFlags {
	heldOutFlag(fs)
	return prodFlags{fs.String("vectors", "", "precomputed vectors file (required with --embedder prod)"),
		fs.String("tasks", defaultTasks, "comma-separated task file globs for --embedder prod (development split only)")}
}

func embedderIdentity(name string, p prodFlags) (embed.Identity, error) {
	switch {
	case name == "dev" && *p.vectors == "":
		return embed.Dev{}.Identity(), nil
	case name == "prod" && *p.vectors != "":
		return embed.Production(), nil
	case name == "prod":
		return embed.Identity{}, fmt.Errorf("%w: --embedder prod requires --vectors", errUsage)
	case name == "dev":
		return embed.Identity{}, fmt.Errorf("%w: --vectors is only valid with --embedder prod", errUsage)
	}
	return embed.Identity{}, fmt.Errorf("%w: embedder %q unavailable (\"dev\" or \"prod\" with --vectors)", errUsage, name)
}

// makeIndex builds the index for the named embedder; info is nil for dev.
func makeIndex(name string, p prodFlags, snapRaw []byte, c retrieval.Catalog, lim index.Limits, warn io.Writer) (*index.Index, *prodInfo, error) {
	if name == "prod" {
		return buildProd(snapRaw, c, *p.vectors, *p.tasks, lim, warn)
	}
	idx, err := index.BuildFor(context.Background(), protocolID, c, embed.Dev{}, lim)
	return idx, nil, err
}

func readSnapshot(path string, lim index.Limits) ([]byte, index.Snapshot, retrieval.Catalog, error) {
	raw, err := readLimited(path, int64(lim.MaxTools)*int64(4*lim.MaxSchemaBytes+4096))
	if err != nil {
		return nil, index.Snapshot{}, retrieval.Catalog{}, err
	}
	s, c, err := index.ParseSnapshot(raw, lim)
	if err != nil {
		return nil, index.Snapshot{}, retrieval.Catalog{}, fmt.Errorf("snapshot %s: %w", path, err)
	}
	return raw, s, c, nil
}

func readLimited(path string, max int64) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	b, err := io.ReadAll(io.LimitReader(f, max+1))
	if err != nil {
		return nil, err
	}
	if int64(len(b)) > max {
		return nil, fmt.Errorf("%s: %w", path, index.ErrLimit)
	}
	return b, nil
}

func cmdSnapshot(args []string, stdout io.Writer) error {
	fs := flag.NewFlagSet("snapshot", flag.ContinueOnError)
	cat := fs.String("contract-catalog", "", "contract catalog JSON (contracts/v1/catalog.json)")
	sch := fs.String("contract-schema", "", "contract schema JSON holding $defs (contracts/v1/schema.json)")
	out := fs.String("out", "", "snapshot output path")
	lf := addLimits(fs)
	if err := parse(fs, args, "contract-catalog", "contract-schema", "out"); err != nil {
		return err
	}
	lim, err := lf.limits()
	if err != nil {
		return err
	}
	catRaw, err := readLimited(*cat, 16<<20)
	if err != nil {
		return err
	}
	schRaw, err := readLimited(*sch, 16<<20)
	if err != nil {
		return err
	}
	s, err := snapshotFromContracts(catRaw, schRaw, *cat, *sch)
	if err != nil {
		return err
	}
	raw, err := index.EncodeSnapshot(s)
	if err != nil {
		return err
	}
	if _, _, err := index.ParseSnapshot(raw, lim); err != nil {
		return err
	}
	if err := writeAtomic(*out, raw); err != nil {
		return err
	}
	fmt.Fprintf(stdout, "snapshot %s sha256=%s tools=%d\n", *out, sum(raw), len(s.Tools))
	return nil
}

func cmdBuild(args []string, stdout, stderr io.Writer) error {
	fs := flag.NewFlagSet("build", flag.ContinueOnError)
	cat := fs.String("catalog", "", "catalog snapshot path")
	emb := fs.String("embedder", "", "embedder (dev|prod)")
	out := fs.String("out", "", "index output path")
	man := fs.String("manifest", "", "optional index manifest output path")
	pf := addProd(fs)
	lf := addLimits(fs)
	if err := parse(fs, args, "catalog", "embedder", "out"); err != nil {
		return err
	}
	lim, err := lf.limits()
	if err != nil {
		return err
	}
	id, err := embedderIdentity(*emb, pf)
	if err != nil {
		return err
	}
	snapRaw, snap, c, err := readSnapshot(*cat, lim)
	if err != nil {
		return err
	}
	start := time.Now()
	idx, info, err := makeIndex(*emb, pf, snapRaw, c, lim, stderr)
	if err != nil {
		return err
	}
	elapsed := time.Since(start)
	if err := writeAtomic(*out, idx.Bytes()); err != nil {
		return err
	}
	if *man != "" {
		m, err := manifestBytes(manifestFor(snap, snapRaw, *cat, *out, idx, lim, info))
		if err != nil {
			return err
		}
		if err := writeAtomic(*man, m); err != nil {
			return err
		}
	}
	// Build time is reported separately (protocol budgets.reported_separately)
	// and kept out of the deterministic artifacts. Memory is not measured here.
	fmt.Fprintf(stderr, "index_build_us=%d (informational; memory after fresh admission UNRUN)\n", elapsed.Microseconds())
	fmt.Fprintf(stdout, "index %s sha256=%s bytes=%d tools=%d embedder=%s config_sha256=%s\n", *out, idx.SHA256(),
		len(idx.Bytes()), len(idx.ToolIDs()), id.ModelID, id.ConfigSHA256)
	if info != nil {
		fmt.Fprintf(stdout, "format=%s queries=%d vectors_sha256=%s inputs_sha256=%s held_out_included=%t\n",
			idx.Format(), len(info.queries), info.vectorsSHA, info.inputsSHA, heldOutIncluded())
	}
	return nil
}

func cmdVerify(args []string, stdout, stderr io.Writer) error {
	fs := flag.NewFlagSet("verify", flag.ContinueOnError)
	ip := fs.String("index", "", "index path")
	cat := fs.String("catalog", "", "catalog snapshot path")
	emb := fs.String("embedder", "dev", "embedder (dev|prod)")
	man := fs.String("manifest", "", "optional index manifest to check")
	pf := addProd(fs)
	lf := addLimits(fs)
	if err := parse(fs, args, "index", "catalog"); err != nil {
		return err
	}
	lim, err := lf.limits()
	if err != nil {
		return err
	}
	id, err := embedderIdentity(*emb, pf)
	if err != nil {
		return err
	}
	snapRaw, snap, c, err := readSnapshot(*cat, lim)
	if err != nil {
		return err
	}
	idx, err := index.Load(*ip, c.Hash, id)
	if err != nil {
		return err
	}
	if err := idx.Check(c, id); err != nil {
		return err
	}
	if *emb == "prod" {
		if _, err := idx.QueryEmbedder(); err != nil {
			return err
		}
	}
	again, info, err := makeIndex(*emb, pf, snapRaw, c, lim, stderr)
	if err != nil {
		return err
	}
	if !bytes.Equal(again.Bytes(), idx.Bytes()) {
		return fmt.Errorf("%w: rebuild differs from stored index", retrieval.ErrStaleIndex)
	}
	if *man != "" {
		raw, err := readLimited(*man, 1<<20)
		if err != nil {
			return err
		}
		var m manifest
		dec := json.NewDecoder(bytes.NewReader(raw))
		dec.DisallowUnknownFields()
		if err := dec.Decode(&m); err != nil {
			return fmt.Errorf("%w: manifest: %v", index.ErrCorrupt, err)
		}
		if info != nil {
			info.vectorsFile = m.VectorsFile
		}
		want, err := manifestBytes(manifestFor(snap, snapRaw, m.SnapshotFile, m.IndexFile, idx, lim, info))
		if err != nil {
			return err
		}
		if !bytes.Equal(want, raw) {
			return fmt.Errorf("%w: manifest does not match index/snapshot", retrieval.ErrStaleIndex)
		}
	}
	fmt.Fprintf(stdout, "OK index %s sha256=%s catalog_sha256=%s tools_sha256=%s embedder_config_sha256=%s\n",
		*ip, idx.SHA256(), idx.CatalogHash(), idx.ToolsSHA256(), idx.Embedder().ConfigSHA256)
	return nil
}

func writeAtomic(path string, b []byte) error {
	tmp, err := os.CreateTemp(filepath.Dir(path), ".catalog-build-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if _, err := tmp.Write(b); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Chmod(tmp.Name(), 0o644); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), path)
}

func sum(b []byte) string {
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:])
}
