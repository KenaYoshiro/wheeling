# Security policy

## Supported versions

wheeling is pre-1.0. Only the latest release gets security fixes.

## Reporting a vulnerability

Please **do not open a public issue** for security problems.

Report them privately through GitHub:
[**Report a vulnerability**](https://github.com/KenaYoshiro/wheeling/security/advisories/new)
(Security tab → *Report a vulnerability*).

Include what you found, how to reproduce it, and the impact you expect. You should get a first
reply within 7 days. Once a fix is released, we'll credit you in the advisory unless you'd
rather stay anonymous.

## What counts

Examples of things we want to hear about:

- wheeling running, installing or executing code from a package it looked up
- a way to make wheeling recommend a package that doesn't exist or is a typo-squat of a real one
- secrets (such as `GITHUB_TOKEN` or `ANTHROPIC_API_KEY`) leaking into reports, logs or the cache
- path traversal or code execution through a components file or plan output

## Not a security issue

A wrong licence verdict is a bug, not a vulnerability. Please report it with the
[wrong licence verdict](https://github.com/KenaYoshiro/wheeling/issues/new?template=wrong-license-verdict.md)
template. Remember that wheeling's licence checks are a screening tool, not legal advice.
