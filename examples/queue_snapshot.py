"""Review a synthetic form queue offline with python -m examples.queue_snapshot."""

from src.dead_letter_queue import DeadLetterQueue


class _SampleTable:
    def list_records(self, table, *, fields):
        """Return only the two columns used for triage, never form payloads."""
        return [
            {"fields": {"Status": "Pending", "RetryCount": 0}},
            {"fields": {"Status": "Pending", "RetryCount": 0}},
            {"fields": {"Status": "Processing", "RetryCount": 0}},
            {"fields": {"Status": "Retried", "RetryCount": 2}},
            {"fields": {"Status": "Resolved", "RetryCount": 1}},
            {"fields": {"RetryCount": 0}},  # Blank status on an imported row.
        ]


class _OfflineQueue(DeadLetterQueue):
    def __init__(self):
        self._table = "Form submissions"
        self._client = _SampleTable()


def main() -> None:
    """Show which submissions need review without claiming or retrying any."""
    counts = _OfflineQueue().summary()
    status = counts["by_status"]
    print(f"Form submissions: {counts['total']}")
    print(f"Review: {status['Pending']} pending, {status['Unknown']} unknown status")
    print(
        f"Processing: {status['Processing']} | Retried: {status['Retried']} | "
        f"Resolved: {status['Resolved']}"
    )
    print(f"Retry marks across all statuses: {counts['total_retries']} (not confirmed runs)")


if __name__ == "__main__":
    main()
