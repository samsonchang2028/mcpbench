package index

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"reflect"
	"sort"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
)

// Load reads a serialized index and verifies it before use. An absent or
// unreadable file is retrieval.ErrMissingIndex. Bytes that are not exactly the
// canonical encoding, a body whose SHA-256 differs from index_sha256 or
// internally inconsistent statistics are ErrCorrupt (a stale index). A valid
// index built for another catalog hash, embedder identity, tokenizer, BM25
// parameters or format is retrieval.ErrStaleIndex.
func Load(path, expectedCatalogHash string, expected embed.Identity) (*Index, error) {
	lim := DefaultLimits()
	f, err := os.Open(path)
	if err != nil {
		if errors.Is(err, fs.ErrNotExist) {
			return nil, fmt.Errorf("%w: %s", retrieval.ErrMissingIndex, path)
		}
		return nil, fmt.Errorf("%w: %v", retrieval.ErrMissingIndex, err)
	}
	defer f.Close()
	raw, err := io.ReadAll(io.LimitReader(f, lim.MaxIndexBytes+1))
	if err != nil {
		return nil, fmt.Errorf("%w: %v", retrieval.ErrMissingIndex, err)
	}
	if int64(len(raw)) > lim.MaxIndexBytes {
		return nil, ErrLimit
	}
	var env envelope
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if dec.Decode(&env) != nil || dec.More() {
		return nil, ErrCorrupt
	}
	b := env.Body
	if err := checkBody(b, lim); err != nil {
		return nil, err
	}
	idx, err := fromBody(b)
	if err != nil {
		return nil, ErrCorrupt
	}
	if !bytes.Equal(idx.raw, raw) || idx.sha != env.IndexSHA256 {
		return nil, ErrCorrupt
	}
	if b.CatalogHash != expectedCatalogHash || b.Embedder != toIdentity(expected) {
		return nil, retrieval.ErrStaleIndex
	}
	return idx, nil
}

// checkBody rejects a decoded body that Build could not have produced.
func checkBody(b body, lim Limits) error {
	if (b.Format != Format || len(b.QueryVectors) != 0) && (b.Format != FormatQueries || len(b.QueryVectors) == 0) {
		return retrieval.ErrStaleIndex
	}
	if len(b.QueryVectors) > lim.MaxQueries {
		return ErrLimit
	}
	if !retrieval.KnownProtocol(b.ProtocolID) || b.Tokenizer != Tokenizer ||
		b.BM25 != (bm25Params{BMilli: BMilli, IDF: IDF, K1Milli: K1Milli}) || b.VectorEncoding != VectorEncoding {
		return retrieval.ErrStaleIndex
	}
	e := b.Embedder
	if checkIdentity(embed.Identity{ModelID: e.ModelID, Version: e.Version, Dimension: e.Dimension,
		Normalization: e.Normalization, ConfigSHA256: e.ConfigSHA256}, lim) != nil {
		return ErrCorrupt
	}
	if b.N <= 0 || b.N != len(b.Tools) || b.N > lim.MaxTools || !hexSHA.MatchString(b.CatalogHash) ||
		!hexSHA.MatchString(b.ToolsSHA256) || b.CatalogID == "" || b.CatalogVersion == "" {
		return ErrCorrupt
	}
	df, domains, total := map[string]int{}, map[string]bool{}, 0
	for i, t := range b.Tools {
		if !toolID.MatchString(t.ID) || (i > 0 && b.Tools[i-1].ID >= t.ID) || t.Domain == "" ||
			!hexSHA.MatchString(t.DocumentSHA256) || !hexSHA.MatchString(t.InputSchemaSHA256) {
			return ErrCorrupt
		}
		n := 0
		for term, c := range t.TF {
			if c <= 0 || term == "" {
				return ErrCorrupt
			}
			n += c
			df[term]++
		}
		if n != t.DocLen {
			return ErrCorrupt
		}
		total += n
		domains[t.Domain] = true
	}
	ds := make([]string, 0, len(domains))
	for d := range domains {
		ds = append(ds, d)
	}
	sort.Strings(ds)
	if total != b.TotalDocLen || total == 0 || !reflect.DeepEqual(df, b.DF) || !reflect.DeepEqual(ds, b.Domains) {
		return ErrCorrupt
	}
	return nil
}

// Write stores idx.Bytes() at path atomically (temporary file then rename).
func (idx *Index) Write(path string) error {
	tmp, err := os.CreateTemp(filepath.Dir(path), ".index-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if _, err := tmp.Write(idx.raw); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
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
