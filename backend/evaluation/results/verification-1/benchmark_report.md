# PatchPilot Retrieval Benchmark

- Evaluation issues: 23
- Repositories: 8
- K: 5

| Strategy | Precision@5 | Recall@5 | MRR | Avg latency (ms) |
|---|---:|---:|---:|---:|
| keyword | 0.2435 | 0.5645 | 0.6261 | 195.04 |
| semantic | 0.0000 | 0.0000 | 0.0000 | 3.48 |
| hybrid | 0.2435 | 0.5645 | 0.6261 | 190.07 |

## Retrieval diagnostics

Target file: `mypy/checkexpr.py`

### mypy-22514: indexed=True, chunks=20

| Strategy | Candidate chunk rank | Candidate file rank | Target score | Final file rank |
|---|---:|---:|---:|---:|
| keyword | 3 | 3 | 0.947368 | 3 |
| semantic | - | - | - | - |
| hybrid | 3 | 3 | 0.378947 | 3 |

### mypy-22513: indexed=True, chunks=20

| Strategy | Candidate chunk rank | Candidate file rank | Target score | Final file rank |
|---|---:|---:|---:|---:|
| keyword | 2 | 2 | 1.0 | 2 |
| semantic | - | - | - | - |
| hybrid | 2 | 2 | 0.4 | 2 |


## Per-issue results

### flask-6093 — pallets/flask

Query: IPv6 addresses are parsed incorrectly because code partitions addresses at the first colon. This breaks session_transaction value setting and Flask.run when SERVER_NAME is set. Handle bracketed IPv6 host and port values correctly.

Relevant files: src/flask/app.py, src/flask/testing.py, tests/test_basic.py, tests/test_testing.py

- **keyword:** P@5=0.2000, R@5=0.2500, RR=1.0000, latency=63.66 ms
  Retrieved: src/flask/app.py, src/flask/sansio/app.py, src/flask/sansio/scaffold.py, src/flask/helpers.py, src/flask/cli.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=3.93 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=0.2500, RR=1.0000, latency=51.37 ms
  Retrieved: src/flask/app.py, src/flask/sansio/app.py, src/flask/sansio/scaffold.py, src/flask/helpers.py, src/flask/cli.py

### pytest-15570 — pytest-dev/pytest

Query: Assertion explanation crashes or reports identical items when comparing two dataclass or attrs classes. The comparison path treats class objects as dataclass instances and tries to read field values from the class itself. Only drill into dataclass and attrs instances, not classes.

Relevant files: src/_pytest/assertion/_compare_any.py, testing/test_assertion.py

- **keyword:** P@5=0.2000, R@5=0.5000, RR=1.0000, latency=173.10 ms
  Retrieved: src/_pytest/assertion/_compare_any.py, src/_pytest/nodeid.py, src/_pytest/approx.py, src/_pytest/pytester.py, scripts/diff-assert-rewrite.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=6.91 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=0.5000, RR=1.0000, latency=165.94 ms
  Retrieved: src/_pytest/assertion/_compare_any.py, src/_pytest/nodeid.py, src/_pytest/approx.py, src/_pytest/pytester.py, scripts/diff-assert-rewrite.py

### pytest-8748 — pytest-dev/pytest

Query: unittest.mock.patch.multiple passes generated mocks to a test function as keyword arguments, but pytest treats those names as fixture requests. Tests using patch.multiple therefore fail with fixture not found unless the class subclasses unittest.TestCase. Exclude patch.multiple keyword arguments from pytest fixture discovery.

Relevant files: src/_pytest/compat.py, testing/python/integration.py

- **keyword:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=180.08 ms
  Retrieved: src/_pytest/compat.py, src/_pytest/nodes.py, src/_pytest/fixtures.py, testing/python/integration.py, src/_pytest/mark/structures.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=2.91 ms
  Retrieved: (none)
- **hybrid:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=217.83 ms
  Retrieved: src/_pytest/compat.py, src/_pytest/nodes.py, src/_pytest/fixtures.py, testing/python/integration.py, src/_pytest/mark/structures.py

### pytest-15453 — pytest-dev/pytest

Query: JUnit XML with junit_family=xunit1 or legacy writes OS-specific backslashes in the testcase file attribute on Windows, while nodeids use forward slashes. Normalize file paths in the XML output to forward slashes without changing Item.location or terminal output.

Relevant files: src/_pytest/junitxml.py, testing/test_junitxml.py

- **keyword:** P@5=0.2000, R@5=0.5000, RR=1.0000, latency=214.91 ms
  Retrieved: src/_pytest/junitxml.py, src/_pytest/nodes.py, src/_pytest/_argcomplete.py, src/_pytest/pytester.py, src/_pytest/monkeypatch.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=4.70 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=0.5000, RR=1.0000, latency=164.88 ms
  Retrieved: src/_pytest/junitxml.py, src/_pytest/nodes.py, src/_pytest/_argcomplete.py, src/_pytest/pytester.py, src/_pytest/monkeypatch.py

### pytest-9582 — pytest-dev/pytest

Query: Assertion rewriting inside an Enum class body raises TypeError because temporary assertion variables are inserted into the Enum namespace and collide with enum member names. Skip assertion rewriting for assert statements evaluated directly in class bodies.

Relevant files: src/_pytest/assertion/rewrite.py, testing/test_assertrewrite.py

- **keyword:** P@5=0.2000, R@5=0.5000, RR=0.3333, latency=171.87 ms
  Retrieved: testing/python/metafunc.py, src/_pytest/python.py, src/_pytest/assertion/rewrite.py, src/_pytest/recwarn.py, src/_pytest/pathlib.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=3.16 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=0.5000, RR=0.3333, latency=165.95 ms
  Retrieved: testing/python/metafunc.py, src/_pytest/python.py, src/_pytest/assertion/rewrite.py, src/_pytest/recwarn.py, src/_pytest/pathlib.py

### pytest-15412 — pytest-dev/pytest

Query: pytest.approx raises TypeError for sequences containing non-numeric values such as None when relative tolerance is passed. Non-numeric expected values are compared by equality and should not be required to support abs before the comparison short-circuits.

Relevant files: src/_pytest/approx.py, testing/python/approx.py

- **keyword:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=156.06 ms
  Retrieved: src/_pytest/approx.py, testing/python/approx.py, src/_pytest/recwarn.py, src/_pytest/unittest.py, src/_pytest/raises.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=2.82 ms
  Retrieved: (none)
- **hybrid:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=152.52 ms
  Retrieved: src/_pytest/approx.py, testing/python/approx.py, src/_pytest/recwarn.py, src/_pytest/unittest.py, src/_pytest/raises.py

### pytest-15432 — pytest-dev/pytest

Query: monkeypatch.setenv(name, value, prepend=separator) appends a trailing separator when the environment variable exists but has an empty value. For path variables this adds the current directory to the child process search path. Handle empty existing values explicitly when prepending.

Relevant files: src/_pytest/monkeypatch.py, testing/test_monkeypatch.py

- **keyword:** P@5=0.2000, R@5=0.5000, RR=1.0000, latency=153.03 ms
  Retrieved: src/_pytest/monkeypatch.py, src/_pytest/pytester.py, src/_pytest/fixtures.py, src/_pytest/config/argparsing.py, src/_pytest/pathlib.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=3.29 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=0.5000, RR=1.0000, latency=161.44 ms
  Retrieved: src/_pytest/monkeypatch.py, src/_pytest/pytester.py, src/_pytest/fixtures.py, src/_pytest/config/argparsing.py, src/_pytest/pathlib.py

### pytest-15237 — pytest-dev/pytest

Query: Log capture setup raises RuntimeError: dictionary changed size during iteration when another thread registers a logger concurrently. pytest iterates the live logging registry while logging.getLogger mutates it. Snapshot the registry before iterating during capture setup.

Relevant files: src/_pytest/logging.py, testing/logging/test_fixture.py

- **keyword:** P@5=0.2000, R@5=0.5000, RR=1.0000, latency=155.22 ms
  Retrieved: src/_pytest/logging.py, src/_pytest/capture.py, src/_pytest/debugging.py, testing/code/test_excinfo.py, testing/python/collect.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=2.94 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=0.5000, RR=1.0000, latency=149.83 ms
  Retrieved: src/_pytest/logging.py, src/_pytest/capture.py, src/_pytest/debugging.py, testing/code/test_excinfo.py, testing/python/collect.py

### pytest-15435 — pytest-dev/pytest

Query: Concurrent pytest sessions sharing a temporary root can race while removing old garbage directories. The final rmdir fails with Directory not empty when another session inserts a lock file after cleanup has started. Make garbage-directory cleanup safe under concurrent sessions.

Relevant files: src/_pytest/pathlib.py, testing/test_pathlib.py, testing/test_tmpdir.py

- **keyword:** P@5=0.4000, R@5=0.6667, RR=1.0000, latency=171.44 ms
  Retrieved: testing/test_tmpdir.py, src/_pytest/_py/path.py, src/_pytest/pathlib.py, src/_pytest/cacheprovider.py, src/_pytest/tmpdir.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=3.01 ms
  Retrieved: (none)
- **hybrid:** P@5=0.4000, R@5=0.6667, RR=1.0000, latency=153.22 ms
  Retrieved: testing/test_tmpdir.py, src/_pytest/_py/path.py, src/_pytest/pathlib.py, src/_pytest/cacheprovider.py, src/_pytest/tmpdir.py

### click-3362 — pallets/click

Query: Click HelpFormatter.write_usage breaks long command-line option names at hyphens when wrapping usage text. Hyphenated options should remain intact on one line rather than splitting into separate words.

Relevant files: src/click/_textwrap.py, src/click/formatting.py, tests/test_formatting.py

- **keyword:** P@5=0.4000, R@5=0.6667, RR=0.5000, latency=37.14 ms
  Retrieved: src/click/core.py, src/click/formatting.py, tests/test_formatting.py, tests/test_custom_classes.py, tests/test_options.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=0.74 ms
  Retrieved: (none)
- **hybrid:** P@5=0.4000, R@5=0.6667, RR=0.5000, latency=36.93 ms
  Retrieved: src/click/core.py, src/click/formatting.py, tests/test_formatting.py, tests/test_custom_classes.py, tests/test_options.py

### click-3822 — pallets/click

Query: click.Path has a path_type parameter that converts prompt input to a selected path class, but click.Path.convert is typed as always returning str, bytes, or os.PathLike. Make the return type generic and preserve the concrete path_type in static type inference.

Relevant files: src/click/types.py, tests/test_types/test_Path.py, tests/typing/typing_path.py

- **keyword:** P@5=0.2000, R@5=0.3333, RR=0.2000, latency=38.74 ms
  Retrieved: src/click/testing.py, src/click/termui.py, src/click/core.py, src/click/utils.py, src/click/types.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=0.68 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=0.3333, RR=0.2000, latency=38.30 ms
  Retrieved: src/click/testing.py, src/click/termui.py, src/click/core.py, src/click/utils.py, src/click/types.py

### httpx-306 — encode/httpx

Query: HTTPX should support SSL_CERT_FILE, REQUESTS_CA_BUNDLE, and CURL_CA_BUNDLE when trust_env is enabled and no CA bundle is specified. Check the environment variables in the documented priority order and skip invalid paths before trying the next variable.

Relevant files: httpx/_config.py, httpx/_utils.py, tests/test_config.py, tests/test_utils.py

- **keyword:** P@5=0.2000, R@5=0.2500, RR=0.2000, latency=42.91 ms
  Retrieved: httpx/_client.py, httpx/_api.py, httpx/_main.py, tests/conftest.py, httpx/_config.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=0.58 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=0.2500, RR=0.2000, latency=30.52 ms
  Retrieved: httpx/_client.py, httpx/_api.py, httpx/_main.py, tests/conftest.py, httpx/_config.py

### httpx-481 — encode/httpx

Query: HTTPX multipart file uploads fail for tuple values with a None filename and for string contents. multipart_encode attempts to format a None filename as text and assumes every file value provides a read method. Support optional filenames and string payload contents.

Relevant files: httpx/_multipart.py, tests/test_multipart.py

- **keyword:** P@5=0.2000, R@5=0.5000, RR=1.0000, latency=35.07 ms
  Retrieved: httpx/_multipart.py, httpx/_main.py, httpx/_urls.py, httpx/_content.py, httpx/_transports/base.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=0.58 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=0.5000, RR=1.0000, latency=30.29 ms
  Retrieved: httpx/_multipart.py, httpx/_main.py, httpx/_urls.py, httpx/_content.py, httpx/_transports/base.py

### pydantic-14397 — pydantic/pydantic

Query: When Decimal or Fraction serialization calls Python str() and that method raises, the exception is swallowed and JSON output contains an unprintable placeholder. Serialization should propagate the original string conversion error rather than silently return successful but corrupted JSON.

Relevant files: tests/types/test_decimal.py, tests/types/test_fraction.py

- **keyword:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=443.32 ms
  Retrieved: pydantic/root_model.py, pydantic/_internal/_generate_schema.py, pydantic/main.py, pydantic/_internal/_known_annotated_metadata.py, pydantic/type_adapter.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=6.48 ms
  Retrieved: (none)
- **hybrid:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=418.68 ms
  Retrieved: pydantic/root_model.py, pydantic/_internal/_generate_schema.py, pydantic/main.py, pydantic/_internal/_known_annotated_metadata.py, pydantic/type_adapter.py

### pydantic-14431 — pydantic/pydantic

Query: Datetime values with UTC offsets containing seconds lose the seconds when serialized to JSON, changing the represented instant. The parser also rejects offsets with seconds. Preserve second-level timezone offsets during serialization and parsing.

Relevant files: tests/types/test_datetime.py, tests/types/test_time.py

- **keyword:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=417.15 ms
  Retrieved: pydantic/functional_serializers.py, pydantic/_internal/_config.py, pydantic-core/python/pydantic_core/core_schema.py, pydantic/config.py, pydantic/json_schema.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=6.04 ms
  Retrieved: (none)
- **hybrid:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=418.53 ms
  Retrieved: pydantic/functional_serializers.py, pydantic/_internal/_config.py, pydantic-core/python/pydantic_core/core_schema.py, pydantic/config.py, pydantic/json_schema.py

### requests-6813 — psf/requests

Query: The Session.request API documentation describes the timeout argument as how long to wait but omits that the unit is seconds, unlike the top-level requests.request documentation. Make the Session.request timeout documentation explicitly state seconds.

Relevant files: src/requests/sessions.py

- **keyword:** P@5=0.2000, R@5=1.0000, RR=0.3333, latency=21.03 ms
  Retrieved: src/requests/adapters.py, src/requests/api.py, src/requests/sessions.py, src/requests/models.py, docs/conf.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=0.39 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=1.0000, RR=0.3333, latency=22.26 ms
  Retrieved: src/requests/adapters.py, src/requests/api.py, src/requests/sessions.py, src/requests/models.py, docs/conf.py

### mypy-22514 — python/mypy

Query: A regression rejects a list of enum literal tuples when passed to a function expecting Sequence of a union of tuple literal types. The code passes on the parent commit but reports an incompatible argument type after a type inference change. Narrow types only when they still match after removing last-known values.

Relevant files: mypy/checkexpr.py

- **keyword:** P@5=0.2000, R@5=1.0000, RR=0.3333, latency=327.50 ms
  Retrieved: mypy/typestate.py, mypy/plugins/enums.py, mypy/checkexpr.py, mypy/expandtype.py, mypy/binder.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=5.31 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=1.0000, RR=0.3333, latency=299.52 ms
  Retrieved: mypy/typestate.py, mypy/plugins/enums.py, mypy/checkexpr.py, mypy/expandtype.py, mypy/binder.py

### mypy-22513 — python/mypy

Query: A regression reports a type error for a dictionary whose optional value type is a generic union of callables. The error disappears if the dictionary is non-optional, type variables are removed, or the union is removed. Preserve the exact return context during two-sided inference.

Relevant files: mypy/checkexpr.py

- **keyword:** P@5=0.2000, R@5=1.0000, RR=0.5000, latency=294.90 ms
  Retrieved: mypy/typestate.py, mypy/checkexpr.py, mypy/constraints.py, mypy/binder.py, mypy/expandtype.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=5.25 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=1.0000, RR=0.5000, latency=295.66 ms
  Retrieved: mypy/typestate.py, mypy/checkexpr.py, mypy/constraints.py, mypy/binder.py, mypy/expandtype.py

### mypy-22446 — python/mypy

Query: mypyc compiled subclasses leak the base class's overridden attribute default on every instantiation. The generated defaults setup stores the base default and overwrites it with the subclass default without releasing the first value. Avoid initializing the inherited default when the subclass overrides it or release it before replacement.

Relevant files: mypyc/irbuild/classdef.py

- **keyword:** P@5=0.2000, R@5=1.0000, RR=1.0000, latency=309.75 ms
  Retrieved: mypyc/irbuild/classdef.py, mypyc/ir/class_ir.py, mypyc/irbuild/function.py, mypyc/analysis/attrdefined.py, mypyc/ir/rtypes.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=3.92 ms
  Retrieved: (none)
- **hybrid:** P@5=0.2000, R@5=1.0000, RR=1.0000, latency=295.99 ms
  Retrieved: mypyc/irbuild/classdef.py, mypyc/ir/class_ir.py, mypyc/irbuild/function.py, mypyc/analysis/attrdefined.py, mypyc/ir/rtypes.py

### mypy-22424 — python/mypy

Query: Running mypy with --pretty crashes with an internal IndexError on an EOF syntax error because the formatter reads a source line beyond the end of the file. Guard the line lookup so malformed input reports the syntax error without crashing.

Relevant files: mypy/errors.py, mypy/test/testformatter.py

- **keyword:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=295.56 ms
  Retrieved: mypy/options.py, mypy/main.py, mypyc/build.py, mypy/server/aststrip.py, mypyc/codegen/emitmodule.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=3.89 ms
  Retrieved: (none)
- **hybrid:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=338.30 ms
  Retrieved: mypy/options.py, mypy/main.py, mypyc/build.py, mypy/server/aststrip.py, mypyc/codegen/emitmodule.py

### celery-10783 — celery/celery

Query: A chain ending in a chord with a nested chord in its header can lose the errback after the chord is frozen. With task_allow_error_cb_on_chord_header enabled, nested chord failures can also invoke an errback twice. Preserve nested chord error callback linkage when freezing and avoid duplicate registration.

Relevant files: celery/backends/base.py, celery/canvas.py, t/integration/test_canvas.py, t/unit/tasks/test_canvas.py

- **keyword:** P@5=0.6000, R@5=0.7500, RR=0.5000, latency=272.28 ms
  Retrieved: celery/app/task.py, t/unit/tasks/test_canvas.py, celery/backends/base.py, celery/canvas.py, t/unit/backends/test_redis.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=4.17 ms
  Retrieved: (none)
- **hybrid:** P@5=0.6000, R@5=0.7500, RR=0.5000, latency=249.62 ms
  Retrieved: celery/app/task.py, t/unit/tasks/test_canvas.py, celery/backends/base.py, celery/canvas.py, t/unit/backends/test_redis.py

### celery-11078 — celery/celery

Query: In threads and gevent worker pools, a task revoked or expired while waiting for a worker slot still runs and finishes successfully. Re-check revocation or expiry when queued work starts, not only before handing it to the pool.

Relevant files: celery/concurrency/base.py, celery/worker/request.py, t/smoke/tests/test_revoke_queued.py, t/unit/concurrency/test_concurrency.py, t/unit/worker/test_request.py

- **keyword:** P@5=0.4000, R@5=0.4000, RR=1.0000, latency=253.28 ms
  Retrieved: t/smoke/tests/test_revoke_queued.py, celery/worker/request.py, t/smoke/tests/quorum_queues/test_qos.py, celery/concurrency/asynpool.py, celery/backends/redis.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=4.19 ms
  Retrieved: (none)
- **hybrid:** P@5=0.4000, R@5=0.4000, RR=1.0000, latency=252.55 ms
  Retrieved: t/smoke/tests/test_revoke_queued.py, celery/worker/request.py, t/smoke/tests/quorum_queues/test_qos.py, celery/concurrency/asynpool.py, celery/backends/redis.py

### celery-11092 — celery/celery

Query: A prefork Celery worker stopped with SIGQUIT performs a cold shutdown but never emits the worker_shutdown signal. Signal handlers that flush metrics or close connections therefore do not run. Emit the worker_shutdown signal during cold termination as well as warm stop.

Relevant files: celery/worker/worker.py, t/smoke/tests/test_signals.py, t/unit/worker/test_worker.py

- **keyword:** P@5=0.4000, R@5=0.6667, RR=0.5000, latency=258.00 ms
  Retrieved: celery/apps/worker.py, celery/worker/worker.py, t/unit/worker/test_worker.py, t/unit/apps/test_worker.py, celery/worker/request.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=4.16 ms
  Retrieved: (none)
- **hybrid:** P@5=0.4000, R@5=0.6667, RR=0.5000, latency=261.49 ms
  Retrieved: celery/apps/worker.py, celery/worker/worker.py, t/unit/worker/test_worker.py, t/unit/apps/test_worker.py, celery/worker/request.py
