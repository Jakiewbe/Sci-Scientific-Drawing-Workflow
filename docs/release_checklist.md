# SciDrawing Release Checklist (`0.5.1`)

> **Human-Approval Gate**: Creating a GitHub Release, pushing git tags (`git push`), or uploading packages to PyPI / TestPyPI are external writes and **must only be executed after explicit human confirmation**.

## 1. GitHub Repository Metadata

- **Repository About (one-liner, <= 160 chars)**:
  `End-to-end scientific figure creation for AI coding agents: 2D/2.5D/3D assets, anchor-bound editable SVG/PPTX, and strict 5-format publication delivery.`
- **Suggested GitHub Topics**:
  `scientific-illustration`, `scientific-figures`, `ai-agent`, `mcp`, `svg`, `pptx`, `blender`, `nature-figures`, `academic-publishing`, `python`, `figure-ir`, `reproducible-research`

## 2. Pre-Release Local Verification Commands

Run all checks from a clean repository root before tagging:

```powershell
# 1. Verify clean working tree and exact version metadata
git status --short
python -c "import sci_fig; print(sci_fig.__version__)"

# 2. Build sdist + wheel cleanly
python -m pip install --upgrade build twine
python -m build
python -m twine check --strict dist/*.whl dist/*.tar.gz

# 3. Core-only isolated wheel smoke test (no scipy/trimesh/ase/scikit-image/Blender)
#    Verifies MCP core (8 tools) / full (28 tools), 11 skills + 1 schema (12 resources), zero host-path leaks,
#    and quickstart 2.5D strict delivery on the lightweight core install alone.
python -m venv .venv_core_smoke
.venv_core_smoke/Scripts/python.exe -m pip install dist/sci_drawing_workflow-0.5.1-py3-none-any.whl
.venv_core_smoke/Scripts/scidrawing.exe probe --redact-paths
.venv_core_smoke/Scripts/python.exe tests/release_wheel_smoke.py
.venv_core_smoke/Scripts/python.exe examples/quickstart_agent_2d/generate.py
.venv_core_smoke/Scripts/scidrawing.exe deliver examples/quickstart_agent_2d/flow.yaml --out build/core_smoke --journal nature_double --strict
Remove-Item -Recurse -Force .venv_core_smoke, build/core_smoke

# 4. Install full extras + pytest for the complete regression suites (vs. core-only smoke above)
python -m pip install -e ".[full,dev]"

# 5. Run focused release & contract test gates (0 failed, 0 skipped in .[full,dev])
pytest tests/test_m2_core_dependency_split.py tests/test_release_030.py tests/test_phase35_release_readiness.py tests/test_phase39_deep_open_framework.py tests/test_m1_skill_budget.py

# 6. Full automated regression suite (57 stages; omit --skip-qa for live Chrome + PowerPoint COM QA)
python tests/run_regression.py --skip-qa

# 7. Seal release artifacts (SHA-256 manifest for dist/ wheels & sdist)
verify-gate artifact-seal dist/
```

## 3. Release & Publish Checklist (Requires Explicit Human Approval)

- [ ] Confirm `pyproject.toml`, `sci_fig/__init__.py`, `CHANGELOG.md`, `README.md`, and `README_EN.md` all report version `0.5.1`.
- [ ] Confirm zero untracked temp files (`build/`, `dist/`, `*.tmp`) remain in git tracking.
- [ ] Confirm no private/unpublished data, credentials, or local machine paths appear in tracked files or wheel contents (`unzip -l dist/*.whl`).
- [ ] Confirm `LICENSE` (MIT) and `sci_fig/backends/_blender_worker.py` (GPL-3.0-or-later subprocess boundary) notices match `pyproject.toml`.
- [ ] *(After human confirmation)* Push release commit and annotated tag `v0.5.1` to GitHub.
- [ ] *(After human confirmation)* Draft GitHub Release `v0.5.1` from `CHANGELOG.md` and attach sealed `dist/*` artifacts.
- [ ] *(After human confirmation)* Publish to PyPI via **one** of:
  - **GitHub Actions OIDC (`workflow_dispatch`, recommended)**: Manually trigger `Publish to PyPI` (`.github/workflows/publish-pypi.yml`) with both `tag = v0.5.1` and `commit_sha = <merged-v0.5.1-commit-sha>` (the exact 40-char SHA of the merged `v0.5.1` tag commit on `main`). Creating a GitHub Release **never** auto-publishes to PyPI. The workflow checks out immutable `refs/tags/v0.5.1`, enforces `HEAD` and tag commit parity against `commit_sha` plus version parity, runs `twine check --strict`, verifies wheel-vs-tag SHA-256 and 4-entrypoint (`scidrawing`, `scidrawing-mcp`, `sci-fig`, `sci-fig-mcp`) parity, runs isolated core-only `tests/release_wheel_smoke.py` and CLI/MCP checks outside the checkout, generates `SHA256SUMS.txt`, and waits for the `pypi` environment approval before OIDC upload.
  - **Local `twine` (optional TestPyPI staging -> PyPI)**: Upload to TestPyPI first (`twine upload --repository testpypi dist/*.whl dist/*.tar.gz`), verify install, then publish to PyPI (`twine upload dist/*.whl dist/*.tar.gz`).

### PyPI Trusted Publisher & GitHub Environment Protection (OIDC)

1. **GitHub Repository Environment (`pypi`)**: Before running `.github/workflows/publish-pypi.yml`, create the GitHub repository Environment named `pypi` and enable **Required reviewers** protection so every publish requires explicit human sign-off.
2. **PyPI Trusted Publisher Settings** (zero stored API tokens; matches `.github/workflows/publish-pypi.yml`):
   - **First-time release (Pending Publisher on PyPI Account -> Publishing -> Add a new pending publisher)**: requires all **5 fields** below (including `PyPI Project Name: sci-drawing-workflow`).
   - **Subsequent releases / existing project (`https://pypi.org/manage/project/sci-drawing-workflow/settings/publishing/`)**: requires only the **4 repository/workflow fields** below (`PyPI Project Name` is implicit on the project's Publishing page).

| PyPI Field | Value | Scope |
| --- | --- | --- |
| **PyPI Project Name** | `sci-drawing-workflow` | Pending Publisher only (5-field form) |
| **Owner** | `Jakiewbe` | Both Pending & Existing Project |
| **Repository name** | `Sci-Scientific-Drawing-Workflow` | Both Pending & Existing Project |
| **Workflow name** | `publish-pypi.yml` | Both Pending & Existing Project |
| **Environment name** | `pypi` | Both Pending & Existing Project |
