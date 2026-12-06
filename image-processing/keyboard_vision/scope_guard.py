"""Fail-closed scope checks for keyboard candidate multiplicity."""

MULTIPLE_KEYBOARD_CANDIDATES = "multiple_keyboard_candidates"


def scope_rejection(candidate_count: int) -> str | None:
    """Reject ambiguous multi-candidate outputs without choosing a target.

    A single model candidate does not prove that the source image contains only
    one physical keyboard; this check only handles observable multiplicity.
    """
    return MULTIPLE_KEYBOARD_CANDIDATES if candidate_count > 1 else None
