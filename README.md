# airtable-automation-toolkit

If a form submission fails on its way to another system, the person following up needs to know which record got stuck. These Python examples use Airtable to show pending work, failed records and a history of changes.

## Which submissions need attention?

From the repository root with [dependencies installed](#quick-start), run the [offline queue snapshot](examples/queue_snapshot.py). It calls `DeadLetterQueue.summary()` on synthetic records in memory. No Airtable account, `.env` file, network access or record changes are needed.

```bash
python -m examples.queue_snapshot
```

```text
Form submissions: 6
Review: 2 pending, 1 unknown status
Processing: 1 | Retried: 1 | Resolved: 1
Retry marks across all statuses: 3 (not confirmed runs)
```

**Next:** Check the two pending submissions against the destination before retrying to avoid duplicates. Investigate the blank status on the imported row. A retry mark does not mean the task ran. A separate worker must run it.

## Who it is for

Developers and operations staff who already move data between tools (forms, CRMs, n8n webhooks) and want failed or pending records in a table that people can read, filter and fix by hand.

## What is implemented and what is not

Implemented and covered by offline unit tests (the Airtable API is mocked):

- `AirtableClient`: list with pagination, get, create, update, delete, batch create/update/delete (10 per request), retry with backoff on 429/5xx and connection errors, a simple request throttle (5 per second by default).
- `DeadLetterQueue`: enqueue a failed payload, list pending items, mark processing, retried or resolved, read the stored payload.
- `AuditLogger`: write and query log rows. Selected email, phone and dashed SSN patterns are masked before writing.
- `StagingSync`: idempotent push by `external_id` with a checksum to skip unchanged rows, pull, conflict check, and a simple source to destination cycle.

Not implemented, add before real use:

- **Formula escaping.** Filter formulas are built by putting values straight into strings (for example `{external_id}='...'`). A value that contains a single quote breaks the filter. Validate or escape values that come from outside.
- **Real locking.** `DeadLetterQueue.dequeue()` reads the oldest pending row and then marks it `Processing`. Two workers can pick the same row. Run one worker, or add your own locking.
- **Retry execution.** `retry()` only sets `Status` to `Retried` and adds 1 to `RetryCount`. It does not re-run the failed work. Your own worker must do that.
- **Complete PII removal.** Masking covers a few common patterns only. It is not a privacy guarantee. Decide what may be logged at all.
- **Tests against a live base.** No test talks to Airtable. Only the live examples need a base with the tables and columns listed in their module docstrings.
- `batch_ops.batch_create()` sends one request per record. Use `AirtableClient.create_records()` for real batching.

## Prerequisites

- Python 3.11 or newer
- For live examples only: an Airtable base and a personal access token with access to it

## Quick start

These steps were run in a clean virtual environment and need no Airtable account:

```bash
git clone https://github.com/lorenzespinosa/airtable-automation-toolkit.git
cd airtable-automation-toolkit
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
python -m pytest
```

All tests should pass offline.

To try the [live failed-record example](examples/dead_letter_demo.py), review the limits above and use a test base. Unlike the offline snapshot, this example writes records.

```bash
cp .env.example .env   # then put your own token and base ID in .env
python -m examples.dead_letter_demo
```

## Usage

```python
from src.airtable_client import AirtableClient

client = AirtableClient(base_id="appXXXXXXXXXX", api_key="patXXXXXXXXXX")

record = client.create_record("Leads", {"Name": "Example Person", "Status": "New"})
pending = client.list_records("Leads", filter_formula="{Status}='New'")
client.update_record("Leads", record["id"], {"Status": "Contacted"})
```

### Dead-letter queue

```python
from src.dead_letter_queue import DeadLetterQueue

dlq = DeadLetterQueue(base_id="appXXX", api_key="patXXX", table_name="DLQ")
dlq.enqueue(source="intake-webhook", error="Timeout", payload={"lead_id": 12345})
pending = dlq.list_pending()
dlq.resolve(record_id="recXXX")
```

To check the backlog without claiming a record, call `summary()` on your queue:

```python
counts = dlq.summary()
print(f"Pending: {counts['by_status']['Pending']} of {counts['total']}")
print(f"Retries marked across all states: {counts['total_retries']}")
```

This reads only `Status` and `RetryCount` across all pages. Missing or unrecognized statuses count as `Unknown`. Retry counts include resolved rows and ignore invalid values. These counts track retry marks, not executions.

### Audit logger

```python
from src.audit_logger import AuditLogger

audit = AuditLogger(base_id="appXXX", api_key="patXXX")
audit.log(
    action="lead_created",
    actor="intake-workflow",
    details={"email": "jane@example.com", "phone": "+15555550123", "ssn": "123-45-6789"},
)
# Details stored as: {"email": "j***@example.com", "phone": "+155***0123", "ssn": "***-**-6789"}
```

### Staging sync

```python
from src.staging_sync import StagingSync

sync = StagingSync(base_id="appXXX", api_key="patXXX", table_name="Staging")
sync.push_to_staging([
    {"external_id": "SRC-001", "name": "Record Alpha", "status": "open"},
    {"external_id": "SRC-002", "name": "Record Beta", "status": "closed"},
])
open_cases = sync.pull_from_staging(filter_formula="{status}='open'")
```

## API reference

### `AirtableClient(base_id, api_key)`

| Method | Description |
|---|---|
| `list_records(table, filter_formula=None, max_records=None, sort=None)` | List records, pagination handled |
| `get_record(table, record_id)` | Get one record |
| `create_record(table, fields)` | Create one record |
| `update_record(table, record_id, fields)` | Partial update (PATCH) |
| `delete_record(table, record_id)` | Delete one record |
| `create_records(table, records)` | Batch create, 10 per request |
| `update_records(table, records)` | Batch update, each item needs `id` and `fields` |
| `delete_records(table, record_ids)` | Batch delete, 10 per request |

### `DeadLetterQueue(base_id, api_key, table_name="DeadLetterQueue")`

| Method | Description |
|---|---|
| `enqueue(source, error, payload)` | Add a failed item |
| `dequeue()` | Read the oldest pending item and mark it `Processing` (not atomic) |
| `retry(record_id)` | Set `Status` to `Retried` and add 1 to `RetryCount` |
| `resolve(record_id)` | Mark an item resolved |
| `list_pending(limit=100)` | List pending items |
| `list_all(status=None, limit=100)` | List items, optional status filter |
| `summary()` | Return `total`, `by_status` and `total_retries` without fetching payloads or changing rows |
| `get_payload(record_id)` | Read and parse the stored JSON payload |

### `AuditLogger(base_id, api_key, table_name="AuditLog")`

| Method | Description |
|---|---|
| `log(action, actor, details=None, level="INFO")` | Write a log row, details masked |
| `log_error(action, actor, error, details=None)` | Write an ERROR row |
| `query_logs(action=None, actor=None, level=None, limit=100)` | Query log rows |
| `mask_pii(data)` | Mask selected patterns in a dict |

### `StagingSync(base_id, api_key, table_name="Staging")`

| Method | Description |
|---|---|
| `push_to_staging(records, source="api")` | Upsert by `external_id`, skip unchanged rows |
| `pull_from_staging(filter_formula=None, status=None)` | Pull rows, JSON data decoded |
| `detect_conflicts(records)` | Find rows changed on both sides |
| `mark_synced(record_id)` / `mark_error(record_id, error)` | Set a row's status |
| `sync(source_callable, dest_callable, source_name="source")` | Source to staging to destination cycle |

## Safe use

- Only store personal data you are allowed to store, and only for as long as you need it. Check who can see the base.
- Keep tokens in `.env` or a secret store. `.env` is ignored by git. Give the token access to one base only.
- Have a person review records in the dead-letter queue before they are retried or deleted.
- Airtable errors raise exceptions (`AirtableError` and its subclasses). Catch them in your own code and send the failed item to the dead-letter queue instead of dropping it.
- Airtable rate limits and plan limits change. Check them for your workload.

## Running tests

```bash
python -m pytest
```

`tests/` holds unit tests for each module (Airtable mocked) and a contract suite that checks docs, examples and the absence of hard-coded credentials. CI runs the same suite on every push and pull request.

## License

MIT, see [LICENSE](LICENSE).

## Implementation and support

[Discuss a similar workflow](https://lorenzespinosa.com/#contact). Please leave out client names, matter details and confidential information.
