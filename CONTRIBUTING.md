# Contributing Guide

Thank you for your interest in **SolidWorks Automation Skill (STV Edition)**!

## Governance & Maintenance Model

This repository follows a **single-maintainer + open community contributions** model. External developers may submit changes via Fork + Pull Request; the repository maintainer evaluates code quality, test evidence, and engineering value before merging.

- **Maintainer**: Repository owner (`@gennhan`; forked from upstream [@wzyn20051216/solidworks-automation-skill](https://github.com/wzyn20051216/solidworks-automation-skill))
- **No dedicated independent reviewers**: PRs do not require third-party approval.
- **All merge decisions are made by the maintainer**: This project does not provide independent audit/sign-off and does not claim to.
- **External contributors** do not hold write permissions and cannot push directly to protected branches; all external changes enter through Pull Requests.

**Known boundary of this model**: Merge quality depends on the maintainer's review, without second-person cross-verification. This fits open-source engineering tooling and community collaboration, not regulated compliance audits or third-party engineering sign-off.

### Current Governance Constraints (Recorded Transparently)

- The `main` ruleset uses `required_approving_review_count = 0` (the expected setting for a single-maintainer repository).
- In the upstream governance baseline, `bypass_actors` containing the owner with `bypass_mode = always` is treated as an open blocker: policy, code, docs, and tests treat any non-empty bypass list as non-compliant.
- Remote CAD admission evidence for `bypass_actors` is **not fetched live by CI**—GitHub only returns that field to credentials with write permission on the ruleset. Instead, it uses **offline capture + signed attestation**, while CI performs read-only verification. See [`docs/architecture/governance-attestation.md`](docs/architecture/governance-attestation.md).
- **The attestation is self-signed by the maintainer**, with the public trust root stored in this repository. It provides tamper-evident audit logging, **not independent audit, independent approval, or dual review**.
- Repository variable `GOVERNANCE_TRUST_ROOT_ANCHOR` provides a second anchor outside repository files to prevent wholesale replacement of public key + log + attestation, though a repository admin can still edit both.
- `.github/CODEOWNERS` declares owners for governance-sensitive paths, with `require_code_owner_review = false` (enabling it on a single-maintainer repo would deadlock self-authored PRs).
- `test-and-build` runs `node --test tests/test_cad_ci_guard.cjs` and `node scripts/ci/check_governance_drift.cjs` to make governance changes explicit in diffs.
- **Do not claim independent approval or enforced remote CAD CI gates** unless those ruleset changes have been completed and verified.

See [`docs/architecture/governance-bypass-remediation.md`](docs/architecture/governance-bypass-remediation.md) for the minimal remediation plan, acceptance criteria, and rollback steps.

### Maintainers: Recapture Attestation After Ruleset Changes

Any ruleset edit changes `updated_at` and both digests (`policy_digest` / `snapshot_digest`), invalidating prior attestations. After updating rulesets, re-capture locally and commit the updated attestation with the PR:

```bash
GH_TOKEN="$(gh auth token)" node scripts/ci/capture_governance_attestation.cjs --verify
```

The capture script refuses to sign non-compliant states by default (exits non-zero without writing). For diagnostic recording only, `--allow-noncompliant` writes an artifact marked `compliant: false`, which will never pass admission.

After modifying the trust root or attestation, also run `node scripts/ci/check_governance_drift.cjs --update` and commit the updated manifest; otherwise `test-and-build` will fail on drift detection.

Private signing keys must remain strictly on the local machine (`%USERPROFILE%\.cad-governance\`) and must never be committed or placed in CI.

## How to Contribute

### Reporting Bugs

If you encounter a bug, please open an Issue including:

- SolidWorks version (e.g., SolidWorks 2024 SP0.1 / 2026 SP1.1)
- Python version
- Operating system version
- Full error message and stack trace
- Minimal reproduction steps

### Requesting Features

If you have an idea for a new capability or improvement:

1. Check existing Issues to avoid duplicates.
2. Open a new Issue describing the proposal.
3. Explain the engineering workflow, expected inputs/outputs, and acceptance criteria.

### Submitting Code

1. **Fork and clone the repository**
   ```bash
   git clone https://github.com/<your-username>/solidworks-stv-skill.git
   cd solidworks-stv-skill
   ```

2. **Create a feature branch**
   ```bash
   git checkout -b feature/your-feature-name
   ```

3. **Write code**
   - Follow existing code style and conventions.
   - Write clear comments and docstrings in **English** (for Vietnamese STV mechanical standards text inside `standards/`, follow `standards/SKILL.md`).
   - Ensure compatibility with SolidWorks 2024+ (and SolidWorks 2026 where applicable); see "Additional Requirements for CAD Changes" below.

4. **Test**
   - Run the offline test suite (`python -m pytest -q`) and Node tests (`node --test tests/test_install_safety.cjs`).
   - Test CAD behavior live in SolidWorks when modifying COM/modeling/drawing code.
   - Verify no regressions in existing functions or contracts.

5. **Commit**
   ```bash
   git add .
   git commit -m "feat: concise description of your change"
   ```

6. **Push and open a Pull Request**
   ```bash
   git push origin feature/your-feature-name
   ```
   Then open a Pull Request on GitHub.

## PR Review & Merge Criteria

The following standards apply equally to internal and external Pull Requests.

### 1. Pre-Submission Checklist

- Branch from the **latest `main`** to avoid stale-branch false passes.
- **One PR, one concern**: do not mix unrelated features, bug fixes, refactors, and formatting sweeps in a single PR.
- Avoid unrelated formatting churn that increases review overhead.
- Breaking changes (public function signature changes, default behavior changes, removed capabilities) must be explicitly marked `BREAKING` in the PR title and description.

### 2. Required PR Description Sections

| Section | Requirement |
| --- | --- |
| Problem / Motivation | What problem is being solved, reproduction conditions, linked Issue number |
| Solution Summary | What changed, why this approach was chosen, and why alternatives were rejected |
| Scope of Impact | Whether production gates (Review / Verification / Execution Core), dependencies, export formats, or config files are affected |
| Backward Compatibility | Impact on existing callers; whether default-argument behavior remains unchanged |
| Rollback Plan | How to revert safely if regressions appear, and whether data migration is needed |
| Test Evidence Paths | Actual paths to offline test runs and live CAD acceptance evidence |

PRs missing required details may be returned for completion before code review.

### 3. Test Evidence Requirements

**Offline Tests (Required)**

- Run `python -m pytest -q` locally before submitting; all tests must pass.
- New or modified functionality must include tests (documentation-only or comment-only changes are exempt, noted in the PR description).
- Do not delete fault-injection tests or weaken assertions just to make tests pass.

**Live CAD Testing (Required for CAD Behavior Changes)**

- Explicitly state the SolidWorks version tested (e.g., **SolidWorks 2024** / **SolidWorks 2026**).
- Clearly distinguish **real execution** from **synthetic / mock** runs. Mock results do not count as live-machine acceptance and must not be used to claim `verified` status.
- Write evidence into a **new isolated directory**; never overwrite historical evidence directories.

### 4. CI Checks

- PRs must pass the `test-and-build` status check (required check on `main`).
- `test-and-build` aggregates five parallel jobs so any failure reports `failure` rather than `skipped`:

  | Job | Coverage |
  | --- | --- |
  | `governance-gate` | `node --test tests/test_cad_ci_guard.cjs` (93 checks) and `check_governance_drift.cjs` (10 governance-sensitive files) |
  | `python-tests` | Full `pytest` suite, skill / MCP / release contract validation |
  | `frontend-tests` | Workbench dependency install, startup diagnostics, frontend tests, and build |
  | `rust-tests` | `cargo fmt -- --check`, `cargo test`, `cargo clippy -- -D warnings` |
  | `package-build` | Packaging, updater contract validation, portable and installer E2E |

- This workflow structure is locked by `tests/test_release_workflow_contract.py` (removing `merge_group`, renaming required checks, omitting job dependencies, dropping `timeout-minutes`, or discarding first-attempt E2E diagnostics fails the contract test).
- Required checks enforce branch synchronization with `main` (`strict_required_status_checks_policy = true`).
- **When editing `scripts/ci/`, `.github/workflows/`, `tests/test_cad_ci_guard.cjs`, `docs/architecture/evidence/`, or the trust root**, run `node scripts/ci/check_governance_drift.cjs --update` and commit `.github/governance-sensitive-manifest.json`.
- **Local passes do not replace CI passes.** When results diverge, investigate against CI.
- E2E tests allow **1 retry** for WebView2/CDP startup races; first-attempt diagnostics are uploaded as `release-output/e2e-diagnostics.attempt1.*` (`if: always()`). Persistent failures still fail the job.
- **Live CAD testing is not a hosted CI prerequisite**: hosted GitHub runners do not have SolidWorks installed, and `Windows CAD Regression` is manual (`workflow_dispatch`, non-required). Live CAD evidence is recorded locally by the maintainer.

### 4.1 Merge Process & Independent Review Boundaries

**External Contributor PRs**:

1. Contributor forks and opens a PR.
2. Maintainer manually reviews code, test evidence, and blast radius.
3. `test-and-build` must genuinely pass (no local-only substitution).
4. Maintainer merges and tracks follow-up regressions.

**Maintainer Self-Authored PRs (Transparent Disclosure)**:

- Under single-maintainer governance, self-authored PRs cannot receive independent third-party approval and must not be claimed as independently audited.
- Include a self-review checklist and test output in the PR description.
- **Never** use `bypass_actors`, force-push over protected checks, disable rulesets, or skip failing checks to merge. The only exception is verified CI infrastructure outage, which must be documented explicitly.

**Merge Queue Status**:

- Personal (`User`) repositories on GitHub do not support the `merge_queue` ruleset rule (available only on `Organization` accounts).
- Workflows already declare the `merge_group` trigger so merge queues can be enabled without workflow changes if moved to an organization.
- Meanwhile, `strict_required_status_checks_policy = true` ensures `refs/pull/N/merge` is verified against the latest `main`.

**Stacked PR Discipline**:

- PRs targeting another feature branch rather than `main` are not guarded by `main`'s required checks. When merging stacked PRs, rebase/retarget each subsequent layer onto `main` and wait for a fresh green `test-and-build` before merging.

### 5. Code Review Dimensions

1. **Correctness**: Sound logic and proper handling of edge cases (nulls, bounds, concurrency, COM disconnects).
2. **Compatibility**: Backward compatibility; unchanged default-argument behavior.
3. **Safety Boundaries**: No weakened validation, no masking failures as success, no auto-approval or review-bypass paths.
4. **Maintainability**: Consistent style, readable structure, and accurate docstrings.
5. **Evidence Quality**: Tests cover modified behavior; live CAD evidence is reproducible and traceable to raw artifacts.
6. **Practical Value**: Solves a real engineering or automation problem aligned with the project scope.

### 6. Rejection / Changes-Requested Criteria

A PR will **not be merged** if any of the following apply:

- Fails `test-and-build` or introduces CI regressions.
- Treats tool-call return success as task completion, or marks unverified capabilities as `verified`.
- Deletes, comments out, or weakens existing tests or fault-injection checks to make CI pass.
- Weakens production gates (`scripts/sw_review.py`, `scripts/core/verification.py`, `scripts/core/execution.py`).
- Introduces review bypasses, automatic approvals, or configurable check skips.
- Overwrites, alters, or deletes historical evidence directories.
- Bundles unrelated changes into a single PR without splitting.
- Missing required PR description details after request.

Changes will be requested for unclear naming/comments, missing boundary checks, insufficient test coverage, or out-of-sync documentation.

### 7. Additional Requirements for CAD Changes

Changes touching modeling, assemblies, mates, exports, interference detection, or travel verification must also specify:

- **Version & Backend**: Exact SolidWorks version, COM ProgID (e.g., `SldWorks.Application.32` / `SldWorks.Application.34`), and whether an isolated instance was used.
- **Native Geometry Evidence**: Native B-Rep / feature tree / mate readback—**bounding boxes alone do not prove geometric correctness**.
- **Interference & Contact**: Real interference detection API calls; intentional zero-volume touching contact must be separated from volumetric penetration.
- **Final State & Cleanup**: Readback results after save/close/reopen, plus verification of leftover CAD processes or open documents.
- **Unverified Scope Statement**: Explicitly list what was **not** verified (e.g., interactive dragging, continuous sweeps, contact dynamics, loads, Motion Study, manufacturing release).
- **No Extrapolation**: Static-case pass ≠ verified motion; local machine pass ≠ remote CI pass.

### 8. Desktop End-to-End Tests (`ai_team/`)

`ai_team/` contains real browser/desktop E2E scripts for CAD Studio (Tauri + React). They are **not collected by `pytest`** and are not executed by default `npm test`; run them manually.

**Common Prerequisites (missing any item causes environment failure, not a code bug):**

1. Install frontend dependencies and build: `cd apps/workbench-ui && npm ci && npm run build`
   (Scripts load Playwright from `apps/workbench-ui/node_modules/playwright` and serve `apps/workbench-ui/dist`).
2. Install Chromium: `cd apps/workbench-ui && npx playwright install chromium`
3. Execute from the **repository root** (scripts resolve root via `path.resolve(__dirname, "..")`).

| Script | What It Verifies | Extra Prerequisite | Est. Time |
| --- | --- | --- | --- |
| `release-portable-e2e.cjs` | Portable bundle launch and diagnostic artifacts | Run `scripts/build_windows_release.ps1` first (`release-output/`) | 3–8 min |
| `nsis-install-e2e.ps1` | NSIS install/uninstall and upgrade path | Same as above, plus Administrator privileges | 5–15 min |
| `delivery-gate-e2e.cjs` | Delivery gates, version ledger, responsive layout | Frontend built | 1–3 min |
| `preview-viewport-e2e.cjs` | JS preview manifest, DXF Worker, layer panel, non-blank canvas | Frontend built | 1–3 min |
| `workbench-e2e-final.cjs` | Full workbench workflow | Frontend built + Tauri binary | 3–8 min |
| `provider-ui-e2e.cjs` | Agent Provider configuration UI | Frontend built | 2–5 min |
| `ui-layout-check.cjs` | Layout screenshot check (outputs to `ai_team/ui_review/`) | Frontend built | 1–2 min |

```powershell
# Typical sequence
cd apps/workbench-ui; npm ci; npm run build; npx playwright install chromium; cd ../..
node ai_team/delivery-gate-e2e.cjs
node ai_team/preview-viewport-e2e.cjs
```

`ai_team/*` is ignored by default in `.gitignore`, allowlisting only the 7 scripts above. Add new scripts to the allowlist if committing them.

## Coding Conventions

### Python Style

- 4-space indentation
- `snake_case` for functions and variables
- `PascalCase` for classes
- `UPPER_CASE` for constants
- Clear **English** comments and docstrings

### Documentation Style

- Every public function should include a docstring in **English**.
- Document parameters, units (meters vs millimeters), and return values.

Example:

```python
def extrude_boss(model, sketch_name, depth, direction=True, merge=True):
    """Create a Boss-Extrude feature from a sketch.

    Args:
        model: Active IModelDoc2 instance.
        sketch_name: Target sketch name (e.g., "Sketch1").
        depth: Extrusion depth in meters (use mm(value)).
        direction: True for forward direction.
        merge: True to merge with existing solid bodies.

    Returns:
        Created IFeature object, or None on failure.
    """
    # Implementation...
```

### Commit Message Convention

Use clear English Conventional Commits:

- `feat: add new capability or tool`
- `fix: resolve bug or regression`
- `docs: update documentation or references`
- `refactor: restructure code without changing behavior`
- `test: add or update tests`
- `chore: maintenance, tooling, or localization updates`

## Repository Structure

```text
solidworks-stv-skill/
├── .agents/skills/      # Antigravity workspace skills (live modeling & router)
├── mcp-server/          # Local stdio / streamable-http MCP server
├── scripts/             # Core Python COM, STV drawing, review, and CLI modules
│   ├── sw_connect.py    # Connection & document management
│   ├── sw_part.py       # Part modeling APIs
│   ├── sw_assembly.py   # Assembly & Mate APIs
│   ├── sw_drawing.py    # Engineering drawing APIs
│   ├── sw_drawing_stv.py# STV 2026 (TCVN/ISO) drawing builder & PyMuPDF audit
│   ├── sw_live_mcp_tools.py # 12 feature-level live 3D/2D MCP tools
│   └── sw_export.py     # Multi-format file export APIs
├── standards/           # STV Mechanical Standard (TCVN/ISO) git submodule
├── subskills/           # Specialized domain subskills
├── references/          # API and engineering workflow references
├── examples/            # Runnable scripts and data-driven samples
├── tests/               # Offline pytest suite and live CAD regression scripts
├── README.md            # Project overview and quick start
└── CONTRIBUTING.md      # This file
```

## Adding a New Capability

To add a new SolidWorks API wrapper or workflow:

1. Implement the wrapper in the appropriate `scripts/sw_*.py` module.
2. Register the capability tier and limitations in `capabilities.yaml` (never mark unverified capabilities as `verified`).
3. Add offline unit tests in `tests/` and update `references/` documentation.
4. Add a minimal usage example in `examples/` and update `README.md` if user-facing.

## Need Help?

- Browse [references/](./references/) for API guides and troubleshooting.
- Check [examples/](./examples/) for working scripts.
- Open an Issue for questions or bug reports.
- Consult the [SolidWorks API Documentation](https://help.solidworks.com/2024/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks_namespace.html).

## Code of Conduct

- Be respectful and constructive toward all contributors.
- Keep feedback technical, objective, and verifiable.
- Focus on engineering reliability and maintainability.

Thank you for contributing!
