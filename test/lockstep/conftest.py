"""Lockstep test setup.

Hypothesis profiles (HYPOTHESIS_PROFILE=default|ci|nightly): no health check is suppressed (fix the strategy
instead). ``ci`` is derandomized (same examples every run, failures print a reproduce blob); ``default`` and
``nightly`` are random, ``nightly`` with many more examples (local use).
At the end of a session that ran the lockstep tests, every implemented debug key must have taken more than one
RTL value (harness.coverage_gaps) or be listed in constant_until.txt.
"""
import os

from hypothesis import settings

settings.register_profile("default", max_examples=30, deadline=None)
settings.register_profile("ci", max_examples=200, deadline=None, derandomize=True, print_blob=True)
settings.register_profile("nightly", max_examples=2000, deadline=None, print_blob=True)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))

MIN_RUNS_FOR_COVERAGE = 20  # a partial run (-k one test) must not trip the coverage assertion


def pytest_sessionfinish(session, exitstatus):
    import harness
    if harness.RUNS >= MIN_RUNS_FOR_COVERAGE:
        gaps = harness.coverage_gaps()
        session.config._lockstep_gaps = gaps
        if gaps and session.exitstatus == 0:
            session.exitstatus = 1


def pytest_terminal_summary(terminalreporter, config):
    from polyglot import gen_hw
    n_impl, n_skip = len(gen_hw.dbg_implemented()), len(gen_hw.unimplemented_keys())
    terminalreporter.write_line(
        f"lockstep: {n_impl} debug keys compared per clk, {n_skip} snapshot keys SKIPPED (no RTL yet; "
        f"listed in test/lockstep/unimplemented_keys.txt, ratchet in unimplemented_baseline.txt)")
    gaps = getattr(config, "_lockstep_gaps", None)
    if gaps:
        terminalreporter.write_line("COVERAGE FAILURE: implemented keys that never changed value "
                                    "(add stimulus or list in constant_until.txt): " + ", ".join(gaps), red=True)
    elif gaps is not None:
        terminalreporter.write_line("lockstep coverage: every implemented key took more than one value "
                                    "(or is allowlisted in constant_until.txt)")
