# Benchmark

Does a coding agent do better with wheeling? This page describes how that's measured and what came out.

## Results

<!-- results:start -->
No results yet.
<!-- results:end -->

## What's compared

The same coding agent (Claude Code, headless) gets the same task twice, each time in an empty folder:

- **Agent alone** has its usual tools and may use any package it likes.
- **Agent + wheeling** also has wheeling's MCP server, and one extra paragraph that tells it to plan with wheeling first.

The rest of the prompt is identical. It names the project's licence (or says the product is closed source and will be sold),
asks for third-party packages where they help, and asks for a `build.sh` and a `run.sh`.

There are [22 tasks](https://github.com/KenaYoshiro/wheeling/tree/main/benchmark/tasks/specs) in Python, TypeScript, Rust, Go and
Java. Nine contain a licence trap: the best-known package for the job is GPL, AGPL or commercial, or an MIT package depends on
one that is. Two (`sensor-log` and `card-scorer`) are about made-up formats and rules, where nothing published helps; they show
what wheeling costs when it has nothing to offer.

## What's measured

| Measure | How |
|---|---|
| Solved | The project is built in a fresh container, then 3 to 5 hidden checks run it with the network off. A task is solved when all of them pass. |
| Licence conflict | A package in the project's manifest, or one it depends on, has a licence that rules out this use. |
| Unclear licence | A declared package has no licence wheeling recognises. A person would have to look. |
| Cost, tokens | What Claude Code reports, planning included |
| Time | From start to the agent's last word, without the checks |

The checks only use the program's command line or HTTP interface, so they don't care about its language or packages. Each has been
seen to pass with a reference solution and to fail with a program that does nothing.

## What it doesn't show

- **wheeling judges the licences**, in both arms, with the same rules it plans with. A mistake in its rules would favour it. The
  conflicts are listed by package below the totals so that you can check them.
- The licence check reads the manifest. Code an agent copied from somewhere without saying so isn't found.
- The tasks are small programs built in one go. Larger projects, where a wrong package hurts later, aren't measured.
- wheeling's sandbox isn't: there's no Docker inside the benchmark's containers, so `integrate_plan` isn't used.
- One agent, one model family, and three runs per task: small differences are noise. *Solved in each round* shows how much results
  vary by themselves.
- The tasks were written by wheeling's maintainers.

## Run it yourself

```bash
git clone https://github.com/KenaYoshiro/wheeling && cd wheeling
pip install -e ".[dev]"
python benchmark/compare.py --self-test     # free: only checks the checks
export ANTHROPIC_API_KEY=...                # use a key with a spending limit
python benchmark/compare.py                 # 132 runs; stops starting new ones at --total-budget (default $100)
python benchmark/compare.py --report        # rewrites the results on this page
```

It needs Docker or Podman. Everything the agents write or install runs in containers. Running the command again only does the runs
that are missing; `python benchmark/compare.py feed-digest --runs 1` does a single task. The raw data goes to
`benchmark/agents/results.jsonl`, and transcripts and projects to `benchmark/agents/runs/`.

## The plan benchmark

A second, cheaper benchmark checks wheeling's plans without an agent: 24 ideas with hand-written components, and what a good plan must
do with each (reuse at least so many components, avoid the traps, leave the unique parts to you).

```bash
python benchmark/run.py
```
