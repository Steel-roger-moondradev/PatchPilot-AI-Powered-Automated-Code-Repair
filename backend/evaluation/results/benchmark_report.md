# PatchPilot Retrieval Benchmark

- Evaluation issues: 23
- Repositories: 8
- K: 5

| Strategy | Precision@5 | Recall@5 | MRR | Avg latency (ms) |
|---|---:|---:|---:|---:|
| keyword | 0.3565 | 0.7761 | 0.7587 | 183.79 |
| semantic | 0.2696 | 0.5862 | 0.5717 | 120.77 |
| hybrid | 0.3304 | 0.7420 | 0.7319 | 301.84 |

## Retrieval diagnostics

Target file: `mypy/checkexpr.py`

### mypy-22514: indexed=True, chunks=20

| Strategy | Candidate chunk rank | Candidate file rank | Target score | Final file rank |
|---|---:|---:|---:|---:|
| keyword | 20 | 14 | 0.724162 | - |
| semantic | 97 | 55 | 0.435883 | - |
| hybrid | 32 | 21 | 0.657211 | - |

### mypy-22513: indexed=True, chunks=20

| Strategy | Candidate chunk rank | Candidate file rank | Target score | Final file rank |
|---|---:|---:|---:|---:|
| keyword | 1 | 1 | 1.0 | 1 |
| semantic | 80 | 38 | 0.427346 | - |
| hybrid | 5 | 3 | 0.731108 | 3 |


## Per-issue results

### flask-6093 — pallets/flask

Query: IPv6 addresses are parsed incorrectly because code partitions addresses at the first colon. This breaks session_transaction value setting and Flask.run when SERVER_NAME is set. Handle bracketed IPv6 host and port values correctly.

Relevant files: src/flask/app.py, src/flask/testing.py, tests/test_basic.py, tests/test_testing.py

- **keyword:** P@5=0.4000, R@5=0.5000, RR=1.0000, latency=36.87 ms
  Retrieved: src/flask/app.py, tests/test_testing.py, src/flask/sansio/app.py, src/flask/sansio/scaffold.py, src/flask/sessions.py
- **semantic:** P@5=0.4000, R@5=0.5000, RR=1.0000, latency=34.50 ms
  Retrieved: tests/test_testing.py, tests/test_reqctx.py, tests/test_basic.py, tests/test_session_interface.py, tests/test_apps/subdomaintestmodule/__init__.py
- **hybrid:** P@5=0.6000, R@5=0.7500, RR=1.0000, latency=68.40 ms
  Retrieved: tests/test_testing.py, src/flask/app.py, src/flask/sessions.py, tests/test_reqctx.py, src/flask/testing.py

### pytest-15570 — pytest-dev/pytest

Query: Assertion explanation crashes or reports identical items when comparing two dataclass or attrs classes. The comparison path treats class objects as dataclass instances and tries to read field values from the class itself. Only drill into dataclass and attrs instances, not classes.

Relevant files: src/_pytest/assertion/_compare_any.py, testing/test_assertion.py

- **keyword:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=141.49 ms
  Retrieved: src/_pytest/assertion/_compare_any.py, testing/example_scripts/dataclasses/test_compare_two_different_dataclasses.py, testing/test_error_diffs.py, testing/test_assertion.py, src/_pytest/assertion/_guards.py
- **semantic:** P@5=0.2000, R@5=0.5000, RR=0.2000, latency=102.50 ms
  Retrieved: testing/example_scripts/dataclasses/test_compare_dataclasses_field_comparison_off.py, testing/example_scripts/dataclasses/test_compare_two_different_dataclasses.py, testing/example_scripts/dataclasses/test_compare_dataclasses_verbose.py, testing/example_scripts/dataclasses/test_compare_dataclasses.py, src/_pytest/assertion/_compare_any.py
- **hybrid:** P@5=0.4000, R@5=1.0000, RR=0.5000, latency=255.18 ms
  Retrieved: testing/example_scripts/dataclasses/test_compare_two_different_dataclasses.py, src/_pytest/assertion/_compare_any.py, testing/test_error_diffs.py, testing/example_scripts/dataclasses/test_compare_dataclasses_field_comparison_off.py, testing/test_assertion.py

### pytest-8748 — pytest-dev/pytest

Query: unittest.mock.patch.multiple passes generated mocks to a test function as keyword arguments, but pytest treats those names as fixture requests. Tests using patch.multiple therefore fail with fixture not found unless the class subclasses unittest.TestCase. Exclude patch.multiple keyword arguments from pytest fixture discovery.

Relevant files: src/_pytest/compat.py, testing/python/integration.py

- **keyword:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=136.12 ms
  Retrieved: testing/python/integration.py, src/_pytest/compat.py, src/_pytest/unittest.py, testing/test_subtests.py, testing/conftest.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=100.17 ms
  Retrieved: testing/example_scripts/acceptance/fixture_mock_integration.py, testing/deprecated_test.py, testing/test_mark.py, testing/example_scripts/fixtures/fill_fixtures/test_funcarg_lookup_classlevel.py, testing/python/collect.py
- **hybrid:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=231.54 ms
  Retrieved: testing/python/integration.py, src/_pytest/compat.py, testing/example_scripts/acceptance/fixture_mock_integration.py, testing/conftest.py, src/_pytest/python.py

### pytest-15453 — pytest-dev/pytest

Query: JUnit XML with junit_family=xunit1 or legacy writes OS-specific backslashes in the testcase file attribute on Windows, while nodeids use forward slashes. Normalize file paths in the XML output to forward slashes without changing Item.location or terminal output.

Relevant files: src/_pytest/junitxml.py, testing/test_junitxml.py

- **keyword:** P@5=0.4000, R@5=1.0000, RR=0.3333, latency=131.66 ms
  Retrieved: src/_pytest/nodes.py, testing/test_nodes.py, src/_pytest/junitxml.py, testing/test_junitxml.py, testing/acceptance_test.py
- **semantic:** P@5=0.4000, R@5=1.0000, RR=0.5000, latency=93.40 ms
  Retrieved: src/_pytest/nodes.py, testing/test_junitxml.py, testing/test_nodes.py, testing/test_main.py, src/_pytest/junitxml.py
- **hybrid:** P@5=0.4000, R@5=1.0000, RR=0.3333, latency=251.26 ms
  Retrieved: src/_pytest/nodes.py, testing/test_nodes.py, src/_pytest/junitxml.py, testing/test_junitxml.py, testing/acceptance_test.py

### pytest-9582 — pytest-dev/pytest

Query: Assertion rewriting inside an Enum class body raises TypeError because temporary assertion variables are inserted into the Enum namespace and collide with enum member names. Skip assertion rewriting for assert statements evaluated directly in class bodies.

Relevant files: src/_pytest/assertion/rewrite.py, testing/test_assertrewrite.py

- **keyword:** P@5=0.2000, R@5=0.5000, RR=1.0000, latency=131.48 ms
  Retrieved: src/_pytest/assertion/rewrite.py, testing/test_compat.py, src/_pytest/assertion/__init__.py, testing/test_assertrewrite_coverage.py, src/_pytest/nodes.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=97.94 ms
  Retrieved: testing/test_compat.py, src/_pytest/compat.py, src/_pytest/mark/expression.py, src/_pytest/assertion/__init__.py, testing/test_subtests.py
- **hybrid:** P@5=0.2000, R@5=0.5000, RR=0.5000, latency=254.59 ms
  Retrieved: testing/test_compat.py, src/_pytest/assertion/rewrite.py, testing/test_assertrewrite_coverage.py, src/_pytest/assertion/__init__.py, src/_pytest/compat.py

### pytest-15412 — pytest-dev/pytest

Query: pytest.approx raises TypeError for sequences containing non-numeric values such as None when relative tolerance is passed. Non-numeric expected values are compared by equality and should not be required to support abs before the comparison short-circuits.

Relevant files: src/_pytest/approx.py, testing/python/approx.py

- **keyword:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=131.36 ms
  Retrieved: src/_pytest/approx.py, testing/python/approx.py, src/_pytest/warning_types.py, testing/test_warnings.py
- **semantic:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=94.86 ms
  Retrieved: src/_pytest/approx.py, src/_pytest/warning_types.py, testing/python/approx.py, src/_pytest/assertion/_compare_any.py, testing/code/test_excinfo.py
- **hybrid:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=244.41 ms
  Retrieved: src/_pytest/approx.py, testing/python/approx.py, src/_pytest/warning_types.py, testing/test_runner.py, testing/typing_checks.py

### pytest-15432 — pytest-dev/pytest

Query: monkeypatch.setenv(name, value, prepend=separator) appends a trailing separator when the environment variable exists but has an empty value. For path variables this adds the current directory to the child process search path. Handle empty existing values explicitly when prepending.

Relevant files: src/_pytest/monkeypatch.py, testing/test_monkeypatch.py

- **keyword:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=132.64 ms
  Retrieved: src/_pytest/monkeypatch.py, src/_pytest/runner.py, src/_pytest/pytester.py, testing/test_monkeypatch.py, src/_pytest/config/argparsing.py
- **semantic:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=93.56 ms
  Retrieved: testing/test_monkeypatch.py, src/_pytest/monkeypatch.py, testing/test_session.py, testing/test_pathlib.py, testing/acceptance_test.py
- **hybrid:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=258.08 ms
  Retrieved: src/_pytest/monkeypatch.py, testing/test_monkeypatch.py, src/_pytest/runner.py, testing/acceptance_test.py, testing/test_tmpdir.py

### pytest-15237 — pytest-dev/pytest

Query: Log capture setup raises RuntimeError: dictionary changed size during iteration when another thread registers a logger concurrently. pytest iterates the live logging registry while logging.getLogger mutates it. Snapshot the registry before iterating during capture setup.

Relevant files: src/_pytest/logging.py, testing/logging/test_fixture.py

- **keyword:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=128.14 ms
  Retrieved: testing/logging/test_fixture.py, src/_pytest/logging.py, testing/test_capture.py, testing/logging/test_reporting.py, src/_pytest/python.py
- **semantic:** P@5=0.2000, R@5=0.5000, RR=0.5000, latency=104.62 ms
  Retrieved: testing/test_capture.py, testing/logging/test_fixture.py, testing/logging/test_reporting.py, src/_pytest/capture.py, testing/test_subtests.py
- **hybrid:** P@5=0.2000, R@5=0.5000, RR=0.5000, latency=221.53 ms
  Retrieved: testing/test_capture.py, testing/logging/test_fixture.py, testing/logging/test_reporting.py, src/_pytest/threadexception.py

### pytest-15435 — pytest-dev/pytest

Query: Concurrent pytest sessions sharing a temporary root can race while removing old garbage directories. The final rmdir fails with Directory not empty when another session inserts a lock file after cleanup has started. Make garbage-directory cleanup safe under concurrent sessions.

Relevant files: src/_pytest/pathlib.py, testing/test_pathlib.py, testing/test_tmpdir.py

- **keyword:** P@5=0.4000, R@5=0.6667, RR=1.0000, latency=132.92 ms
  Retrieved: testing/test_tmpdir.py, src/_pytest/pathlib.py, src/_pytest/cacheprovider.py, testing/test_unraisableexception.py, src/_pytest/_py/path.py
- **semantic:** P@5=0.4000, R@5=0.6667, RR=0.5000, latency=102.40 ms
  Retrieved: src/_pytest/tmpdir.py, testing/test_tmpdir.py, src/_pytest/pathlib.py, src/_pytest/cacheprovider.py, testing/_py/test_local.py
- **hybrid:** P@5=0.4000, R@5=0.6667, RR=1.0000, latency=245.22 ms
  Retrieved: testing/test_tmpdir.py, src/_pytest/pathlib.py, src/_pytest/cacheprovider.py, testing/test_unraisableexception.py, src/_pytest/_py/path.py

### click-3362 — pallets/click

Query: Click HelpFormatter.write_usage breaks long command-line option names at hyphens when wrapping usage text. Hyphenated options should remain intact on one line rather than splitting into separate words.

Relevant files: src/click/_textwrap.py, src/click/formatting.py, tests/test_formatting.py

- **keyword:** P@5=0.4000, R@5=0.6667, RR=1.0000, latency=40.65 ms
  Retrieved: tests/test_formatting.py, src/click/core.py, src/click/formatting.py, tests/test_custom_classes.py, src/click/utils.py
- **semantic:** P@5=0.4000, R@5=0.6667, RR=1.0000, latency=41.09 ms
  Retrieved: tests/test_formatting.py, src/click/core.py, tests/test_custom_classes.py, src/click/_textwrap.py, tests/test_shell_completion.py
- **hybrid:** P@5=0.4000, R@5=0.6667, RR=1.0000, latency=84.71 ms
  Retrieved: tests/test_formatting.py, src/click/core.py, src/click/formatting.py, tests/test_custom_classes.py, src/click/utils.py

### click-3822 — pallets/click

Query: click.Path has a path_type parameter that converts prompt input to a selected path class, but click.Path.convert is typed as always returning str, bytes, or os.PathLike. Make the return type generic and preserve the concrete path_type in static type inference.

Relevant files: src/click/types.py, tests/test_types/test_Path.py, tests/typing/typing_path.py

- **keyword:** P@5=0.6000, R@5=1.0000, RR=1.0000, latency=37.60 ms
  Retrieved: tests/typing/typing_path.py, tests/test_types/test_Path.py, src/click/types.py, tests/test_types/test_File.py, src/click/termui.py
- **semantic:** P@5=0.4000, R@5=0.6667, RR=1.0000, latency=42.76 ms
  Retrieved: tests/test_types/test_Path.py, tests/typing/typing_path.py, tests/typing/typing_prompt.py, tests/test_defaults.py, tests/test_utils/test_prompt.py
- **hybrid:** P@5=0.6000, R@5=1.0000, RR=1.0000, latency=75.70 ms
  Retrieved: tests/typing/typing_path.py, tests/test_types/test_Path.py, src/click/types.py, tests/test_types/test_File.py, tests/test_utils/test_open_file.py

### httpx-306 — encode/httpx

Query: HTTPX should support SSL_CERT_FILE, REQUESTS_CA_BUNDLE, and CURL_CA_BUNDLE when trust_env is enabled and no CA bundle is specified. Check the environment variables in the documented priority order and skip invalid paths before trying the next variable.

Relevant files: httpx/_config.py, httpx/_utils.py, tests/test_config.py, tests/test_utils.py

- **keyword:** P@5=0.4000, R@5=0.5000, RR=0.3333, latency=35.62 ms
  Retrieved: httpx/_client.py, httpx/_api.py, httpx/_config.py, tests/test_config.py, tests/conftest.py
- **semantic:** P@5=0.4000, R@5=0.5000, RR=1.0000, latency=41.13 ms
  Retrieved: tests/test_config.py, httpx/_config.py, tests/test_exported_members.py, tests/test_status_codes.py, tests/client/test_properties.py
- **hybrid:** P@5=0.4000, R@5=0.5000, RR=0.5000, latency=69.19 ms
  Retrieved: httpx/_client.py, httpx/_config.py, tests/test_config.py, httpx/_api.py, tests/conftest.py

### httpx-481 — encode/httpx

Query: HTTPX multipart file uploads fail for tuple values with a None filename and for string contents. multipart_encode attempts to format a None filename as text and assumes every file value provides a read method. Support optional filenames and string payload contents.

Relevant files: httpx/_multipart.py, tests/test_multipart.py

- **keyword:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=30.65 ms
  Retrieved: httpx/_multipart.py, tests/test_multipart.py, httpx/_types.py, httpx/_content.py, httpx/_urls.py
- **semantic:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=49.22 ms
  Retrieved: tests/test_multipart.py, httpx/_content.py, httpx/_multipart.py, tests/test_content.py, tests/models/test_requests.py
- **hybrid:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=65.11 ms
  Retrieved: httpx/_multipart.py, tests/test_multipart.py, httpx/_content.py, httpx/_types.py, tests/test_content.py

### pydantic-14397 — pydantic/pydantic

Query: When Decimal or Fraction serialization calls Python str() and that method raises, the exception is swallowed and JSON output contains an unprintable placeholder. Serialization should propagate the original string conversion error rather than silently return successful but corrupted JSON.

Relevant files: tests/types/test_decimal.py, tests/types/test_fraction.py

- **keyword:** P@5=0.2000, R@5=0.5000, RR=0.2500, latency=462.04 ms
  Retrieved: pydantic-core/python/pydantic_core/core_schema.py, pydantic-core/tests/validators/test_decimal.py, pydantic/config.py, tests/types/test_fraction.py, pydantic/functional_validators.py
- **semantic:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=386.17 ms
  Retrieved: tests/types/test_fraction.py, tests/types/test_decimal.py, pydantic-core/tests/test_json.py, pydantic-core/tests/validators/test_int.py, pydantic-core/tests/serializers/test_format.py
- **hybrid:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=941.72 ms
  Retrieved: tests/types/test_fraction.py, tests/types/test_decimal.py, pydantic-core/tests/test_json.py, pydantic-core/python/pydantic_core/__init__.py, pydantic-core/tests/serializers/test_format.py

### pydantic-14431 — pydantic/pydantic

Query: Datetime values with UTC offsets containing seconds lose the seconds when serialized to JSON, changing the represented instant. The parser also rejects offsets with seconds. Preserve second-level timezone offsets during serialization and parsing.

Relevant files: tests/types/test_datetime.py, tests/types/test_time.py

- **keyword:** P@5=0.2000, R@5=0.5000, RR=0.2000, latency=473.40 ms
  Retrieved: pydantic-core/tests/test_tzinfo.py, tests/benchmarks/corpus/openai/openai/_utils/_datetime_parse.py, tests/benchmarks/corpus/anthropic/anthropic/_utils/_datetime_parse.py, pydantic-core/tests/validators/test_datetime.py, tests/types/test_datetime.py
- **semantic:** P@5=0.2000, R@5=0.5000, RR=0.2500, latency=389.07 ms
  Retrieved: pydantic/functional_serializers.py, tests/benchmarks/corpus/anthropic/anthropic/_utils/_datetime_parse.py, tests/benchmarks/corpus/openai/openai/_utils/_datetime_parse.py, tests/types/test_time.py, pydantic/config.py
- **hybrid:** P@5=0.2000, R@5=0.5000, RR=0.3333, latency=819.20 ms
  Retrieved: tests/benchmarks/corpus/openai/openai/_utils/_datetime_parse.py, tests/benchmarks/corpus/anthropic/anthropic/_utils/_datetime_parse.py, tests/types/test_datetime.py, pydantic-core/tests/validators/test_datetime.py, pydantic/functional_serializers.py

### requests-6813 — psf/requests

Query: The Session.request API documentation describes the timeout argument as how long to wait but omits that the unit is seconds, unlike the top-level requests.request documentation. Make the Session.request timeout documentation explicitly state seconds.

Relevant files: src/requests/sessions.py

- **keyword:** P@5=0.2000, R@5=1.0000, RR=0.3333, latency=27.31 ms
  Retrieved: docs/conf.py, src/requests/api.py, src/requests/sessions.py, src/requests/adapters.py, tests/test_requests.py
- **semantic:** P@5=0.2000, R@5=1.0000, RR=0.2500, latency=27.35 ms
  Retrieved: src/requests/exceptions.py, src/requests/__init__.py, tests/test_requests.py, src/requests/sessions.py, src/requests/adapters.py
- **hybrid:** P@5=0.2000, R@5=1.0000, RR=0.3333, latency=51.96 ms
  Retrieved: src/requests/adapters.py, tests/test_requests.py, src/requests/sessions.py, src/requests/__init__.py, src/requests/exceptions.py

### mypy-22514 — python/mypy

Query: A regression rejects a list of enum literal tuples when passed to a function expecting Sequence of a union of tuple literal types. The code passes on the parent commit but reports an incompatible argument type after a type inference change. Narrow types only when they still match after removing last-known values.

Relevant files: mypy/checkexpr.py

- **keyword:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=294.68 ms
  Retrieved: mypyc/irbuild/for_helpers.py, mypy/plugins/enums.py, mypy/typestate.py, mypy/types.py, mypy/binder.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=143.52 ms
  Retrieved: mypy/plugins/enums.py, mypy/infer.py, mypy/expandtype.py, mypy/meet.py, mypy/test/testconstraints.py
- **hybrid:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=384.94 ms
  Retrieved: mypy/plugins/enums.py, mypy/types.py, mypy/binder.py, mypy/checkpattern.py, mypy/typeops.py

### mypy-22513 — python/mypy

Query: A regression reports a type error for a dictionary whose optional value type is a generic union of callables. The error disappears if the dictionary is non-optional, type variables are removed, or the union is removed. Preserve the exact return context during two-sided inference.

Relevant files: mypy/checkexpr.py

- **keyword:** P@5=0.2000, R@5=1.0000, RR=1.0000, latency=277.34 ms
  Retrieved: mypy/checkexpr.py, mypy/subtypes.py, mypy/typeops.py, mypy/typestate.py, mypy/typeanal.py
- **semantic:** P@5=0.0000, R@5=0.0000, RR=0.0000, latency=136.74 ms
  Retrieved: mypy/types_utils.py, mypy/messages.py, mypy/applytype.py, mypy/typeops.py, mypy/binder.py
- **hybrid:** P@5=0.2000, R@5=1.0000, RR=0.3333, latency=408.06 ms
  Retrieved: mypy/typeops.py, mypy/expandtype.py, mypy/checkexpr.py, mypy/types.py, mypy/semanal_namedtuple.py

### mypy-22446 — python/mypy

Query: mypyc compiled subclasses leak the base class's overridden attribute default on every instantiation. The generated defaults setup stores the base default and overwrites it with the subclass default without releasing the first value. Avoid initializing the inherited default when the subclass overrides it or release it before replacement.

Relevant files: mypyc/irbuild/classdef.py

- **keyword:** P@5=0.2000, R@5=1.0000, RR=1.0000, latency=301.72 ms
  Retrieved: mypyc/irbuild/classdef.py, mypyc/ir/class_ir.py, mypyc/irbuild/prepare.py, mypyc/ir/rtypes.py, mypyc/ir/ops.py
- **semantic:** P@5=0.2000, R@5=1.0000, RR=1.0000, latency=175.53 ms
  Retrieved: mypyc/irbuild/classdef.py, mypyc/irbuild/prepare.py, mypyc/irbuild/safe_bases.py, mypyc/analysis/attrdefined.py, mypyc/test-data/fixtures/testutil.py
- **hybrid:** P@5=0.2000, R@5=1.0000, RR=1.0000, latency=392.83 ms
  Retrieved: mypyc/irbuild/classdef.py, mypyc/irbuild/prepare.py, mypyc/ir/class_ir.py, mypyc/irbuild/safe_bases.py, mypyc/irbuild/util.py

### mypy-22424 — python/mypy

Query: Running mypy with --pretty crashes with an internal IndexError on an EOF syntax error because the formatter reads a source line beyond the end of the file. Guard the line lookup so malformed input reports the syntax error without crashing.

Relevant files: mypy/errors.py, mypy/test/testformatter.py

- **keyword:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=271.43 ms
  Retrieved: mypy/test/testformatter.py, mypy/exprtotype.py, mypy/errors.py, mypy/options.py, mypy/message_registry.py
- **semantic:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=132.55 ms
  Retrieved: mypy/errors.py, mypy/test/testformatter.py, mypy/sharedparse.py, mypy/error_formatter.py, mypyc/crash.py
- **hybrid:** P@5=0.4000, R@5=1.0000, RR=1.0000, latency=456.18 ms
  Retrieved: mypy/test/testformatter.py, mypy/errors.py, mypy/test/update_data.py, mypy/message_registry.py, mypy/stubgen.py

### celery-10783 — celery/celery

Query: A chain ending in a chord with a nested chord in its header can lose the errback after the chord is frozen. With task_allow_error_cb_on_chord_header enabled, nested chord failures can also invoke an errback twice. Preserve nested chord error callback linkage when freezing and avoid duplicate registration.

Relevant files: celery/backends/base.py, celery/canvas.py, t/integration/test_canvas.py, t/unit/tasks/test_canvas.py

- **keyword:** P@5=0.6000, R@5=0.7500, RR=0.5000, latency=409.23 ms
  Retrieved: t/unit/tasks/test_stamping.py, t/unit/tasks/test_canvas.py, t/integration/test_canvas.py, celery/canvas.py, t/smoke/tests/test_chord_unlock_retry.py
- **semantic:** P@5=0.2000, R@5=0.2500, RR=0.2000, latency=141.18 ms
  Retrieved: t/smoke/tests/test_callback_publish_retry.py, t/smoke/tests/test_chord_unlock_retry.py, t/unit/backends/test_chord_parts.py, celery/app/builtins.py, t/integration/test_canvas.py
- **hybrid:** P@5=0.2000, R@5=0.2500, RR=1.0000, latency=452.61 ms
  Retrieved: t/integration/test_canvas.py, t/unit/backends/test_chord_parts.py, t/smoke/tests/test_chord_unlock_retry.py, celery/app/task.py, t/smoke/tests/test_callback_publish_retry.py

### celery-11078 — celery/celery

Query: In threads and gevent worker pools, a task revoked or expired while waiting for a worker slot still runs and finishes successfully. Re-check revocation or expiry when queued work starts, not only before handing it to the pool.

Relevant files: celery/concurrency/base.py, celery/worker/request.py, t/smoke/tests/test_revoke_queued.py, t/unit/concurrency/test_concurrency.py, t/unit/worker/test_request.py

- **keyword:** P@5=0.6000, R@5=0.6000, RR=1.0000, latency=240.00 ms
  Retrieved: t/smoke/tests/test_revoke_queued.py, celery/worker/state.py, t/smoke/tests/test_query_task.py, t/unit/worker/test_request.py, celery/worker/request.py
- **semantic:** P@5=0.4000, R@5=0.4000, RR=0.5000, latency=123.35 ms
  Retrieved: t/unit/concurrency/test_gevent.py, t/smoke/tests/test_revoke_queued.py, celery/worker/request.py, celery/concurrency/gevent.py, celery/concurrency/eventlet.py
- **hybrid:** P@5=0.4000, R@5=0.4000, RR=1.0000, latency=356.30 ms
  Retrieved: t/smoke/tests/test_revoke_queued.py, celery/worker/state.py, celery/worker/request.py, t/smoke/tests/test_query_task.py, celery/concurrency/prefork.py

### celery-11092 — celery/celery

Query: A prefork Celery worker stopped with SIGQUIT performs a cold shutdown but never emits the worker_shutdown signal. Signal handlers that flush metrics or close connections therefore do not run. Emit the worker_shutdown signal during cold termination as well as warm stop.

Relevant files: celery/worker/worker.py, t/smoke/tests/test_signals.py, t/unit/worker/test_worker.py

- **keyword:** P@5=0.4000, R@5=0.6667, RR=0.5000, latency=222.87 ms
  Retrieved: celery/apps/worker.py, t/unit/worker/test_worker.py, celery/worker/worker.py, t/unit/apps/test_worker.py, t/integration/test_connection_recovery.py
- **semantic:** P@5=0.2000, R@5=0.3333, RR=0.2500, latency=124.18 ms
  Retrieved: t/smoke/tests/test_worker.py, celery/apps/worker.py, t/smoke/tests/test_worker_shutdown_acks.py, t/unit/worker/test_worker.py, t/smoke/tasks.py
- **hybrid:** P@5=0.2000, R@5=0.3333, RR=0.5000, latency=353.58 ms
  Retrieved: celery/apps/worker.py, t/unit/worker/test_worker.py, t/unit/apps/test_worker.py, t/integration/test_connection_recovery.py, t/smoke/tests/test_worker.py
