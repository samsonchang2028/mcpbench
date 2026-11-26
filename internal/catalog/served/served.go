// Package served is the trusted, hash-pinned view of the scaled 100- and
// 1000-tool catalogs that the MCP server registers and the agent ranks.
//
// The snapshot, mocks and manifest files are byte-identical embedded copies of
// catalog/scaled/N.{snapshot,mocks,manifest}.json (the container build context
// excludes catalog/). Each manifest's SHA-256 is pinned below; the manifest in
// turn pins the snapshot and mocks bytes. Any mismatch fails closed. The
// ten-tool catalog is not served from here: size 10 is the frozen default path.
//
// T049 adds catalog family "2" (generator v2 breadth catalogs): embedded
// copies of catalog/scaled-v2/N.{snapshot,mocks,manifest}.json under v2/,
// pinned the same way and loaded only through LoadFamily(FamilyV2, n). Load,
// Files and Verify keep serving family "1" (catalog/scaled) unchanged. Size 10
// is its own catalog in family 2 (billing-breadth-10, real-tool description overlay).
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

// Catalog families: "1" is catalog/scaled (T033), "2" catalog/scaled-v2 (T049).
const (
	FamilyV1 = scaled.GeneratorVersion
	FamilyV2 = scaled.GeneratorVersionV2
)

// pinnedManifestSHA256V2 is the SHA-256 of the committed catalog/scaled-v2/N.manifest.json.
var pinnedManifestSHA256V2 = map[int]string{
	10:   "18f9e0cae65854db42dd46a4c9b177f31265388836af916900bcc8898d745aa4",
	100:  "ddc1369b84b7ce5d1e3eeff31a3b6ee6a63643e0b0133bf052e043b51b6aab22",
	1000: "3b1c39ccda55ce656de48a1faa56570df27ff9de75d8f92b0603590fc32bc0be",
}

var (
	//go:embed v2/10.manifest.json
	manifestV210 []byte
	//go:embed v2/10.snapshot.json
	snapshotV210 []byte
	//go:embed v2/10.mocks.json
	mocksV210 []byte
	//go:embed v2/100.manifest.json
	manifestV2100 []byte
	//go:embed v2/100.snapshot.json
	snapshotV2100 []byte
	//go:embed v2/100.mocks.json
	mocksV2100 []byte
	//go:embed v2/1000.manifest.json
	manifestV21000 []byte
	//go:embed v2/1000.snapshot.json
	snapshotV21000 []byte
	//go:embed v2/1000.mocks.json
	mocksV21000 []byte
)

// Families are the served catalog families.
func Families() []string { return []string{FamilyV1, FamilyV2} }

// FilesFamily returns the embedded manifest, snapshot and mocks bytes of size n in family.
func FilesFamily(family string, n int) (manifest, snapshot, mocks []byte, err error) {
	switch {
	case family == FamilyV1:
		return Files(n)
	case family == FamilyV2 && n == 10:
		return manifestV210, snapshotV210, mocksV210, nil
	case family == FamilyV2 && n == 100:
		return manifestV2100, snapshotV2100, mocksV2100, nil
	case family == FamilyV2 && n == 1000:
		return manifestV21000, snapshotV21000, mocksV21000, nil
	}
	return nil, nil, nil, ErrUnsupported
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

// Sizes are the family-1 scaled sizes this package serves.
func Sizes() []int { return []int{100, 1000} }

// SizesFamily are the sizes this package serves for family. Family 2 also
// serves size 10 (the ten real tools with the v2 description overlay).
func SizesFamily(family string) []int {
	switch family {
	case FamilyV1:
		return Sizes()
	case FamilyV2:
		return []int{10, 100, 1000}
	}
	return nil
}

// Catalog is one verified scaled catalog.
type Catalog struct {
	Size int
	// Family is the catalog family ("1" catalog/scaled, "2" catalog/scaled-v2).
	Family string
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
	GeneratorVersion   string `json:"generator_version"`
	Kind               string `json:"kind"`
	MocksSHA256        string `json:"mocks_sha256"`
	RealSubsetSHA256   string `json:"real_subset_sha256"`
	RealToolCount      int    `json:"real_tool_count"`
	Size               int    `json:"size"`
	SnapshotSHA256     string `json:"snapshot_sha256"`
}

type cacheKey struct {
	family string
	n      int
}

var (
	mu    sync.Mutex
	cache = map[cacheKey]*Catalog{}
)

// Load verifies and returns the embedded family-1 catalog of size n (100 or 1000).
func Load(n int) (*Catalog, error) { return LoadFamily(FamilyV1, n) }

// LoadFamily verifies and returns the embedded catalog of size n in family (family 1: 100 or 1000; family 2: 10, 100 or 1000).
func LoadFamily(family string, n int) (*Catalog, error) {
	mu.Lock()
	defer mu.Unlock()
	if c, ok := cache[cacheKey{family, n}]; ok {
		return c, nil
	}
	m, s, k, err := FilesFamily(family, n)
	if err != nil {
		return nil, err
	}
	c, err := VerifyFamily(family, n, m, s, k)
	if err != nil {
		return nil, err
	}
	cache[cacheKey{family, n}] = c
	return c, nil
}

// Verify checks a family-1 catalog (see VerifyFamily).
func Verify(n int, manifestRaw, snapshotRaw, mocksRaw []byte) (*Catalog, error) {
	return VerifyFamily(FamilyV1, n, manifestRaw, snapshotRaw, mocksRaw)
}

// VerifyFamily checks manifest against the pinned hash for family and size n,
// the snapshot and mocks against the manifest, and their mutual consistency.
func VerifyFamily(family string, n int, manifestRaw, snapshotRaw, mocksRaw []byte) (*Catalog, error) {
	pins := map[string]map[int]string{FamilyV1: pinnedManifestSHA256, FamilyV2: pinnedManifestSHA256V2}[family]
	pinned, ok := pins[n]
	if !ok {
		return nil, ErrUnsupported
	}
	fail := func(what string) (*Catalog, error) {
		return nil, fmt.Errorf("%w: family %s size %d: %s", ErrIntegrity, family, n, what)
	}
	if sum(manifestRaw) != pinned {
		return fail("manifest hash")
	}
	var m manifest
	if json.Unmarshal(manifestRaw, &m) != nil || m.Kind != scaled.ManifestKind || m.Size != n || m.GeneratorVersion != family ||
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
	if family == FamilyV2 {
		// The served real-tool descriptions are exactly the v2 overlay.
		for _, t := range realTools {
			if t.Description != scaled.RealDescriptionsV2[t.ID] {
				return fail("real description overlay")
			}
		}
	}
	reg, err := mocktools.New(mf, scaled.MockTools(cat), real)
	if err != nil {
		return fail("mock registry")
	}
	byID := map[string]int{}
	for i, t := range cat.Tools {
		byID[t.ID] = i
	}
	return &Catalog{Size: n, Family: family, ID: m.CatalogID, SHA256: m.CatalogSHA256, ManifestSHA256: pinned,
		SnapshotSHA256: m.SnapshotSHA256, MocksSHA256: m.MocksSHA256, Catalog: cat, Real: real, Mocks: reg, byID: byID}, nil
}

func sum(b []byte) string {
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:])
}
