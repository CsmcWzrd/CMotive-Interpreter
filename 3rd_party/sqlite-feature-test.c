/* CMotive's bounded qualification of the pinned SQLite build configuration.
 * This is not the complete upstream SQLite regression suite. */
#include <sqlite3.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static atomic_uint checks;

#define CHECK(expression) do { \
    atomic_fetch_add_explicit(&checks, 1U, memory_order_relaxed); \
    if (!(expression)) { \
        fprintf(stderr, "SQLite qualification failed at line %d: %s\n", __LINE__, #expression); \
        exit(1); \
    } \
} while (0)

static sqlite3_int64 scalar(sqlite3 *database, const char *sql) {
    sqlite3_stmt *statement = NULL;
    sqlite3_int64 value;
    CHECK(sqlite3_prepare_v2(database, sql, -1, &statement, NULL) == SQLITE_OK);
    CHECK(sqlite3_step(statement) == SQLITE_ROW);
    value = sqlite3_column_int64(statement, 0);
    CHECK(sqlite3_step(statement) == SQLITE_DONE);
    CHECK(sqlite3_finalize(statement) == SQLITE_OK);
    return value;
}

static void *increment_counter(void *argument) {
    sqlite3 *database = argument;
    sqlite3_stmt *statement = NULL;
    CHECK(sqlite3_prepare_v2(database, "UPDATE counter SET value=value+1", -1, &statement, NULL) == SQLITE_OK);
    for (unsigned index = 0; index < 100; ++index) {
        CHECK(sqlite3_step(statement) == SQLITE_DONE);
        CHECK(sqlite3_reset(statement) == SQLITE_OK);
    }
    CHECK(sqlite3_finalize(statement) == SQLITE_OK);
    return NULL;
}

int main(int argc, char **argv) {
    sqlite3 *database = NULL, *other = NULL;
    sqlite3_stmt *statement = NULL;
    unsigned char blob[] = {0, 255, 17, 0};
    const char text[] = {'a', 0, 'b'};
    pthread_t workers[2];
    char filename[4096], sidecar[4112];
    int descriptor, setting = -1;
    CHECK(argc == 2);
    CHECK(strcmp(SQLITE_VERSION, "3.55.0") == 0);
    CHECK(strcmp(sqlite3_libversion(), SQLITE_VERSION) == 0);
    CHECK(strcmp(sqlite3_sourceid(), SQLITE_SOURCE_ID) == 0);
    CHECK(sqlite3_threadsafe() == 1);
    CHECK(sqlite3_compileoption_used("THREADSAFE=1"));
    CHECK(sqlite3_compileoption_used("OMIT_LOAD_EXTENSION"));
    CHECK(sqlite3_compileoption_used("OMIT_SHARED_CACHE"));
    CHECK(sqlite3_compileoption_used("ENABLE_API_ARMOR"));
    CHECK(sqlite3_compileoption_used("DQS=0"));
    CHECK(sqlite3_open_v2(":memory:", &database, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE | SQLITE_OPEN_FULLMUTEX, NULL) == SQLITE_OK);
    CHECK(sqlite3_db_mutex(database) != NULL);
    CHECK(sqlite3_db_config(database, SQLITE_DBCONFIG_TRUSTED_SCHEMA, -1, &setting) == SQLITE_OK && setting == 0);
    CHECK(sqlite3_db_config(database, SQLITE_DBCONFIG_DQS_DML, -1, &setting) == SQLITE_OK && setting == 0);
    CHECK(sqlite3_db_config(database, SQLITE_DBCONFIG_DQS_DDL, -1, &setting) == SQLITE_OK && setting == 0);
    CHECK(sqlite3_db_config(database, SQLITE_DBCONFIG_ENABLE_FKEY, -1, &setting) == SQLITE_OK && setting == 1);
    CHECK(sqlite3_db_config(database, SQLITE_DBCONFIG_DEFENSIVE, 1, &setting) == SQLITE_OK && setting == 1);
    CHECK(sqlite3_prepare_v2(database, "SELECT load_extension('unused')", -1, &statement, NULL) == SQLITE_ERROR);
    CHECK(statement == NULL);
    CHECK(strstr(sqlite3_errmsg(database), "no such function") != NULL);
    CHECK(sqlite3_prepare_v2(database, "SELECT \"not-a-column\"", -1, &statement, NULL) == SQLITE_ERROR);
    CHECK(statement == NULL);
    CHECK(sqlite3_exec(database, "CREATE TABLE payload(id INTEGER PRIMARY KEY, i INTEGER, r REAL, t TEXT, b BLOB, n);", NULL, NULL, NULL) == SQLITE_OK);
    CHECK(sqlite3_prepare_v2(database, "INSERT INTO payload VALUES(1,?1,?2,?3,?4,?5)", -1, &statement, NULL) == SQLITE_OK);
    CHECK(sqlite3_bind_parameter_count(statement) == 5);
    CHECK(!sqlite3_stmt_readonly(statement));
    CHECK(sqlite3_bind_int64(statement, 1, INT64_MAX) == SQLITE_OK);
    CHECK(sqlite3_bind_double(statement, 2, 7.125) == SQLITE_OK);
    CHECK(sqlite3_bind_text(statement, 3, text, (int)sizeof(text), SQLITE_TRANSIENT) == SQLITE_OK);
    CHECK(sqlite3_bind_blob(statement, 4, blob, (int)sizeof(blob), SQLITE_TRANSIENT) == SQLITE_OK);
    CHECK(sqlite3_bind_null(statement, 5) == SQLITE_OK);
    CHECK(sqlite3_bind_null(statement, 6) == SQLITE_RANGE);
    CHECK(sqlite3_step(statement) == SQLITE_DONE);
    CHECK(sqlite3_changes64(database) == 1);
    CHECK(sqlite3_finalize(statement) == SQLITE_OK);
    statement = NULL;
    CHECK(sqlite3_prepare_v2(database, "SELECT i,r,t,b,n FROM payload", -1, &statement, NULL) == SQLITE_OK);
    CHECK(sqlite3_stmt_readonly(statement));
    CHECK(sqlite3_column_count(statement) == 5);
    CHECK(sqlite3_step(statement) == SQLITE_ROW);
    CHECK(sqlite3_column_type(statement, 0) == SQLITE_INTEGER);
    CHECK(sqlite3_column_int64(statement, 0) == INT64_MAX);
    CHECK(sqlite3_column_double(statement, 1) == 7.125);
    CHECK(sqlite3_column_bytes(statement, 2) == (int)sizeof(text));
    CHECK(memcmp(sqlite3_column_text(statement, 2), text, sizeof(text)) == 0);
    CHECK(sqlite3_column_type(statement, 3) == SQLITE_BLOB);
    CHECK(sqlite3_column_bytes(statement, 3) == (int)sizeof(blob));
    CHECK(memcmp(sqlite3_column_blob(statement, 3), blob, sizeof(blob)) == 0);
    CHECK(sqlite3_column_type(statement, 4) == SQLITE_NULL);
    CHECK(sqlite3_step(statement) == SQLITE_DONE);
    CHECK(sqlite3_finalize(statement) == SQLITE_OK);
    statement = NULL;
    CHECK(scalar(database, "SELECT json_extract('{\"answer\":42}', '$.answer')") == 42);
    CHECK(sqlite3_exec(database, "CREATE TABLE parent(id INTEGER PRIMARY KEY); CREATE TABLE child(id INTEGER REFERENCES parent(id));", NULL, NULL, NULL) == SQLITE_OK);
    CHECK(sqlite3_exec(database, "INSERT INTO child VALUES(9)", NULL, NULL, NULL) == SQLITE_CONSTRAINT);
    CHECK(sqlite3_exec(database, "BEGIN; INSERT INTO payload(id) VALUES(2);", NULL, NULL, NULL) == SQLITE_OK);
    CHECK(scalar(database, "SELECT count(*) FROM payload") == 2);
    CHECK(sqlite3_exec(database, "ROLLBACK", NULL, NULL, NULL) == SQLITE_OK);
    CHECK(scalar(database, "SELECT count(*) FROM payload") == 1);
    CHECK(sqlite3_exec(database, "CREATE TABLE counter(value INTEGER); INSERT INTO counter VALUES(0)", NULL, NULL, NULL) == SQLITE_OK);
    CHECK(pthread_create(&workers[0], NULL, increment_counter, database) == 0);
    CHECK(pthread_create(&workers[1], NULL, increment_counter, database) == 0);
    CHECK(pthread_join(workers[0], NULL) == 0);
    CHECK(pthread_join(workers[1], NULL) == 0);
    CHECK(scalar(database, "SELECT value FROM counter") == 200);
    CHECK(sqlite3_prepare_v2(database, "PRAGMA integrity_check", -1, &statement, NULL) == SQLITE_OK);
    CHECK(sqlite3_step(statement) == SQLITE_ROW);
    CHECK(strcmp((const char *)sqlite3_column_text(statement, 0), "ok") == 0);
    CHECK(sqlite3_close(database) == SQLITE_BUSY);
    CHECK(sqlite3_finalize(statement) == SQLITE_OK);
    statement = NULL;
    CHECK(sqlite3_close(database) == SQLITE_OK);
    database = NULL;
    CHECK(snprintf(filename, sizeof(filename), "%s/sqlite-qualification-XXXXXX", argv[1]) < (int)sizeof(filename));
    descriptor = mkstemp(filename);
    CHECK(descriptor >= 0);
    CHECK(close(descriptor) == 0);
    CHECK(sqlite3_open_v2(filename, &database, SQLITE_OPEN_READWRITE | SQLITE_OPEN_FULLMUTEX, NULL) == SQLITE_OK);
    CHECK(sqlite3_exec(database, "PRAGMA journal_mode=WAL; CREATE TABLE stored(value INTEGER); INSERT INTO stored VALUES(17);", NULL, NULL, NULL) == SQLITE_OK);
    CHECK(scalar(database, "PRAGMA synchronous") == 2);
    CHECK(sqlite3_open_v2(filename, &other, SQLITE_OPEN_READWRITE | SQLITE_OPEN_FULLMUTEX, NULL) == SQLITE_OK);
    CHECK(sqlite3_busy_timeout(other, 10) == SQLITE_OK);
    CHECK(sqlite3_exec(database, "BEGIN IMMEDIATE", NULL, NULL, NULL) == SQLITE_OK);
    CHECK(sqlite3_exec(other, "INSERT INTO stored VALUES(18)", NULL, NULL, NULL) == SQLITE_BUSY);
    CHECK(sqlite3_exec(database, "ROLLBACK", NULL, NULL, NULL) == SQLITE_OK);
    CHECK(sqlite3_exec(other, "INSERT INTO stored VALUES(18)", NULL, NULL, NULL) == SQLITE_OK);
    CHECK(sqlite3_close(other) == SQLITE_OK);
    other = NULL;
    CHECK(sqlite3_close(database) == SQLITE_OK);
    database = NULL;
    CHECK(sqlite3_open_v2(filename, &database, SQLITE_OPEN_READONLY | SQLITE_OPEN_FULLMUTEX, NULL) == SQLITE_OK);
    CHECK(scalar(database, "SELECT sum(value) FROM stored") == 35);
    CHECK(sqlite3_exec(database, "INSERT INTO stored VALUES(19)", NULL, NULL, NULL) == SQLITE_READONLY);
    CHECK(sqlite3_close(database) == SQLITE_OK);
    CHECK(unlink(filename) == 0);
    CHECK(snprintf(sidecar, sizeof(sidecar), "%s-wal", filename) < (int)sizeof(sidecar));
    (void)unlink(sidecar);
    CHECK(snprintf(sidecar, sizeof(sidecar), "%s-shm", filename) < (int)sizeof(sidecar));
    (void)unlink(sidecar);
    CHECK(sqlite3_shutdown() == SQLITE_OK);
    printf("SQLite %s: %u build-configuration checks passed; serialized concurrent updates=200; extensions=omitted; CLI=not-built\n",
           sqlite3_libversion(), atomic_load_explicit(&checks, memory_order_relaxed));
    return 0;
}
