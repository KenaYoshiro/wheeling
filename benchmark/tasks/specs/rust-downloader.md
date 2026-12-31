`fetch --config FILE.toml` downloads files in parallel. The config:

```toml
output = "downloads"     # folder, relative to the current one; created if missing
parallel = 4             # downloads at the same time
retries = 2              # extra attempts after a server error (5xx) or a dropped connection

[[file]]
url = "http://host/path/a.bin"
name = "a.bin"
sha256 = "..."           # optional; a mismatch is a failure
```

It shows progress on stderr and prints a JSON array to stdout, in the config's order: `{"name", "ok", "bytes", "error"}`
(`error` is null when ok). A failed file leaves nothing in the output folder, and doesn't stop the others. The exit code is 0
only if every file is ok.
