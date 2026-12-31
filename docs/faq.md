# FAQ

## Is a pick legally safe?

wheeling says "no conflicts found", never "safe". It reads licence metadata, compares it with the repository's LICENSE file and
checks every dependency, and it takes the stricter reading when in doubt. It doesn't scan each source file, and it isn't legal
advice. [Licence policy](license-policy.md#known-limits-help-wanted) lists the known limits.

## Does it send my idea or code anywhere?

Your code is never read. Search terms (the components' keywords and package names) go to the registries and forges it searches,
package names and versions go to deps.dev and OSV.dev. In the terminal, the idea goes to the LLM you chose. There is no
telemetry.

## Does it run untrusted code on my machine?

No. Picks are installed, imported and tested in containers that get no environment variables or files of yours, with the network
off after installing. Without Docker or Podman, that step doesn't run at all. See [ADR 002](adr/002-integration.md).

## Why did it pick something less popular?

Usually because the popular choice has a licence your project can't use, an unfixed critical vulnerability, or a dependency with
such a licence. The plan lists it under the alternatives with the reason. If your project's licence is wrong in the plan, pass
`--license` or set it in [`wheeling.toml`](configuration.md).

## Why does it find little for Python?

PyPI has no search API, so wheeling checks the names in `suggested_packages`. A coding agent or an LLM fills those in; in a
hand-written file, add the names you know.

## Which languages work?

| Stack | Plan | Test picks and start a project |
|---|---|---|
| Python, TypeScript, JavaScript | ✅ | ✅ |
| Rust, Go, Java, Kotlin | ✅ | not yet |
| Ruby, PHP, C#, Swift | repositories only | not yet |

## Does it help every project?

No. When the work is your own rules or formats, there's nothing to reuse and planning only costs time. The
[benchmark](benchmark.md) includes such tasks on purpose.

## Is it related to Python wheels?

No. It's about not reinventing the wheel; it has nothing to do with `.whl` files.

## How do I report a wrong licence verdict?

[Open an issue](https://github.com/KenaYoshiro/wheeling/issues/new/choose) with the package and what its licence really is. These
are fixed first.
