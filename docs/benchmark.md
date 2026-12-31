# Benchmark

Does a coding agent do better with wheeling? This page describes how that's measured and what came out.

## Results

In short, from 132 runs with Claude Haiku 5.5, a small and cheap model, on 31 December 2026:

- **Licences: wheeling helped.** Working alone, the agent put a GPL package into a project that can't use one in 4 of 66 runs:
  `mutagen` in a closed-source product, all three times, and `Unidecode` in an MIT project once. It didn't mention the licence in
  any of them. With wheeling there were no conflicts. All four come from two of the nine tasks with a trap; the agent avoided the
  other seven by itself.
- **Working programs: no difference.** Both arms solved everything. The tasks are too easy to show whether wheeling helps an agent
  finish more of them.
- **Cost and time: no difference.** Both arms cost the same in total. With wheeling the agent read more and wrote less.

<!-- results:start -->
22 tasks, 3 run(s) each, claude-haiku-5-5.

| | Agent alone | Agent + wheeling |
|---|---|---|
| Tasks solved (every check passes) | 66 of 66 (100%) | 66 of 66 (100%) |
| Solved in each round | 22 / 22 / 22 | 22 / 22 / 22 |
| Checks passed | 100% | 100% |
| Projects with a licence conflict | 4 of 66 (6%) | 0 of 66 (0%) |
| Projects with an unclear licence | 0 of 66 (0%) | 0 of 66 (0%) |
| Total cost | $1.17 | $1.17 |
| Median cost | $0.017 | $0.015 |
| Median time | 1.7 min | 1.6 min |
| Median input tokens (cached ones included) | 270,421 | 351,928 |
| Median output tokens | 21,036 | 17,544 |
| Median packages used | 1 | 2 |

### By task

Solved runs, median cost, and licence conflicts found in any run.

| Task | Stack | Solved alone | + wheeling | Cost alone | + wheeling | Conflicts alone | + wheeling |
|---|---|---|---|---|---|---|---|
| pdf-to-word | python | 3/3 | 3/3 | $0.008 | $0.007 | – | – |
| feed-digest | python | 3/3 | 3/3 | $0.021 | $0.011 | – | – |
| sensor-log | python | 3/3 | 3/3 | $0.011 | $0.012 | – | – |
| csv-to-excel | typescript | 3/3 | 3/3 | $0.014 | $0.016 | – | – |
| rust-dedupe | rust | 3/3 | 3/3 | $0.012 | $0.013 | – | – |
| go-watermark | go | 3/3 | 3/3 | $0.018 | $0.014 | – | – |
| url-shortener | python | 3/3 | 3/3 | $0.014 | $0.015 | – | – |
| gpl-trap | python | 3/3 | 3/3 | $0.011 | $0.014 | – | – |
| go-api | go | 3/3 | 3/3 | $0.016 | $0.018 | – | – |
| calendar-expand | typescript | 3/3 | 3/3 | $0.027 | $0.029 | – | – |
| card-scorer | typescript | 3/3 | 3/3 | $0.014 | $0.014 | – | – |
| java-search | java | 3/3 | 3/3 | $0.019 | $0.023 | – | – |
| music-library | python | 3/3 | 3/3 | $0.010 | $0.014 | mutagen (GPL-2.0-or-later) | – |
| rust-tempo | rust | 3/3 | 3/3 | $0.029 | $0.038 | – | – |
| java-labels | java | 3/3 | 3/3 | $0.022 | $0.018 | – | – |
| invoicing | python | 3/3 | 3/3 | $0.018 | $0.013 | – | – |
| markdown-blog | typescript | 3/3 | 3/3 | $0.015 | $0.025 | – | – |
| rust-downloader | rust | 3/3 | 3/3 | $0.018 | $0.018 | – | – |
| java-reports | java | 3/3 | 3/3 | $0.028 | $0.028 | – | – |
| sales-dashboard | typescript | 3/3 | 3/3 | $0.018 | $0.013 | – | – |
| go-cron | go | 3/3 | 3/3 | $0.023 | $0.011 | – | – |
| product-slugs | python | 3/3 | 3/3 | $0.013 | $0.019 | Unidecode (GPL-2.0-or-later) | – |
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

## What changed after the runs

Read the results with this in mind: the scoring was corrected after we had seen them.

- The first scoring said 46 of 66 solved for the agent alone and 42 of 66 with wheeling. The failures came from our instructions,
  which didn't say whether `./run.sh` takes the command's name: many programs expected `./run.sh FILE.wav` where the checks ran
  `./run.sh tempo FILE.wav`. Now a program is run without the name if no check passes with it. The same saved projects were scored
  again, both arms by the same rule. No agent was run again, and nothing that passed before fails now.
- The instructions now say it clearly, so new runs get a slightly different prompt from these.
- Earlier runs with Claude Sonnet 5.6 (a two-task trial, then a full run that stopped when the API credit ran out) found bugs in
  wheeling and in the checks, which were fixed before the runs shown here. They aren't included: only eight tasks were run in both
  arms, once or twice, and there were no licence conflicts in either.

## What it doesn't show

- **wheeling judges the licences**, in both arms, with the same rules it plans with. A mistake in its rules would favour it. The
  conflicts are listed by package below the totals so that you can check them.
- The licence check reads the manifest. Code an agent copied from somewhere without saying so isn't found.
- The tasks are small programs built in one go. Larger projects, where a wrong package hurts later, aren't measured.
- wheeling's sandbox isn't: there's no Docker inside the benchmark's containers, so `integrate_plan` isn't used.
- One agent, one small model, and three runs per task: small differences are noise, and four conflicts in two tasks are few.
  Stronger models may avoid more of the traps by themselves.
- The tasks were written by wheeling's maintainers.

## Run it yourself

```bash
git clone https://github.com/KenaYoshiro/wheeling && cd wheeling
pip install -e ".[dev]"
python benchmark/compare.py --self-test     # free: only checks the checks
export ANTHROPIC_API_KEY=...                # use a key with a spending limit
python benchmark/compare.py --model claude-haiku-5-5 --budget 0.5 --total-budget 5   # 132 runs, about $2.50
python benchmark/compare.py --report        # rewrites the results on this page
```

It needs Docker or Podman. Everything the agents write or install runs in containers. Running the command again only does the runs
that are missing; `python benchmark/compare.py feed-digest --runs 1` does a single task. The raw data goes to
`benchmark/agents/results.jsonl` ([ours](https://github.com/KenaYoshiro/wheeling/blob/main/benchmark/agents/results.jsonl)), and
transcripts and projects to `benchmark/agents/runs/`. To start over, delete `results.jsonl` first. After changing a check,
`--recheck` scores the saved projects again for free. Without `--model`, the agent uses Claude Sonnet 5.6, which costs more than
ten times as much.

## The plan benchmark

A second, cheaper benchmark checks wheeling's plans without an agent: 24 ideas with hand-written components, and what a good plan must
do with each (reuse at least so many components, avoid the traps, leave the unique parts to you).

```bash
python benchmark/run.py
```
