"""Black-box dbkit behavior using the native artifact built from tests/fixtures/database."""
from pathlib import Path
import sqlite3
import tempfile
import unittest

from database_fixture import DatabaseFixture


class DatabaseIntegration(DatabaseFixture):
    def test_memory_database_and_public_api(self):
        output = self.run_app("memory")
        self.assertEqual(output, ["affected=1", "rebound=1", "first=safe",
                                  "second=x'); DROP TABLE items; --",
                                  "helper=2", "rollback=true"])

    def test_file_persistence_and_reopened_connection(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "db.sqlite"
            self.assertEqual(self.run_app("file", path), ["persisted=7"])
            with sqlite3.connect(path) as database:
                self.assertEqual(database.execute("SELECT value FROM persisted").fetchall(), [(7,)])

    def test_missing_bindings_and_native_failure_allow_reuse(self):
        self.assertEqual(self.run_app("errors"), [
            "missing-parameter", "unknown-parameter", "missing-parameter",
            "database:prepare", "multiple-statements", "parameter-style",
            "database:execute", "reuse=true",
        ])

    def test_values_nulls_and_column_boundaries(self):
        self.assertEqual(self.run_app("values"), [
            "-9223372036854775808", "9223372036854775807", "conversion",
            "ambiguous-column", "column-not-found", "column-not-found",
            "column-not-found", "values=true",
        ])

    def test_close_invalidation_buffering_and_transaction_errors(self):
        self.assertEqual(self.run_app("lifecycle"), [
            "database", "transaction-active", "no-transaction",
            "connection-closed", "buffered=true",
        ])


    def test_false_boolean_binding(self):
        self.assertEqual(self.run_app("bool-false"), ["bool-false=true"])

    def test_schema_changes_refresh_prepared_and_one_shot_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.run_app("schema", Path(directory) / "schema.sqlite"), [])

    def test_more_than_default_statement_cache_capacity(self):
        self.assertEqual(self.run_app("cache"), ["cache=true"])

    def test_cancelled_query_releases_connection(self):
        self.assertEqual(self.run_app("cancel"), ["cancel=true"])

    def test_close_immediately_after_cancelled_query(self):
        self.assertEqual(self.run_app("cancel-close"), ["cancel-close=true"])

    def test_busy_sibling_failure_cancels_and_drains_query(self):
        self.assertEqual(self.run_app("sibling"), ["sibling=true"])

    def test_close_and_drop_unrelated_statements_during_query(self):
        self.assertEqual(self.run_app("close"), ["close=true"])

    def test_raw_and_implicit_transaction_state(self):
        self.assertEqual(self.run_app("transaction-state"),
                         ["database", "transaction-state=true"])

    def test_unknown_driver_and_invalid_configuration(self):
        self.assertEqual(self.run_app("drivers"), [
            "configuration", "unknown-driver", "configuration",
        ])

    def test_abandoned_transaction_rolls_back_and_releases_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "abandoned.sqlite"
            self.assertEqual(self.run_app("abandon", path), ["abandoned=true"])
            with sqlite3.connect(path, timeout=1) as database:
                self.assertEqual(database.execute("SELECT value FROM abandoned").fetchall(), [])
                database.execute("INSERT INTO abandoned VALUES (1)")
                database.commit()
                self.assertEqual(database.execute("SELECT value FROM abandoned").fetchall(), [(1,)])


if __name__ == "__main__":
    unittest.main()
