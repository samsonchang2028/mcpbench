// Package served is the trusted, hash-pinned view of the scaled 100- and
// 1000-tool catalogs that the MCP server registers and the agent ranks.
//
// The snapshot, mocks and manifest files are byte-identical embedded copies of
// catalog/scaled/N.{snapshot,mocks,manifest}.json (the container build context
// excludes catalog/). Each manifest's SHA-256 is pinned below; the manifest in
// turn pins the snapshot and mocks bytes. Any mismatch fails closed. The
// ten-tool catalog is not served from here: size 10 is the frozen default path.
package served

import (
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"sync"

	"mcpbench/internal/catalog/scaled"
	"mcpbench/internal/mcp/mocktools"
	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/index"
)

// DefaultSize is the frozen ten-tool catalog, served without this package.
const DefaultSize = 10

// MaxMockResultBytes bounds every fixed mock result.
const MaxMockResultBytes = 4096

// ErrUnsupported reports a size other than 100 or 1000.
var ErrUnsupported = errors.New("served: unsupported catalog size")

// ErrIntegrity reports embedded bytes that do not match their pinned hashes or
// are internally inconsistent.
var ErrIntegrity = errors.New("served: catalog integrity check failed")

// pinnedManifestSHA256 is the SHA-256 of the committed catalog/scaled/N.manifest.json.
var pinnedManifestSHA256 = map[int]string{
	100:  "628f85a3bf58bf13477d378f7b4b39a746b6f139354421c65931d51fd2741080",
	1000: "6f0f76f6e76f59dab67fccec092c30a71ac3e3936ccf70c8280b5be2fdea3d12",
}

var (
	//go:embed 100.manifest.json
	manifest100 []byte
	//go:embed 100.snapshot.json
	snapshot100 []byte
	//go:embed 100.mocks.json
	mocks100 []byte
	//go:embed 1000.manifest.json
	manifest1000 []byte
	//go:embed 1000.snapshot.json
	snapshot1000 []byte
	//go:embed 1000.mocks.json
	mocks1000 []byte
)

// Files returns the embedded manifest, snapshot and mocks bytes of size n.
func Files(n int) (manifest, snapshot, mocks []byte, err error) {
	switch n {
	case 100:
		return manifest100, snapshot100, mocks100, nil
	case 1000:
		return manifest1000, snapshot1000, mocks1000, nil
	}
	return nil, nil, nil, ErrUnsupported
}

// Sizes are the scaled sizes this package serves.
func Sizes() []int { return []int{100, 1000} }

// Catalog is one verified scaled catalog.
type Catalog struct {
	Size int
	// ID and SHA256 are the snapshot catalog_id and catalog_sha256: the request
	// catalog_id/catalog_hash and the catalog identity indexes bind.
	ID, SHA256     string
	ManifestSHA256 string
	SnapshotSHA256 string
	MocksSHA256    string
	// Catalog is the parsed snapshot (canonical input schemas).
	Catalog retrieval.Catalog
	// Real is the set of the ten real tool IDs; every other tool is mocked.
	Real  map[string]bool
	Mocks *mocktools.Registry
	byID  map[string]int
}

// Tool returns the snapshot tool with id.
func (c *Catalog) Tool(id string) (retrieval.Tool, bool) {
	i, ok := c.byID[id]
	if !ok {
		return retrieval.Tool{}, false
	}
	return c.Catalog.Tools[i], true
}

type manifest struct {
	CatalogID          string `json:"catalog_id"`
	CatalogSHA256      string `json:"catalog_sha256"`
	GeneratedToolCount int    `json:"generated_tool_count"`
	Kind               string `json:"kind"`
	MocksSHA256        string `json:"mocks_sha256"`
	RealSubsetSHA256   string `json:"real_subset_sha256"`
	RealToolCount      int    `json:"real_tool_count"`
	Size               int    `json:"size"`
	SnapshotSHA256     string `json:"snapshot_sha256"`
}

var (
	mu    sync.Mutex
	cache = map[int]*Catalog{}
)

// Load verifies and returns the embedded catalog of size n (100 or 1000).
func Load(n int) (*Catalog, error) {
	mu.Lock()
	defer mu.Unlock()
	if c, ok := cache[n]; ok {
		return c, nil
	}
	m, s, k, err := Files(n)
	if err != nil {
		return nil, err
	}
	c, err := Verify(n, m, s, k)
	if err != nil {
		return nil, err
	}
	cache[n] = c
	return c, nil
}

// Verify checks manifest against the pinned hash for size n, the snapshot and
// mocks against the manifest, and their mutual consistency.
func Verify(n int, manifestRaw, snapshotRaw, mocksRaw []byte) (*Catalog, error) {
	pinned, ok := pinnedManifestSHA256[n]
	if !ok {
		return nil, ErrUnsupported
	}
	fail := func(what string) (*Catalog, error) { return nil, fmt.Errorf("%w: size %d: %s", ErrIntegrity, n, what) }
	if sum(manifestRaw) != pinned {
		return fail("manifest hash")
	}
	var m manifest
	if json.Unmarshal(manifestRaw, &m) != nil || m.Kind != scaled.ManifestKind || m.Size != n ||
		m.RealToolCount != scaled.RealCount || m.GeneratedToolCount != n-scaled.RealCount {
		return fail("manifest fields")
	}
	if sum(snapshotRaw) != m.SnapshotSHA256 {
		return fail("snapshot hash")
	}
	if sum(mocksRaw) != m.MocksSHA256 {
		return fail("mocks hash")
	}
	snap, cat, err := index.ParseSnapshot(snapshotRaw, index.DefaultLimits())
	if err != nil || snap.CatalogSHA256 != m.CatalogSHA256 || snap.CatalogID != m.CatalogID || len(cat.Tools) != n {
		return fail("snapshot")
	}
	mf, err := mocktools.Parse(mocksRaw)
	if err != nil || mf.CatalogSHA256 != m.CatalogSHA256 || mf.CatalogID != m.CatalogID || len(mf.Tools) != n-scaled.RealCount {
		return fail("mocks")
	}
	mocked := map[string]bool{}
	for _, t := range mf.Tools {
		if len(t.Result) > MaxMockResultBytes {
			return fail("mock result bound")
		}
		mocked[t.ID] = true
	}
	real := map[string]bool{}
	var realTools []index.SnapshotTool
	for _, t := range snap.Tools {
		if !mocked[t.ID] {
			real[t.ID] = true
			realTools = append(realTools, t)
		}
	}
	if len(real) != scaled.RealCount || scaled.ToolsSHA256(realTools) != m.RealSubsetSHA256 {
		return fail("real subset")
	}
	reg, err := mocktools.New(mf, scaled.MockTools(cat), real)
	if err != nil {
		return fail("mock registry")
	}
	byID := map[string]int{}
	for i, t := range cat.Tools {
		byID[t.ID] = i
	}
	return &Catalog{Size: n, ID: m.CatalogID, SHA256: m.CatalogSHA256, ManifestSHA256: pinned,
		SnapshotSHA256: m.SnapshotSHA256, MocksSHA256: m.MocksSHA256, Catalog: cat, Real: real, Mocks: reg, byID: byID}, nil
}

func sum(b []byte) string {
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:])
}
