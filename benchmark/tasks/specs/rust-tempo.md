`tempo FILE.wav` measures the tempo of a recording and prints JSON: `{"bpm": 120.0, "seconds": 20.0}`.

It reads WAV files with 16-bit, 24-bit or 32-bit float samples, mono or stereo, at any sample rate. Recordings have a steady
beat between 70 and 180 BPM; the answer should be within 2 BPM. `seconds` is the length of the recording, to one decimal.
A file that isn't a WAV is an error (non-zero exit code).
