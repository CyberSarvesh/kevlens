# Changelog

All notable changes to kevlens. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- `kevlens.h`: header-only instrumentation library using QNX user trace events.
- `kevlens-export`: on-target `.kev` to JSON Lines exporter built on libtraceparser
  (schema `kevlens.events/1`).
- Scenario 1 (healthy periodic loop) and `tools/check-export.py`.
- `kevlens_release()`: exact release times, exported as kind `kl_r`.
- `kevlens-capture`: on-target capture runner (tracelogger + kevlens-export).
- Host analyser (`pip install .`, Python 3.10+, PyYAML only):
  - `kevlens info`, `check`, `run`, `perfetto`, `init`;
  - YAML timing contracts (deadline, allowed misses, percentile limits);
  - release-based latency from marks, or a period grid with phase-step detection;
  - every deadline miss explained from kernel thread states;
  - terminal, JSON (`kevlens.result/1`), JUnit, self-contained HTML and Perfetto outputs;
  - stable exit codes for CI.
- Golden tests on real QNX 8.0 captures C-002 and C-003; GitHub Actions CI.
