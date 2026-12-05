# Terrane dbkit

![A highlighted database row disappears during a transaction and returns when the deletion is rolled back.](docs/assets/rollback.svg)

`streaky/dbkit` lets a [Terrane](https://github.com/streaky/terrane) application run SQL against SQLite, PostgreSQL, or MySQL through one async connection API. You write the SQL; dbkit binds named parameters, returns typed values, and lets you decide when to commit or roll back. It’s a database driver package, not an ORM or a connection pool.

[Try SQLite](#try-a-transaction) · [Connect an application](docs/src/records/guides/introduction.yaml) · [Driver guide](docs/src/records/drivers/index.yaml) · [Full reference](docs/src/manual.yaml)

## Try a transaction

From the **dbkit package root**, with `terrane` on your `PATH`, run the in-memory SQLite example. No database server or credentials are needed.

```sh
terrane run examples/basic
```

```text
1
hello dbkit
hello dbkit
```

The [example](examples/basic/src/main.trn) inserts one row and commits it. The first read returns the note. Then it deletes the note in a new transaction and rolls that transaction back. The second read returns the same note: the insert survived, the delete didn’t.

## Use it in an application

- **Connect to your database.** Choose `sqlite` for an in-memory database or a local file, or pass a connection URL to `postgres` or `mysql`. For MariaDB, use the `mysql` driver and a `mysql://` URL. The connection API stays the same; SQL syntax and column types still depend on the backend. See [setup and required capabilities](docs/src/records/guides/introduction.yaml).
- **Bind values, not SQL fragments.** Write `WHERE id = :id`, bind `id` to an `integer-value`, and execute the prepared statement. Read a column by name or position. `fetch` returns `none` when there are no more rows, not when a column contains SQL `NULL`. The [first database tutorial](docs/src/records/tutorials/basic-database.yaml) walks through the complete program.
- **Plan for buffered reads and one operation per connection.** Results remain readable after the connection closes, but they’re held in memory rather than streamed. Overlapping operations on a shared connection are rejected, not queued. The [HTTP example](examples/http/README.md) uses a separate connection per request; the [API reference](docs/src/records/api/database.yaml) covers transactions, cancellation, and structured errors.

[Testing dbkit](docs/testing.md) · [SQLite](docs/src/records/drivers/sqlite.yaml) · [PostgreSQL](docs/src/records/drivers/postgresql.yaml) · [MySQL](docs/src/records/drivers/mysql.yaml)
