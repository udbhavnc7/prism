# Contributing to PRISM

Start with a small issue describing the user workflow, the current result and what should change. Use synthetic data when reporting analytical or privacy bugs. For a numerical change, include a small example with hand-calculated expected values.

Follow the local setup in the README. Run `python -m pytest -q`, `python benchmarks/run_benchmark.py`, and, in `web/`, `npm ci` and `npm run build`. Run `docker compose up --build --wait -d` for deployment changes. Open a pull request against `master` with the reason for the change and the checks you ran. Include provenance and license notices for contributed assets or dependencies. [Setup and verification](README.md)

The production image and CI install hash-verified Python runtime dependencies from `requirements-runtime.txt`. Regenerate this file when updating a runtime dependency and commit it alongside `pyproject.toml`. From the repository root, run:

```sh
uv pip compile pyproject.toml --universal --python-version 3.12 --generate-hashes --no-annotate --no-header --default-index https://pypi.org/simple --output-file requirements-runtime.txt
```

Report vulnerabilities privately to the maintainer before including sensitive details in an issue. [Security policy](SECURITY.md)
