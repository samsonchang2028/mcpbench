// Command catalog-gen generates and verifies the T033 scaled catalogs
// (internal/catalog/scaled). It is offline: no network, database, model or
// container. Indexes use only the lexical development embedder and are never
// semantic findings.
//
//	catalog-gen generate --real catalog/v1/ten-tool.snapshot.json --out-dir catalog/scaled \
//	    [--seed 20261120] [--sizes 10,100,1000] [--skip-index-over BYTES]
//	catalog-gen verify --real catalog/v1/ten-tool.snapshot.json --dir catalog/scaled \
//	    [--seed 20261120] [--sizes 10,100,1000]
//	catalog-gen generate|verify --version 2 --real catalog/v1/ten-tool.snapshot.json \
//	    --out-dir|--dir catalog/scaled-v2 [--seed 20261125]
//
// --version selects the generator: "1" (default; T033 catalog/scaled, seed
// 20261120) or "2" (T049 breadth family catalog/scaled-v2, seed 20261125).
//
// generate writes N.snapshot.json, N.mocks.json, N.dev-index.json and
// N.manifest.json per size and prints byte sizes and the full-context tools
// array size per principal. An index larger than --skip-index-over is not
// written (its manifest still records index_sha256 and the build command).
// verify regenerates in memory and requires byte equality with every file
// present; a missing index is accepted only when its manifest exists.
package main

import (
	"bytes"
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"mcpbench/internal/catalog/scaled"
)

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

var errUsage = errors.New("usage: catalog-gen generate|verify [flags]")

// Principals of the trusted run mapping (protocol prefilter grants).
var principals = []struct {
	name   string
	grants []string
}{
	{"billing-reader", []string{scaled.PermRead}},
	{"billing-drafter", []string{scaled.PermRead, scaled.PermDraft}},
}

// HostedInputBytes is the hosted preflight bound: len(request)+512 > 7168 overflows.
const HostedInputBytes = 7168 - 512

func run(args []string, stdout, stderr io.Writer) int {
	if len(args) == 0 {
		fmt.Fprintln(stderr, errUsage)
		return 2
	}
	var err error
	switch args[0] {
	case "generate":
		err = cmd(args[1:], stdout, false)
	case "verify":
		err = cmd(args[1:], stdout, true)
	default:
		err = errUsage
	}
	if errors.Is(err, errUsage) || errors.Is(err, flag.ErrHelp) {
		fmt.Fprintln(stderr, err)
		return 2
	}
	if err != nil {
		fmt.Fprintf(stderr, "catalog-gen: %v\n", err)
		return 1
	}
	return 0
}

func cmd(args []string, stdout io.Writer, verify bool) error {
	fs := flag.NewFlagSet("catalog-gen", flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	realPath := fs.String("real", "", "real ten-tool snapshot (catalog/v1/ten-tool.snapshot.json)")
	dirName := "out-dir"
	if verify {
		dirName = "dir"
	}
	dir := fs.String(dirName, "", "scaled catalog directory (catalog/scaled)")
	version := fs.String("version", scaled.GeneratorVersion, "generator version: 1 (catalog/scaled) or 2 (catalog/scaled-v2)")
	seed := fs.Uint64("seed", 0, "generation seed (default: the version's frozen seed)")
	sizes := fs.String("sizes", "10,100,1000", "comma-separated catalog sizes")
	skip := fs.Int64("skip-index-over", 5<<20, "generate: do not write an index larger than this many bytes")
	if err := fs.Parse(args); err != nil {
		return fmt.Errorf("%w: %v", errUsage, err)
	}
	if fs.NArg() != 0 || *realPath == "" || *dir == "" {
		return fmt.Errorf("%w: --real and --%s are required", errUsage, dirName)
	}
	gen, grants := scaled.Generate, principals
	switch *version {
	case scaled.GeneratorVersion:
		if *seed == 0 {
			*seed = scaled.DefaultSeed
		}
	case scaled.GeneratorVersionV2:
		if *seed == 0 {
			*seed = scaled.DefaultSeedV2
		}
		gen, grants = scaled.GenerateV2, nil
		for _, p := range scaled.PrincipalsV2() {
			grants = append(grants, struct {
				name   string
				grants []string
			}{p.Name, p.Grants})
		}
	default:
		return fmt.Errorf("%w: --version %q (1 or 2)", errUsage, *version)
	}
	var ns []int
	for _, f := range strings.Split(*sizes, ",") {
		n, err := strconv.Atoi(strings.TrimSpace(f))
		if err != nil {
			return fmt.Errorf("%w: size %q", errUsage, f)
		}
		ns = append(ns, n)
	}
	realRaw, err := os.ReadFile(*realPath)
	if err != nil {
		return err
	}
	label := filepath.ToSlash(filepath.Clean(*dir))
	for _, n := range ns {
		out, err := gen(context.Background(), realRaw, filepath.ToSlash(filepath.Clean(*realPath)), label, *seed, n)
		if err != nil {
			return err
		}
		sp, mp, ip, fp := scaled.Paths(label, n)
		files := []struct {
			path     string
			data     []byte
			optional bool
		}{{sp, out.Snapshot, false}, {mp, out.Mocks, false}, {ip, out.Index, true}, {fp, out.Manifest, false}}
		for _, f := range files {
			if verify {
				got, err := os.ReadFile(f.path)
				if errors.Is(err, os.ErrNotExist) && f.optional {
					fmt.Fprintf(stdout, "verify %s: absent (rebuild with the manifest build_command)\n", f.path)
					continue
				}
				if err != nil {
					return err
				}
				if !bytes.Equal(got, f.data) {
					return fmt.Errorf("%s differs from regenerated bytes", f.path)
				}
				continue
			}
			if f.optional && int64(len(f.data)) > *skip {
				fmt.Fprintf(stdout, "skip %s: %d bytes over --skip-index-over\n", f.path, len(f.data))
				continue
			}
			if err := writeAtomic(f.path, f.data); err != nil {
				return err
			}
		}
		fmt.Fprintf(stdout, "size=%d snapshot_bytes=%d mocks_bytes=%d index_bytes=%d manifest_bytes=%d catalog_sha256=%s\n",
			n, len(out.Snapshot), len(out.Mocks), len(out.Index), len(out.Manifest), out.Catalog.Hash)
		for _, p := range grants {
			b, t := scaled.FullContextBytes(out.Catalog, p.grants)
			fmt.Fprintf(stdout, "  full_context principal=%s tools=%d tools_array_bytes=%d hosted_input_budget_bytes=%d over=%t\n",
				p.name, t, b, HostedInputBytes, b > HostedInputBytes)
		}
	}
	if verify {
		fmt.Fprintln(stdout, "OK")
	}
	return nil
}

func writeAtomic(path string, b []byte) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(path), ".catalog-gen-*")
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
