"""Lockstep test setup: Hypothesis profiles (HYPOTHESIS_PROFILE=default|ci|slow) and a summary line."""
import os

from hypothesis import HealthCheck, settings

_SUPPRESS = [HealthCheck.too_slow, HealthCheck.data_too_large, HealthCheck.filter_too_much]
settings.register_profile("default", max_examples=30, deadline=None, suppress_health_check=_SUPPRESS)
settings.register_profile("ci", max_examples=200, deadline=None, suppress_health_check=_SUPPRESS)
settings.register_profile("slow", max_examples=1500, deadline=None, suppress_health_check=_SUPPRESS)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))


def pytest_terminal_summary(terminalreporter):
    from polyglot import gen_hw
    n_impl, n_skip = len(gen_hw.dbg_implemented()), len(gen_hw.unimplemented_keys())
    terminalreporter.write_line(
        f"lockstep: {n_impl} debug keys compared per clk, {n_skip} snapshot keys SKIPPED (no RTL yet; "
        f"listed in test/lockstep/unimplemented_keys.txt)")
