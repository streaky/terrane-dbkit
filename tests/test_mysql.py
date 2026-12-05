"""Real MySQL-protocol scenarios against a dedicated MariaDB database.

Requires DBKIT_MYSQL_DSN. Scenarios overwrite tables in the dbkit_mysql_*
namespace. Use run_tests.sh --mysql-only to manage a disposable local server.
"""
import unittest

from database_fixture import ServerFixture


class MysqlIntegration(ServerFixture):
    dsn_variable = "DBKIT_MYSQL_DSN"

    def test_values_rebinding_and_empty_result_metadata(self):
        self.assertEqual(self.run_app("mysql-values"), ["mysql-values=true"])

    def test_native_and_local_errors_allow_transaction_reuse(self):
        self.assertEqual(self.run_app("mysql-errors"), ["mysql-errors=true"])

    def test_raw_and_implicit_transaction_state_and_buffering(self):
        self.assertEqual(self.run_app("mysql-transactions"), ["mysql-transactions=true"])

    def test_cancelled_query_retires_connection_and_rolls_back(self):
        self.assertEqual(self.run_app("mysql-cancel"), ["mysql-cancel=true"])


if __name__ == "__main__":
    unittest.main()
