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
- Python package skeleton for the host analyser (`kevlens` CLI).
