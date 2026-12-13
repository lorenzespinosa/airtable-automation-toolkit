"""Unit tests for DeadLetterQueue."""

import json
from copy import deepcopy
from unittest.mock import MagicMock, call, patch

import pytest

from src.dead_letter_queue import DeadLetterQueue


@pytest.fixture
def dlq():
    """Create a DLQ instance with mocked client."""
    with patch("src.dead_letter_queue.AirtableClient") as MockClient:
        instance = MockClient.return_value
        queue = DeadLetterQueue(base_id="appTEST", api_key="patTEST", table_name="DLQ")
        queue._mock_client = instance
        yield queue


class TestEnqueue:
    def test_enqueue_creates_record(self, dlq):
        dlq._mock_client.create_record.return_value = {
            "id": "recDLQ1",
            "fields": {"Source": "test", "Status": "Pending"},
        }

        result = dlq.enqueue(
            source="n8n-webhook",
            error="Connection timeout",
            payload={"lead_id": 123},
        )

        assert result["id"] == "recDLQ1"
        call_args = dlq._mock_client.create_record.call_args
        fields = call_args[0][1]
        assert fields["Source"] == "n8n-webhook"
        assert fields["Error"] == "Connection timeout"
        assert fields["Status"] == "Pending"
        assert fields["RetryCount"] == 0
        assert json.loads(fields["Payload"]) == {"lead_id": 123}

    def test_enqueue_with_extra_fields(self, dlq):
        dlq._mock_client.create_record.return_value = {"id": "recDLQ2", "fields": {}}

        dlq.enqueue(
            source="test",
            error="err",
            payload={},
            extra_fields={"Priority": "High"},
        )

        call_args = dlq._mock_client.create_record.call_args
        fields = call_args[0][1]
        assert fields["Priority"] == "High"


class TestDequeue:
    def test_dequeue_returns_oldest_pending(self, dlq):
        record = {"id": "recOLD", "fields": {"Status": "Pending", "Source": "test"}}
        dlq._mock_client.list_records.return_value = [record]
        dlq._mock_client.update_record.return_value = {
            "id": "recOLD",
            "fields": {"Status": "Processing"},
        }

        result = dlq.dequeue()
        assert result["id"] == "recOLD"

        # Verify it was marked as Processing
        update_args = dlq._mock_client.update_record.call_args
        assert update_args[0][2]["Status"] == "Processing"

    def test_dequeue_empty_queue(self, dlq):
        dlq._mock_client.list_records.return_value = []
        assert dlq.dequeue() is None


class TestRetry:
    def test_retry_increments_count(self, dlq):
        dlq._mock_client.get_record.return_value = {
            "id": "rec1",
            "fields": {"RetryCount": 2, "Status": "Processing"},
        }
        dlq._mock_client.update_record.return_value = {
            "id": "rec1",
            "fields": {"RetryCount": 3, "Status": "Retried"},
        }

        result = dlq.retry("rec1")
        update_args = dlq._mock_client.update_record.call_args
        fields = update_args[0][2]
        assert fields["RetryCount"] == 3
        assert fields["Status"] == "Retried"


class TestResolve:
    def test_resolve_sets_status(self, dlq):
        dlq._mock_client.update_record.return_value = {
            "id": "rec1",
            "fields": {"Status": "Resolved"},
        }

        dlq.resolve("rec1")
        update_args = dlq._mock_client.update_record.call_args
        assert update_args[0][2]["Status"] == "Resolved"


class TestListPending:
    def test_list_pending(self, dlq):
        dlq._mock_client.list_records.return_value = [
            {"id": "rec1", "fields": {"Status": "Pending"}},
            {"id": "rec2", "fields": {"Status": "Pending"}},
        ]

        result = dlq.list_pending()
        assert len(result) == 2

        # Verify correct filter was used
        call_args = dlq._mock_client.list_records.call_args
        assert "Pending" in call_args[1].get("filter_formula", call_args[0][0] if call_args[0] else "")


class TestSummary:
    def test_counts_states_and_retries_without_exposing_or_changing_records(self, dlq):
        records = [
            {"id": "row1", "fields": {"Status": "Pending", "Payload": "not JSON"}},
            {"fields": {"Status": "Processing", "Error": "timeout"}},
            {"fields": {"Status": "Retried", "RetryCount": 3}},
            {"fields": {"Status": "Resolved", "RetryCount": 2}},
            {"fields": {"Status": "Pending", "RetryCount": 0}},
        ]
        original = deepcopy(records)
        dlq._mock_client.list_records.return_value = records

        assert dlq.summary() == {
            "total": 5,
            "by_status": {
                "Pending": 2,
                "Processing": 1,
                "Retried": 1,
                "Resolved": 1,
                "Unknown": 0,
            },
            "total_retries": 5,
        }
        assert records == original
        assert dlq._mock_client.method_calls == [
            call.list_records("DLQ", fields=["Status", "RetryCount"])
        ]

    def test_empty_queue_has_zero_counts(self, dlq):
        dlq._mock_client.list_records.return_value = []

        assert dlq.summary() == {
            "total": 0,
            "by_status": {
                "Pending": 0,
                "Processing": 0,
                "Retried": 0,
                "Resolved": 0,
                "Unknown": 0,
            },
            "total_retries": 0,
        }

    def test_counts_records_beyond_first_page(self):
        queue = DeadLetterQueue(base_id="test", api_key="test")
        first = MagicMock(status_code=200)
        first.json.return_value = {
            "records": [{"fields": {"Status": "Pending"}} for _ in range(100)],
            "offset": "next",
        }
        second = MagicMock(status_code=200)
        second.json.return_value = {
            "records": [{"fields": {"Status": "Retried", "RetryCount": 4}}]
        }
        with patch("requests.Session.request", side_effect=[first, second]) as request:
            result = queue.summary()

        assert request.call_args.kwargs["params"]["offset"] == "next"
        assert result["total"] == 101
        assert result["by_status"]["Pending"] == 100
        assert result["by_status"]["Retried"] == 1
        assert result["total_retries"] == 4

    def test_unexpected_status_and_invalid_counts_do_not_distort_totals(self, dlq):
        dlq._mock_client.list_records.return_value = [
            {"fields": {}},
            {"fields": {"Status": "Custom", "RetryCount": 2.0}},
            {"fields": {"Status": "", "RetryCount": None}},
            {"fields": {"Status": "Pending", "RetryCount": -1}},
            {"fields": {"Status": "Pending", "RetryCount": 1.5}},
        ]

        result = dlq.summary()

        assert result["total"] == 5
        assert result["by_status"]["Unknown"] == 3
        assert result["by_status"]["Pending"] == 2
        assert result["total_retries"] == 2


class TestGetPayload:
    def test_get_payload_parses_json(self, dlq):
        dlq._mock_client.get_record.return_value = {
            "id": "rec1",
            "fields": {"Payload": '{"lead_id": 42, "name": "Test"}'},
        }

        payload = dlq.get_payload("rec1")
        assert payload["lead_id"] == 42
        assert payload["name"] == "Test"

    def test_get_payload_empty(self, dlq):
        dlq._mock_client.get_record.return_value = {
            "id": "rec1",
            "fields": {},
        }

        payload = dlq.get_payload("rec1")
        assert payload == {}
