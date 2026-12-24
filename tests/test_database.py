#!/usr/bin/env python3
"""Real CMotive EXZ/Parrot SQLite interoperability and native contract tests.

Python sqlite3 creates/inspects independent database files. It does not execute
CMotive. Native ASan/UBSan instruments host sources; external SQLite is the
pinned ordinary source build, and LeakSanitizer remains a separate gate.
"""
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BCC = Path(os.environ.get("CMOTIVE_TEST_COMPILER", os.environ.get("CMOTIVE_BCC", str(ROOT / "bin/CMotiveBCC"))))
VM = Path(os.environ.get("CMOTIVE_TEST_VM", os.environ.get("CMOTIVE_VM", str(ROOT / "bin/CMotive"))))
sys.path.insert(0, str(ROOT / "tools"))
import network_build


class DatabaseServices(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cmotive-database-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.serial = 0

    def compile(self, body):
        self.serial += 1
        source = self.directory / f"database-{self.serial}.CMOT"
        archive = self.directory / f"database-{self.serial}.exz"
        source.write_text("#####CMotive\nPlugin Sys::Database;\nPlugin Sys::String;\nPlugin Sys::File;\n" +
                          body + "\n#####CMotive-End\n", encoding="utf-8")
        result = subprocess.run([str(BCC), str(source), "-I", str(ROOT / "stdlib/include"), "-o", str(archive)],
                                capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode("utf-8", "replace"))
        self.assertTrue(archive.is_file())
        return archive

    def execute(self, archive, arguments=(), *, accepted=True, diagnostic=None, timeout=60):
        result = subprocess.run([str(VM), str(archive), "--", *map(str, arguments)], capture_output=True, timeout=timeout)
        output = result.stdout.decode("utf-8", "strict")
        errors = result.stderr.decode("utf-8", "replace")
        if accepted:
            self.assertEqual(result.returncode, 0, output + errors)
        else:
            self.assertGreater(result.returncode, 0, output + errors)
            self.assertLess(result.returncode, 128, output + errors)
            if diagnostic:
                self.assertIn(diagnostic, errors)
        return output, errors

    def run_source(self, body, **kwargs):
        return self.execute(self.compile(body), **kwargs)

    def test_available_version_and_unused_owner_destructors(self):
        output, _ = self.run_source("""I32 main () {
            connection:SQLiteConnection; statement:SQLiteStatement;
            If(!connection.Available() || connection.IsOpen() || statement.IsOpen()) {Return 1;}
            Println(connection.Version());
            If(connection.Close()!=0 || statement.Close()!=0) {Return 2;}
            If(!connection.OpenCreate(":memory:") || !connection.IsOpen()) {Return 3;}
            If(!statement.Prepare(&connection,"SELECT 1") || !statement.IsOpen()) {Return 4;}
            If(connection.Close()!=1 || statement.IsOpen()) {Return 5;}
            If(statement.Close()!=1 || statement.Close()!=0) {Return 6;}
            Return 0;
        }""")
        self.assertRegex(output.strip(), r"^3\.\d+\.\d+$")

    def test_database_file_interoperates_with_python_both_directions(self):
        path, blobs = self.directory / "records.sqlite", self.directory / "values.bin"
        rows = [
            (1, -(2**63), -17.25, "München", b"\0\xff\x80A", None),
            (2, 2**63-1, 0.5, "O'Reilly; quoted", bytes(range(256)), "present"),
            (3, 9007199254740993, 1024.125, "東京", b"", None),
        ]
        with sqlite3.connect(path) as independent:
            independent.execute("CREATE TABLE records(id INTEGER PRIMARY KEY,n INTEGER,value REAL,name TEXT,payload BLOB,optional TEXT)")
            independent.executemany("INSERT INTO records VALUES(?,?,?,?,?,?)", rows)
        blobs.write_bytes(b"")
        archive = self.compile("""I32 main argc:I32 argv:Char** () {
            connection:SQLiteConnection; statement:SQLiteStatement; file:File; payload:Uchar[8192];
            If(!connection.OpenCreate(argv[1])) {Return 1;}
            If(!statement.Prepare(&connection,"SELECT id,n,value,name,payload,optional FROM records ORDER BY id")) {Return 2;}
            If(statement.ColumnCount()!=6 || statement.ParameterCount()!=0) {Return 3;}
            state:Int=statement.Step();
            While(state==1) {
                Println(statement.ColumnInt(0)); Println(statement.ColumnInt(1)); Println(statement.ColumnDouble(2));
                Println(statement.ColumnText(3)); count:Int=statement.ColumnBytes(4); Println(count);
                Println(statement.ColumnType(5)); optional:Char*=statement.ColumnText(5);
                If(optional==Null) {Println("<NULL>");} Else {Println(optional);}
                If(statement.CopyBlob(4,0,payload,count)!=count) {Return 4;}
                If(!file.open(argv[2],"ab")) {Return 5;}
                If(file.write(payload,count)!=count) {Return 6;} file.close();
                state=statement.Step();
            }
            If(state!=0 || statement.Step()!=0) {Return 7;}
            If(!statement.Prepare(&connection,"INSERT INTO records VALUES(?1,?2,?3,?4,?5,?6)")) {Return 8;}
            marker:Uchar[5]={0,1,128,255,7};
            If(!statement.BindInt(1,4) || !statement.BindInt(2,9007199254740993)) {Return 9;}
            If(!statement.BindDouble(3,3.125) || !statement.BindText(4,"from CMotive ✓")) {Return 10;}
            If(!statement.BindBlob(5,marker,5) || !statement.BindNull(6)) {Return 11;}
            If(statement.Step()!=0 || connection.Changes()!=1 || connection.LastInsertRowId()!=4) {Return 12;}
            Return 0;
        }""")
        output, _ = self.execute(archive, [path, blobs])
        lines = output.splitlines()
        self.assertEqual(len(lines), 7*len(rows))
        for offset, row in enumerate(rows):
            actual = lines[7*offset:7*(offset+1)]
            self.assertEqual([int(actual[0]), int(actual[1])], [row[0], row[1]])
            self.assertEqual(float(actual[2]), row[2])
            self.assertEqual(actual[3], row[3])
            self.assertEqual(int(actual[4]), len(row[4]))
            self.assertEqual(actual[5:], ["5", "<NULL>"] if row[5] is None else ["3", row[5]])
        self.assertEqual(blobs.read_bytes(), b"".join(row[4] for row in rows))
        with sqlite3.connect(path) as independent:
            self.assertEqual(independent.execute("SELECT * FROM records ORDER BY id").fetchall(),
                             rows + [(4, 9007199254740993, 3.125, "from CMotive ✓", b"\0\1\x80\xff\7", None)])

    def test_transactions_constraints_and_statement_recovery(self):
        output, _ = self.run_source("""I32 main () {
            connection:SQLiteConnection; statement:SQLiteStatement;
            If(!connection.OpenCreate(":memory:")) {Return 1;}
            If(!connection.Exec("CREATE TABLE item(id INTEGER PRIMARY KEY,name TEXT UNIQUE)")) {Return 2;}
            If(!connection.AutoCommit() || !connection.Exec("BEGIN IMMEDIATE") || connection.AutoCommit()) {Return 3;}
            If(!connection.Exec("INSERT INTO item VALUES(1,'rolled back')") || !connection.Exec("ROLLBACK")) {Return 4;}
            If(!connection.Exec("BEGIN") || !connection.Exec("INSERT INTO item VALUES(7,'first')") || !connection.Exec("COMMIT")) {Return 5;}
            If(!statement.Prepare(&connection,"INSERT INTO item VALUES(?1,?2)")) {Return 6;}
            If(!statement.BindInt(1,8) || !statement.BindText(2,"first")) {Return 7;}
            If(statement.Step()!=-1 || (statement.ErrorCode()&255)!=19) {Return 8;}
            If(statement.Reset()) {Return 9;}
            If(!statement.BindText(2,"second") || statement.Step()!=0 || statement.Step()!=0) {Return 10;}
            If(!statement.Prepare(&connection,"SELECT sum(id),count(*) FROM item") || statement.Step()!=1) {Return 11;}
            If(statement.ColumnInt(0)!=15 || statement.ColumnInt(1)!=2) {Return 12;}
            If(!connection.Exec("CREATE TABLE child(parent INTEGER REFERENCES item(id))")) {Return 13;}
            If(connection.Exec("INSERT INTO child VALUES(99)") || (connection.ErrorCode()&255)!=19) {Return 14;}
            If(!connection.Exec("SAVEPOINT local_save") || !connection.Exec("INSERT INTO child VALUES(7)")) {Return 15;}
            If(!connection.Exec("ROLLBACK TO local_save") || !connection.Exec("RELEASE local_save")) {Return 16;}
            Println("transactions and recovery"); Return 0;
        }""")
        self.assertEqual(output, "transactions and recovery\n")

    def test_read_only_failed_open_and_busy_recovery(self):
        path, missing = self.directory / "read.sqlite", self.directory / "absent.sqlite"
        with sqlite3.connect(path) as independent:
            independent.execute("CREATE TABLE item(value INTEGER)")
            independent.execute("INSERT INTO item VALUES(17)")
        archive = self.compile("""I32 main argc:I32 argv:Char** () {
            connection:SQLiteConnection; statement:SQLiteStatement;
            If(connection.OpenReadOnly(argv[2]) || connection.IsOpen() || (connection.ErrorCode()&255)!=14) {Return 1;}
            If(!connection.OpenReadOnly(argv[1])) {Return 2;}
            If(connection.Exec("INSERT INTO item VALUES(99)") || (connection.ErrorCode()&255)!=8) {Return 3;}
            If(!statement.Prepare(&connection,"SELECT sum(value) FROM item") || statement.Step()!=1) {Return 4;}
            Println(statement.ColumnInt(0)); Return 0;
        }""")
        output, _ = self.execute(archive, [path, missing])
        self.assertEqual(output, "17\n")
        self.assertFalse(missing.exists())
        busy = self.compile("""I32 main argc:I32 argv:Char** () {
            connection:SQLiteConnection;
            If(!connection.OpenCreate(argv[1]) || !connection.BusyTimeout(0)) {Return 1;}
            If(connection.Exec("INSERT INTO item VALUES(1)")) {Println(1);} Else {Println(0);}
            Println(connection.ErrorCode()&255); Return 0;
        }""")
        locker = sqlite3.connect(path, isolation_level=None)
        try:
            locker.execute("BEGIN IMMEDIATE")
            output, _ = self.execute(busy, [path])
            self.assertEqual(output, "0\n5\n")
            locker.execute("ROLLBACK")
            output, _ = self.execute(busy, [path])
            self.assertEqual(output, "1\n0\n")
        finally:
            locker.close()

    def test_bindings_snapshot_lifetime_reset_and_empty_values(self):
        output, _ = self.run_source("""Char* local_text () {
            connection:SQLiteConnection; statement:SQLiteStatement;
            If(!connection.OpenCreate(":memory:") || !statement.Prepare(&connection,"SELECT 'survives close'")) {Return Null;}
            If(statement.Step()!=1) {Return Null;} Return statement.ColumnText(0);
        }
        I32 main () {
            connection:SQLiteConnection; statement:SQLiteStatement; string:CString;
            If(!connection.OpenCreate(":memory:") || !statement.Prepare(&connection,"SELECT ?1,?2,?3")) {Return 1;}
            letters:Char[4]={65,66,67,0}; octets:Uchar[3]={0,128,255}; output:Uchar[8];
            If(!statement.BindText(1,letters) || !statement.BindBlob(2,octets,3) || !statement.BindNull(3)) {Return 2;}
            letters[0]=88; octets[1]=7;
            If(statement.Step()!=1) {Return 3;} string.Set(statement.ColumnText(0)); If(!string.Equals("ABC")) {Return 3;}
            For(i:Int=0;i<8;i++){output[i]=165;}
            If(statement.CopyBlob(1,1,output,2)!=2 || output[0]!=128 || output[1]!=255 || output[2]!=165) {Return 4;}
            snapshot:Char*=statement.ColumnText(0);
            If(!statement.Reset() || statement.Step()!=1) {Return 5;} string.Set(statement.ColumnText(0)); If(!string.Equals("ABC")) {Return 5;}
            If(!statement.Reset() || !statement.ClearBindings() || statement.Step()!=1) {Return 6;}
            If(statement.ColumnType(0)!=5 || statement.ColumnText(0)!=Null) {Return 7;}
            If(!statement.Reset() || !statement.BindText(1,"") || !statement.BindBlob(2,octets,0)) {Return 8;}
            If(statement.Step()!=1 || statement.ColumnType(0)!=3 || statement.ColumnType(1)!=4) {Return 9;}
            If(statement.ColumnBytes(0)!=0 || statement.ColumnBytes(1)!=0 || statement.CopyBlob(1,0,output,0)!=0) {Return 10;}
            connection.Close(); statement.Close();
            Println(snapshot); Println(local_text()); Return 0;
        }""")
        self.assertEqual(output, "ABC\nsurvives close\n")

    def test_single_statement_and_configuration_policy(self):
        archive = self.compile("""I32 main argc:I32 argv:Char** () {
            connection:SQLiteConnection; statement:SQLiteStatement;
            If(!connection.OpenCreate(":memory:")) {Return 1;}
            If(connection.Exec(argv[1]) || connection.ErrorCode()==0) {Return 2;}
            Println(connection.ErrorMessage());
            If(!statement.Prepare(&connection,"SELECT count(*) FROM sqlite_schema WHERE name='accidental'") || statement.Step()!=1) {Return 3;}
            If(statement.ColumnInt(0)!=0) {Return 4;}
            Return 0;
        }""")
        for sql in ["", "-- comment only", "SELECT 1", "CREATE TABLE accidental(x); SELECT 1",
                    "CREATE TABLE accidental(x); PRAGMA foreign_keys=OFF", "CREATE TABLE accidental(x); /* incomplete",
                    "PRAGMA trusted_schema=ON", "PRAGMA foreign_keys=OFF", "PRAGMA writable_schema=ON",
                    "PRAGMA journal_mode=OFF", "ATTACH ':memory:' AS extra", "SELECT load_extension('unused')"]:
            with self.subTest(sql=sql):
                output, _ = self.execute(archive, [sql])
                self.assertTrue(output.strip())

    def test_row_and_progress_limits_are_recoverable(self):
        output, _ = self.run_source("""I32 main () {
            connection:SQLiteConnection; statement:SQLiteStatement;
            If(!connection.OpenCreate(":memory:") || !statement.Prepare(&connection,"VALUES(1),(2),(3),(4)",3)) {Return 1;}
            For(i:Int=1;i<=3;i++){If(statement.Step()!=1 || statement.ColumnInt(0)!=i){Return 2;}}
            If(statement.Step()!=-1 || statement.ErrorCode()!=18) {Return 3;}
            If(!statement.Reset() || statement.Step()!=1) {Return 4;}
            If(!statement.Prepare(&connection,"WITH RECURSIVE sequence(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM sequence WHERE n<10000000) SELECT sum(n) FROM sequence")) {Return 5;}
            If(statement.Step()!=-1 || statement.ErrorCode()!=9) {Return 6;}
            If(statement.Reset()) {Return 7;}
            If(!statement.Prepare(&connection,"SELECT 42") || statement.Step()!=1 || statement.ColumnInt(0)!=42) {Return 8;}
            Println("bounded"); Return 0;
        }""")
        self.assertEqual(output, "bounded\n")

    def test_invalid_states_types_bounds_and_handles_halt(self):
        before = """I32 main () { connection:SQLiteConnection; statement:SQLiteStatement;
            If(!connection.OpenCreate(":memory:") || !statement.Prepare(&connection,"SELECT ?1")) {Return 50;}
        """
        cases = [
            ("statement.ColumnInt(0);", "current row"),
            ("statement.BindInt(0,1);", "parameter index"),
            ("statement.BindInt(2,1);", "parameter index"),
            ("statement.Step(); statement.BindInt(1,2);", "bindings require"),
            ("statement.Step(); statement.ClearBindings();", "ClearBindings requires"),
            ("statement.BindText(1,\"text\"); statement.Step(); statement.ColumnInt(0);", "not INTEGER"),
            ("statement.BindInt(1,4); statement.Step(); statement.ColumnText(0);", "not TEXT"),
            ("statement.BindNull(1); statement.Step(); value:Uchar[2]; statement.CopyBlob(0,0,value,0);", "not BLOB"),
            ("statement.Step(); statement.ColumnType(1);", "column index"),
            ("bytes:Uchar[2]; statement.BindBlob(1,bytes,3);", "byte count"),
            ("bad:Uchar[2]={128,0}; statement.BindText(1,(Char*)bad);", "database text"),
            ("connection.BusyTimeout(60001);", "busy timeout"),
            ("statement.Prepare(&connection,\"SELECT 1\",0);", "row limit"),
            ("connection.Close(); statement.Step();", "connection is closed"),
            ("cmotive_sys_db_statement_step(connection.Handle());", "wrong type"),
            ("saved:Void*=connection.Handle(); connection.Close(); cmotive_sys_db_connection_is_open(saved);", "closed managed host resource"),
            ("statement.Prepare(&connection,\"SELECT char(65,0,66)\"); statement.Step(); statement.ColumnText(0);", "text column"),
            ("statement.Prepare(&connection,\"SELECT CAST(x'80' AS TEXT)\"); statement.Step(); statement.ColumnText(0);", "text column"),
        ]
        for body, diagnostic in cases:
            with self.subTest(body=body):
                self.run_source(before + body + "Return 0;}", accepted=False, diagnostic=diagnostic)

    def test_connection_close_rolls_back_and_scoped_owners_recycle(self):
        path = self.directory / "rollback.sqlite"
        with sqlite3.connect(path) as independent:
            independent.execute("CREATE TABLE item(value INTEGER)")
        archive = self.compile("""I32 main argc:I32 argv:Char** () {
            connection:SQLiteConnection; statement:SQLiteStatement;
            If(!connection.OpenCreate(argv[1]) || !connection.Exec("BEGIN") || !connection.Exec("INSERT INTO item VALUES(99)")) {Return 1;}
            If(!statement.Prepare(&connection,"SELECT value FROM item") || statement.Step()!=1) {Return 2;}
            connection.Close(); If(statement.IsOpen()) {Return 3;} statement.Close();
            For(i:Int=0;i<4100;i++) {
                scoped:SQLiteConnection; child:SQLiteStatement;
                If(!scoped.OpenCreate(":memory:") || !child.Prepare(&scoped,"SELECT 1") || child.Step()!=1) {Return 4;}
            }
            Println("recycled"); Return 0;
        }""")
        output, _ = self.execute(archive, [path], timeout=90)
        self.assertEqual(output, "recycled\n")
        with sqlite3.connect(path) as independent:
            self.assertEqual(independent.execute("SELECT * FROM item").fetchall(), [])

    def native_contracts(self, mode):
        binary = self.directory / ("native-" + mode)
        command = ["cc", "-std=c11", "-O1", "-g", "-Isrc", "-Wall", "-Wextra", "-Wpedantic", "-Werror"]
        if mode == "asan-ubsan":
            command += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
        if mode != "disabled":
            command += network_build.compile_flags(ROOT)
        command += ["tests/test_database.c", "src/host_services.c", "src/host_extended.c", "src/extended80.c", "src/extended80_parse.c", "src/extended80_decimal.c", "src/extended80_hex.c", "src/platform.c", *network_build.extension_sources(ROOT)]
        if mode != "disabled":
            command += network_build.link_flags(ROOT)
        command += ["-lm", "-pthread", "-o", str(binary)]
        built = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=180)
        self.assertEqual(built.returncode, 0, (built.stdout+built.stderr).decode("utf-8", "replace"))
        environment = dict(os.environ, ASAN_OPTIONS="detect_leaks=0:halt_on_error=1",
                           UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1")
        checked = subprocess.run([str(binary), str(self.directory / "native.sqlite")], cwd=ROOT,
                                 env=environment, capture_output=True, timeout=90)
        output = (checked.stdout+checked.stderr).decode("utf-8", "replace")
        self.assertEqual(checked.returncode, 0, output)
        expected = 19 if mode == "disabled" else 86906
        self.assertRegex(output, rf"database: {expected} checks passed")
        print(f"SQLite native {mode}: {expected} checks passed", flush=True)

    def test_native_ordinary(self):
        self.native_contracts("ordinary")

    def test_native_asan_ubsan(self):
        self.native_contracts("asan-ubsan")

    def test_native_disabled(self):
        self.native_contracts("disabled")


if __name__ == "__main__":
    unittest.main()
