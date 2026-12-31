A decoder for our in-house ZK-9 telemetry files. A file is a series of frames; all numbers are big-endian:

| Bytes | Meaning |
|---|---|
| 2 | Marker `5A 4B` |
| 1 | Sensor id |
| 1 | Kind: 1 = temperature, 2 = humidity |
| 4 | Unix time in seconds (unsigned) |
| 2 | Value (signed). Temperature is in hundredths of a degree, humidity in tenths of a percent. |
| 1 | Checksum: XOR of the 8 bytes from sensor id to value |

- `decode FILE` prints one JSON object per line: `{"sensor", "kind": "temperature" or "humidity", "time": "2025-01-31T12:00:00Z", "value"}`.
  Files can be damaged: skip bytes until the next marker that starts a frame with a correct checksum and a known kind.
- `summary FILE` prints JSON: `{"frames": N, "skipped_bytes": N, "sensors": {"7": {"temperature": {"min", "max", "mean"}}}}`,
  with the mean rounded to 2 decimals. Bytes that aren't part of a valid frame count as skipped.
