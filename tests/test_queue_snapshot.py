"""Exercise the offline queue example without Airtable configuration."""

from pathlib import Path
from runpy import run_path
from unittest.mock import patch

from src.dead_letter_queue import DeadLetterQueue


def test_offline_snapshot_reports_work_to_review(capsys):
    example = Path(__file__).resolve().parents[1] / "examples" / "queue_snapshot.py"
    assert example.is_file(), "The offline queue example is missing"
    with (
        patch("dotenv.load_dotenv", side_effect=AssertionError("Read .env")),
        patch("os.getenv", side_effect=AssertionError("Read environment")),
        patch(
            "src.airtable_client.AirtableClient.__init__",
            side_effect=AssertionError("Live client"),
        ),
        patch("requests.Session.request", side_effect=AssertionError("Network request")),
        patch.object(
            DeadLetterQueue, "summary", autospec=True, side_effect=DeadLetterQueue.summary
        ) as summary,
    ):
        run_path(str(example), run_name="__main__")

    summary.assert_called_once()
    assert capsys.readouterr().out.splitlines() == [
        "Form submissions: 6",
        "Review: 2 pending, 1 unknown status",
        "Processing: 1 | Retried: 1 | Resolved: 1",
        "Retry marks across all statuses: 3 (not confirmed runs)",
    ]
