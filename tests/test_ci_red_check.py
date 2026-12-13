"""DO NOT MERGE: a deliberately failing test, to prove the backend CI check goes red (BE-30)."""


def test_ci_goes_red():
    assert False, "deliberate CI failure (BE-30 check)"
