# MCPBench

AI agents get work done by calling tools: "look up this customer", "create this invoice". The
more tools you give an agent, the more it can do. There's a catch, though. Every tool has to be
described to the model in its prompt, and prompts aren't free. With 10 tools that's no problem.
With 1,000, you're paying for a small novel of tool descriptions on every single request.

The common fix is **retrieval**. Before the model starts, you search your tool list for the ones
that look relevant to the task and only show it those. It's cheaper and it scales, and plenty of
agent frameworks do it.

I wanted to know what that shortcut actually costs you. So I built a benchmark to find out.

## The setup

[MCP](https://modelcontextprotocol.io) (Model Context Protocol) is the standard way to hand tools
to a model. I built an MCP server for a fake small business: customers, billable items, projects,
timesheets and invoices, all stored in a real PostgreSQL database with made-up data. An agent
gets a plain-English task, like *"Create a draft invoice for Juniper Lantern Workshop for two
hours of consulting."* It does the work by calling tools. Afterward, a separate grader checks the
database to see whether the right invoice actually exists. What the model *says* it did doesn't
count.

Then I grew the tool catalog from 10 tools to 100 to 1,000, padding it with tools from unrelated
areas (calendars, shipping, HR…) plus some billing look-alikes. At each size I compared four ways
of deciding which tools the model sees:

| Strategy | Idea |
|---|---|
| **Full context** | Show it everything. The expensive baseline. |
| **Semantic top-k** | Show the k tools whose descriptions *mean* the closest thing to the task. |
| **Hybrid** | Same, but also reward matching keywords. |
| **Hierarchical** | First pick the relevant departments (billing, calendar…), then the best tools inside them. |

The model was Gemma 4 31B. Its 262K-token window is big enough to hold all 1,000 tools at once,
so full context could compete at every size.

## What happened

Full context never missed: **27 out of 27** tasks, at every catalog size. Once the catalog hit
100 tools, the three retrieval strategies mostly passed about **a third** of their tasks, and
showing more tools didn't fix it.

Passes out of 9 runs. The three numbers are for k = 3, 5 and 10 tools shown:

| Strategy | 10 tools | 100 tools | 1,000 tools |
|---|---|---|---|
| Full context | 9 | 9 | 9 |
| Semantic top-k | 3 / 3 / 9 | 3 / 3 / 3 | 3 / 3 / 2 |
| Hybrid | 0 / 6 / 9 | 3 / 3 / 3 | 2 / 3 / 3 |
| Hierarchical | 3 / 6 / 9 | 3 / 3 / 5 | 3 / 3 / 3 |

The model wasn't the problem. Every time retrieval failed, it had hidden a tool the model needed.
Every time retrieval showed the right tools, the model succeeded.

### Why retrieval misses

Go back to that invoice task. The invoice tool doesn't take a customer *name*. It takes an ID
like `CUST-007`. So the agent really has two steps:

1. Call `list_customers` to find Juniper Lantern Workshop's ID.
2. Call `create_draft_invoice` with it.

The task never mentions step 1. Retrieval only looks at the task sentence, which is all about
invoices, so it fills every slot with invoice tools and invoice look-alikes. `list_customers`
never makes the cut. The model can see what it needs to do but has nothing to do it with, and it
runs out of turns.

That's the whole story. Retrieval works when the task names the tool it needs. It breaks when the
task has a **hidden step**, and real work is full of hidden steps: name to ID, ID to record,
record to action.

### Testing the explanation

A pattern you notice after the fact is easy to fool yourself with. So I wrote six brand-new tasks,
some direct ("look up this project") and some with a hidden lookup. Before running anything, I
wrote down which runs would pass and which would fail. **All 18 predictions came true.** Even the
hierarchical strategy, which picked the right department every single time, still missed the
lookup tool once it ranked the tools inside that department.

### What it costs

Full context isn't free. At 1,000 tools it used about 226K prompt tokens per task, around $0.045.
The retrieval strategies cost $0.0025–0.004, roughly 11 to 18 times cheaper. So the real tradeoff
is cost against correctness on multi-step tasks. Retrieval as it's commonly done buys its savings
by failing the tasks that need a step nobody wrote down.

The obvious next experiment is letting the model **search for tools itself, mid-task**. Once it
realizes it needs a customer ID, it could look up "find customer by name". That would turn "this
breaks" into "here's what works instead."

## Caveats

- **The benchmark is small.** It covers a handful of tasks, one fake business and one model.
- **Repetitions didn't add information.** At temperature 0 every repeat gave the identical result,
  so the 3 repetitions told me nothing new. The honest sample size is the number of distinct
  tasks.
- **An earlier campaign went nowhere.** It used a smaller model with an 8K window, and full context
  simply didn't fit. I kept it in the record rather than hiding it.
- **The design was locked in before each run.** Each campaign's design, tasks and analysis were
  written down and committed first ([preregistration](docs/benchmark/PREREGISTRATION-v2.md)).
  Every deviation and bug is logged ([bug log](docs/BUGS.md)). No failed run was ever re-run to
  get a better number.

## How it's built

```
 launcher ──► grader resets DB ──► agent runs task ──► grader checks DB
                                       │
                 model (OpenRouter) ◄──┤
                                       ▼
                         billing MCP server ──► PostgreSQL (fake data)
```

- **Go:** the MCP server, the agent, and the catalog and search-index builders.
- **Python:** the grader, the launcher and the statistics.

Money is computed on the server in integer cents, so the model can't fudge totals. The agent has
no database access and never sees the answers. Paid model calls are pinned to one provider, with
no data retention and a hard spend cap.

The whole project, from first commit to final result, took about a month (November 7 to
December 5, 2026). I built it with AI coding agents working in separate roles: one implemented, a
separate one reviewed, another tested, and the work followed a [task graph](docs/TASK_GRAPH.md).

## Running it

You need Go 1.26.8, Python 3.14.4 and uv 0.13.4:

```sh
make setup   # fetch Go modules and build a locked Python environment
make check   # build, vet and run the offline test suites
```

These commands are offline. They start no containers and make no model calls. Live campaigns
need Docker, an OpenRouter key with a spend limit, and the resource checks in
[`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md). Runners are in `scripts/`.

| Folder | What's there |
|---|---|
| `cmd/`, `internal/` | Go server, agent, retrieval strategies |
| `eval/`, `launcher/`, `analysis/` | Grading, orchestration, statistics |
| `catalog/` | The 10-, 100- and 1,000-tool catalogs and search indexes |
| `docs/` | Architecture, preregistrations, bug log, task graph |
| `scripts/` | Campaign runners and probes |

All data is synthetic. No real accounting systems were touched, and no invoices were sent.
