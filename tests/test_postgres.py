"""Real PostgreSQL black-box scenarios for the compiled dbkit fixture.

Requires DBKIT_POSTGRES_DSN for a dedicated test database. Scenarios overwrite
tables in the fixed dbkit_pg_* namespace. The direct runner neither resets nor
removes cluster storage; the Compose-backed tests/run_tests.sh resets its bind
directory at startup and retains it on exit.
"""
import unittest

from database_fixture import ServerFixture


class PostgresIntegration(ServerFixture):
    dsn_variable = "DBKIT_POSTGRES_DSN"

    def test_postgres_values_and_bindings(self):
        self.assertEqual(self.run_app("postgres-values"), ["postgres-values=true"])

    def test_postgres_errors_recovery_and_metadata(self):
        self.assertEqual(self.run_app("postgres-errors"), ["postgres-errors=true"])

    def test_postgres_parameter_type_boundaries(self):
        self.assertEqual(self.run_app("postgres-parameter-types"), ["postgres-parameter-types=true"])

    def test_postgres_transactions_and_lifecycle(self):
        self.assertEqual(self.run_app("postgres-transactions"), ["postgres-transactions=true"])

    def test_postgres_cancellation_and_busy_sibling(self):
        self.assertEqual(self.run_app("postgres-cancel"), ["postgres-cancel=true"])

    def test_postgres_cancelled_transaction_control(self):
        self.assertEqual(self.run_app("postgres-control-cancel"), ["postgres-control-cancel=true"])

    def test_postgres_same_statement_busy_and_reuse(self):
        self.assertEqual(self.run_app("postgres-wrapper-busy"), ["postgres-wrapper-busy=true"])

    def test_postgres_expression_slices_and_bindings(self):
        self.assertEqual(self.run_app("postgres-slices"), ["postgres-slices=true"])

    def test_postgres_local_validation_preserves_transaction_state(self):
        self.assertEqual(self.run_app("postgres-local-state"), ["postgres-local-state=true"])

    def test_postgres_native_error_survives_failed_recovery(self):
        self.assertEqual(self.run_app("postgres-original-cause"), ["postgres-original-cause=true"])

    def test_postgres_explicit_reprepare_recovers_schema_changes(self):
        self.assertEqual(self.run_app("postgres-reprepare"), ["postgres-reprepare=true"])


if __name__ == "__main__":
    unittest.main()
