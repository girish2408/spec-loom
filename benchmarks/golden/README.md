# Golden fixture projects

Small, fixed requests whose compiled graph and simulated run must not change by accident. `tests/test_golden.py`
compiles each one and checks its expectations; one is run end to end in the simulated harness (metrics + retro).
Real-model runs of the same fixtures are the benchmark (`benchmarks/run.py`). Add a fixture when you fix a bug that a
fixture would have caught.
