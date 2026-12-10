"""Key bookkeeping: the unimplemented list is a ratchet (it may only shrink) and must be empty by phase end."""
from pathlib import Path

import pytest

from polyglot import gen_hw

HERE = Path(__file__).resolve().parent


def _keys(name: str) -> list[str]:
    return [x for x in (HERE / name).read_text().splitlines() if x and not x.startswith("#")]


def test_unimplemented_ratchet():
    """A key in the unimplemented list that is not in the committed baseline is a regression (new model
    snapshot key without RTL, or an RTL key dropped). A baseline entry that is no longer unimplemented
    must be deleted from the baseline in the same commit: the list shrinks, never silently."""
    cur, base = set(gen_hw.unimplemented_keys()), set(_keys("unimplemented_baseline.txt"))
    assert not cur - base, f"new unimplemented keys (not in unimplemented_baseline.txt): {sorted(cur - base)}"
    assert not base - cur, (f"keys now implemented or gone: remove them from unimplemented_baseline.txt "
                            f"(ratchet): {sorted(base - cur)}")


@pytest.mark.xfail(strict=True, reason="phase 2 is not done: keys get implemented by R3-R7; remove the marker at R7")
def test_phase_end_all_keys_implemented():
    assert gen_hw.unimplemented_keys() == []
