# API Contract Diff — Claude Code skill
A local, read-only OpenAPI release-screening helper. Uses Python 3.10+ standard library, no network or runtime dependency. The result is not a full OpenAPI validator or a guarantee of compatibility/security.

## Install
Copy `.claude/skills/api-contract-diff/` to the project's `.claude/skills/` or the user's `~/.claude/skills/`. In Claude Code, invoke:
```
/api-contract-diff Compare examples/baseline.json against examples/candidate.json
```
The skill requires manual invocation. Official format: https://code.claude.com/docs/en/skills. A live Claude Code session was not run.

Standalone execution:
```sh
python .claude/skills/api-contract-diff/scripts/diff.py examples/baseline.json examples/candidate.json
python -m unittest discover -s tests -v
```
Use `--output report.json` to create a fresh file; existing outputs and inputs cannot be overwritten. Old contract first, new contract second. Exit 0 = no findings in the limited comparison, 1 = breaking candidates, 3 = review-only, 2 = input/parse error. All findings are screening candidates, not release gates by themselves.

## Supported scope
- JSON OpenAPI 3.0.x/3.1.x with local inline path operations, max 2 MiB/file; all references are rejected (including local references), no external fetching.
- HTTP method/path pairs, path-level parameters with operation-level overrides by normalized location/name, header names case-insensitive. Removed operations; required parameter added or made required; request body newly required.
- Inline input schemas: simple type change, enum restriction, newly required object property. Inline response schema removed previously required property. Nested object properties and object-form array items are traversed; changed other schema keywords are only flagged for review.
- Exact declared response status and media-type removals are breaking candidates; additions and other changes are review findings. A status range or default may preserve coverage; compare actual semantics separately.
- Optional new parameters and added endpoints are not flagged as breaking. Documentation-only operation/schema text ignored. Parameter removal, output enum widening, response status addition, schema property changes, other changed top-level or operation fields require manual review.

Reports contain endpoint and schema names, not enum values, examples or raw bodies. Keep reports private if the source interface is private. JSON malformed structure, duplicate keys, nonfinite constants and exponent overflow are rejected. Not a complete schema validator; inline object-form schemas only, no boolean schemas, full JSON Schema composition/subsumption, discriminator or nullable reasoning, detailed serialization, response status coverage, security compatibility, server resolution, inherited path-level server/security changes, or runtime tests. No claim a finding-free scan proves anything beyond checked conditions. Always review unsupported features, and use a full OpenAPI validation/diff tool and client integration tests before release.

Synthetic examples and native CLI regression results in evidence/. No third-party code is included.
