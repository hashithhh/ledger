"""Non-evidence identities shared by the thin CLI, import API and owner runners."""

REHEARSAL_LABEL = "FAKE-LABELLED REHEARSAL - NOT EVIDENCE"
REHEARSAL_WORKLOAD = "perf-decode-rehearsal-v1"


class RehearsalNotEvidence(ValueError):
    """A retained non-evidence marker was supplied to an evidence input boundary."""


def refuse_rehearsal(value):
    """Reject retained rehearsal markers, including extracted snapshots and journal rows.

    This is an accidental-import guard, not authentication against fabricated provenance.
    """
    if isinstance(value, dict):
        if value.get("rehearsal") is True:
            raise RehearsalNotEvidence("rehearsal artifacts are not accepted as performance evidence")
        for item in value.values():
            refuse_rehearsal(item)
    elif isinstance(value, list | tuple):
        for item in value:
            refuse_rehearsal(item)
    elif isinstance(value, str) and (REHEARSAL_LABEL in value or value == REHEARSAL_WORKLOAD):
        raise RehearsalNotEvidence("rehearsal artifacts are not accepted as performance evidence")
