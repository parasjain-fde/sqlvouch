"""Marks for tests written before the feature they describe.

Only NotImplementedError counts as an expected failure, so a mistake in a test still fails.
The marks are strict: once the feature works, the test fails until its mark is removed.
"""

import pytest

step_4 = pytest.mark.xfail(strict=True, raises=NotImplementedError, reason="built in step 4 (returns=)")
