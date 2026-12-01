# Bootstrap config test evidence
Specification commit: 535d29c2eea2a5c6b5b20cdb9af2c1731ecebb70.
Exact files reproduced in a temporary Linux directory and verified with git hash-object against remote tree:
- src/landwatch/config.py: 0eeed183c6db30e6e29d9d14c8971ba9174ad50d
- tests/test_config.py: 5cd17f01b82b1355d654bfbe56204ca66193aea6
- configs/prototype.yaml: d07b3ec986a5236ca023440ea52662dea2e0e360
Environment: Python 3.13.5, Pydantic 2.13.5, PyYAML 6.0.3. Command: PYTHONPATH=src python -m pytest -q tests/test_config.py
Observed result: 9 passed in 0.09s, exit 0. This is a partial bootstrap configuration test only; Python 3.11 is the required target. Full locked dependency environment, doctor, lint, native Windows/Linux 3.11 runtime, CRS, acquisition and actual model testing remain NOT_RUN. M0 is not complete.
