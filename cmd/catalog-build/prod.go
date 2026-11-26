package main

import (
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"path/filepath"
	"sort"
	"strings"
	"unicode/utf8"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
)

// Production embedding inputs and lookup build. Text is produced here, in Go,
// and never re-implemented by the Python build step (tools/embedder):
//
//	catalog-build embed-inputs --catalog catalog/v1/ten-tool.snapshot.json --out /tmp/ten-tool.inputs.json
//	.venv/bin/python -m tools.embedder.build --inputs /tmp/ten-tool.inputs.json --out catalog/v1/ten-tool.prod-vectors.json
//	catalog-build build --catalog catalog/v1/ten-tool.snapshot.json --embedder prod \
//	    --vectors catalog/v1/ten-tool.prod-vectors.json --out catalog/v1/ten-tool.prod-index.json \
//	    --manifest catalog/v1/ten-tool.prod-index.manifest.json
//	catalog-build verify ... --embedder prod --vectors catalog/v1/ten-tool.prod-vectors.json

const (
	inputsFormat     = "mcpbench-embedding-inputs-v1"
	developmentSplit = "development"
	defaultTasks     = "eval/fixtures/v1/tasks/*.json,contracts/v1/*task*.example.json"
	heldOutNotice    = "not included: held-out query vectors are added only after T039 publishes " +
		"docs/benchmark/PREREGISTRATION.md, producing a new index hash"
	admissionArtifact = "artifacts/admission/embedder-20261120-02.json (orchestrator checkout; ignored by Git)"
)

type inputCatalog struct {
	CatalogHash    string `json:"catalog_hash"`
	CatalogID      string `json:"catalog_id"`
	CatalogVersion string `json:"catalog_version"`
	SnapshotSHA256 string `json:"snapshot_sha256"`
	ToolCount      int    `json:"tool_count"`
}

type sortedIdentity struct {
	ConfigSHA256  string `json:"config_sha256"`
	Dimension     int    `json:"dimension"`
	ModelID       string `json:"model_id"`
	Normalization string `json:"normalization"`
	Version       string `json:"version"`
}

func toSorted(id embed.Identity) sortedIdentity {
	return sortedIdentity{id.ConfigSHA256, id.Dimension, id.ModelID, id.Normalization, id.Version}
}

type inputDocument struct {
	SHA256 string `json:"sha256"`
	Text   string `json:"text"`
	ToolID string `json:"tool_id"`
}

type inputQuery struct {
	SHA256  string   `json:"sha256"`
	TaskIDs []string `json:"task_ids"`
	Text    string   `json:"text"`
}

type excludedTask struct {
	File   string `json:"file"`
	Split  string `json:"split"`
	TaskID string `json:"task_id"`
}

type taskFile struct {
	File   string `json:"file"`
	SHA256 string `json:"sha256"`
	TaskID string `json:"task_id"`
}

// inputs is the canonical embedding-inputs file read by tools/embedder.
type inputs struct {
	Catalog         inputCatalog    `json:"catalog"`
	DocumentRule    string          `json:"document_rule"`
	Documents       []inputDocument `json:"documents"`
	Embedder        sortedIdentity  `json:"embedder"`
	ExcludedTasks   []excludedTask  `json:"excluded_tasks"`
	Format          string          `json:"format"`
	HeldOutIncluded bool            `json:"held_out_included"`
	Queries         []inputQuery    `json:"queries"`
	QueryRule       string          `json:"query_rule"`
	SplitsIncluded  []string        `json:"splits_included"`
	TaskFiles       []taskFile      `json:"task_files"`
}

// heldOutAfter is the published docs/benchmark/PREREGISTRATION.md path. Empty
// (default): only development prompts are read. Set (T039 Addendum A): a held-out
// task is included only if that file exists and lists the task file's exact
// SHA-256, so no held-out prompt can enter an index before publication.
var heldOutAfter string

// protocolID is the retrieval protocol an index is built for (--protocol,
// T049): mcpbench-retrieval-v1 (default; every v1 artifact) or
// mcpbench-retrieval-v2 (catalog/scaled-v2). It is recorded as the index body
// and manifest protocol_id and selects the held-out preregistration gate.
var protocolID = retrieval.ProtocolID

// Held-out preregistration file per protocol: v2 held-out tasks (T050) are
// admitted only through the campaign-v2 preregistration.
const (
	preregV1 = "docs/benchmark/PREREGISTRATION.md"
	preregV2 = "docs/benchmark/PREREGISTRATION-v2.md"
)

func heldOutFlag(fs *flag.FlagSet) {
	fs.StringVar(&heldOutAfter, "held-out-after", "", "published PREREGISTRATION.md (protocol v2: PREREGISTRATION-v2.md); include held-out tasks it registers by file sha256")
	fs.Func("protocol", "retrieval protocol recorded in the index (mcpbench-retrieval-v1 or mcpbench-retrieval-v2)", func(v string) error {
		if !retrieval.KnownProtocol(v) {
			return fmt.Errorf("unknown protocol %q", v)
		}
		protocolID = v
		return nil
	})
}

// checkHeldOutGate refuses a protocol-v2 held-out gate other than the v2 preregistration.
func checkHeldOutGate() error {
	if heldOutAfter != "" && protocolID == retrieval.ProtocolV2ID && filepath.Base(heldOutAfter) != filepath.Base(preregV2) {
		return fmt.Errorf("%w: protocol v2 admits held-out tasks only after %s", errUsage, preregV2)
	}
	return nil
}

func heldOutIncluded() bool { return heldOutAfter != "" }

func heldOutNoticeText() string {
	if protocolID == retrieval.ProtocolV2ID {
		if !heldOutIncluded() {
			return "not included: held-out v2 query vectors are added only after " + preregV2 +
				" is published (campaign-v2 addendum), producing a new index hash"
		}
		return "included: held-out v2 query vectors added after " + preregV2 +
			" was published, for held-out task files registered there by sha256"
	}
	if !heldOutIncluded() {
		return heldOutNotice
	}
	// A fixed statement: the gate already binds each held-out task by file hash, and
	// the preregistration legitimately grows (addenda) after the indexes are built.
	return "included: held-out query vectors added after T039 published docs/benchmark/PREREGISTRATION.md, " +
		"for held-out task files registered there by sha256"
}

// developmentQueries reads task files matching the comma-separated globs. Only
// split and task_id are decoded first; a prompt is decoded only for a
// development task, so a held-out prompt is never read into the build.
func developmentQueries(globs string, warn io.Writer) ([]inputQuery, []excludedTask, []taskFile, error) {
	seen := map[string]bool{}
	var files []string
	for _, g := range strings.Split(globs, ",") {
		m, err := filepath.Glob(strings.TrimSpace(g))
		if err != nil {
			return nil, nil, nil, fmt.Errorf("%w: tasks glob %q: %v", errUsage, g, err)
		}
		for _, f := range m {
			if !seen[f] {
				seen[f] = true
				files = append(files, f)
			}
		}
	}
	sort.Strings(files)
	byText := map[string]*inputQuery{}
	excluded, used := []excludedTask{}, []taskFile{}
	var prereg string
	if err := checkHeldOutGate(); err != nil {
		return nil, nil, nil, err
	}
	if heldOutIncluded() {
		b, err := readLimited(heldOutAfter, 1<<20)
		if err != nil {
			return nil, nil, nil, fmt.Errorf("%w: held-out gate: %v", errUsage, err)
		}
		prereg = string(b)
	}
	for _, f := range files {
		raw, err := readLimited(f, 1<<20)
		if err != nil {
			return nil, nil, nil, err
		}
		var head struct {
			SchemaVersion int    `json:"schema_version"`
			TaskID        string `json:"task_id"`
			Split         string `json:"split"`
		}
		if err := json.Unmarshal(raw, &head); err != nil || head.SchemaVersion != 1 || head.TaskID == "" || head.Split == "" {
			return nil, nil, nil, fmt.Errorf("%w: task file %s lacks schema_version 1, task_id or split", index.ErrInvalid, f)
		}
		registered := head.Split == "held_out" && prereg != "" && strings.Contains(prereg, sum(raw))
		if head.Split != developmentSplit && !registered {
			excluded = append(excluded, excludedTask{File: filepath.ToSlash(f), Split: head.Split, TaskID: head.TaskID})
			fmt.Fprintf(warn, "embed-inputs: excluded task %s (%s): split %q is not development; its prompt was not read\n",
				head.TaskID, f, head.Split)
			continue
		}
		var body struct {
			Prompt string `json:"prompt"`
		}
		if err := json.Unmarshal(raw, &body); err != nil || strings.TrimSpace(body.Prompt) == "" ||
			len(body.Prompt) > retrieval.MaxQueryBytes || !utf8.ValidString(body.Prompt) {
			return nil, nil, nil, fmt.Errorf("%w: task %s prompt is not a valid retrieval query", index.ErrInvalid, head.TaskID)
		}
		used = append(used, taskFile{File: filepath.ToSlash(f), SHA256: sum(raw), TaskID: head.TaskID})
		q, ok := byText[body.Prompt]
		if !ok {
			q = &inputQuery{SHA256: embed.TextKey(body.Prompt), Text: body.Prompt}
			byText[body.Prompt] = q
		}
		q.TaskIDs = append(q.TaskIDs, head.TaskID)
	}
	qs := make([]inputQuery, 0, len(byText))
	for _, q := range byText {
		sort.Strings(q.TaskIDs)
		qs = append(qs, *q)
	}
	sort.Slice(qs, func(i, j int) bool { return qs[i].SHA256 < qs[j].SHA256 })
	if len(qs) == 0 {
		return nil, nil, nil, fmt.Errorf("%w: no development task prompts found", index.ErrInvalid)
	}
	return qs, excluded, used, nil
}

func buildInputs(snapRaw []byte, c retrieval.Catalog, globs string, warn io.Writer) (inputs, []byte, error) {
	qs, excluded, used, err := developmentQueries(globs, warn)
	if err != nil {
		return inputs{}, nil, err
	}
	in := inputs{
		Catalog: inputCatalog{CatalogHash: c.Hash, CatalogID: c.ID, CatalogVersion: c.Version,
			SnapshotSHA256: sum(snapRaw), ToolCount: len(c.Tools)},
		DocumentRule: "retrieval.ToolDocument exactly, UTF-8, no prefix", Embedder: toSorted(embed.Production()),
		ExcludedTasks: excluded, Format: inputsFormat, Queries: qs,
		QueryRule:      "AgentRequest.prompt (task prompt) exactly, UTF-8, no prefix; development split only",
		SplitsIncluded: splitsIncluded(), HeldOutIncluded: heldOutIncluded(), TaskFiles: used,
	}
	for _, t := range c.Tools {
		doc, err := retrieval.ToolDocument(t)
		if err != nil {
			return inputs{}, nil, err
		}
		in.Documents = append(in.Documents, inputDocument{SHA256: embed.TextKey(doc), Text: doc, ToolID: t.ID})
	}
	sort.Slice(in.Documents, func(i, j int) bool { return in.Documents[i].ToolID < in.Documents[j].ToolID })
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(in); err != nil {
		return inputs{}, nil, err
	}
	return in, buf.Bytes(), nil
}

func cmdEmbedInputs(args []string, stdout, stderr io.Writer) error {
	fs := flag.NewFlagSet("embed-inputs", flag.ContinueOnError)
	cat := fs.String("catalog", "", "catalog snapshot path")
	tasks := fs.String("tasks", defaultTasks, "comma-separated task file globs (development split only is used)")
	heldOutFlag(fs)
	out := fs.String("out", "", "embedding inputs output path")
	if err := parse(fs, args, "catalog", "out"); err != nil {
		return err
	}
	snapRaw, _, c, err := readSnapshot(*cat, index.DefaultLimits())
	if err != nil {
		return err
	}
	in, raw, err := buildInputs(snapRaw, c, *tasks, stderr)
	if err != nil {
		return err
	}
	if err := writeAtomic(*out, raw); err != nil {
		return err
	}
	fmt.Fprintf(stdout, "inputs %s sha256=%s documents=%d queries=%d excluded_tasks=%d held_out_included=%t\n",
		*out, sum(raw), len(in.Documents), len(in.Queries), len(in.ExcludedTasks), heldOutIncluded())
	return nil
}

// prodInfo is what a production index manifest records beyond a dev manifest.
type prodInfo struct {
	vectorsFile, vectorsSHA, inputsSHA string
	queries                            []manifestQuery
}

// buildProd builds the production index from a committed vectors file: the
// inputs are regenerated here and must hash to the file's inputs_sha256, every
// tool document and development query must have exactly one vector, and the
// index is built through the lookup-only embed.Precomputed.
func buildProd(snapRaw []byte, c retrieval.Catalog, vectorsPath, globs string, lim index.Limits, warn io.Writer) (*index.Index, *prodInfo, error) {
	in, inRaw, err := buildInputs(snapRaw, c, globs, warn)
	if err != nil {
		return nil, nil, err
	}
	vraw, err := readLimited(vectorsPath, 64<<20)
	if err != nil {
		return nil, nil, err
	}
	vf, err := embed.ParseVectorFile(vraw, embed.Production())
	if err != nil {
		return nil, nil, fmt.Errorf("vectors %s: %w", vectorsPath, err)
	}
	if vf.InputsSHA256 != sum(inRaw) {
		return nil, nil, fmt.Errorf("%w: vectors %s were computed from other inputs (inputs_sha256 %s, regenerated %s)",
			retrieval.ErrStaleIndex, vectorsPath, vf.InputsSHA256, sum(inRaw))
	}
	if len(vf.Documents) != len(in.Documents) || len(vf.Queries) != len(in.Queries) {
		return nil, nil, fmt.Errorf("%w: vectors file entry counts differ from inputs", retrieval.ErrStaleIndex)
	}
	all := map[string][]float64{}
	for _, d := range in.Documents {
		v, ok := vf.Documents[d.SHA256]
		if !ok {
			return nil, nil, fmt.Errorf("%w: no vector for tool %s", retrieval.ErrStaleIndex, d.ToolID)
		}
		all[d.SHA256] = v
	}
	info := &prodInfo{vectorsFile: vectorsPath, vectorsSHA: sum(vraw), inputsSHA: vf.InputsSHA256}
	texts := make([]string, len(in.Queries))
	for i, q := range in.Queries {
		v, ok := vf.Queries[q.SHA256]
		if !ok {
			return nil, nil, fmt.Errorf("%w: no vector for query of %v", retrieval.ErrStaleIndex, q.TaskIDs)
		}
		all[q.SHA256], texts[i] = v, q.Text
		info.queries = append(info.queries, manifestQuery{QuerySHA256: q.SHA256, TaskIDs: q.TaskIDs})
	}
	pre, err := embed.NewPrecomputed(embed.Production(), all)
	if err != nil {
		return nil, nil, err
	}
	idx, err := index.BuildWithQueriesFor(context.Background(), protocolID, c, pre, texts, lim)
	if err != nil {
		return nil, nil, err
	}
	return idx, info, nil
}

func splitsIncluded() []string {
	if heldOutIncluded() {
		return []string{developmentSplit, "held_out"}
	}
	return []string{developmentSplit}
}
