/* SQLite lifecycle, typed bindings and bounded-query contracts. Boost 1.0. */
#include "host_extensions.h"
#include <errno.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(CMOTIVE_HAVE_NETWORK)
#include <sqlite3.h>
#endif

static unsigned checks;
static char error[512];
#define CHECK(x) do {++checks;if(!(x)){fprintf(stderr,"database check failed %s:%d: %s; %s\n",__FILE__,__LINE__,#x,error);exit(1);}} while(0)
static cm_host_value integer(int64_t n){cm_host_value v={0};v.kind=CM_HOST_INTEGER;v.integer=n;return v;}
static cm_host_value handle(int64_t n){cm_host_value v=integer(n);v.kind=CM_HOST_HANDLE;return v;}
static cm_host_value text(const char *s){cm_host_value v={0};v.kind=CM_HOST_STRING;v.data=(unsigned char *)s;v.size=s?strlen(s):0;v.capacity=s?v.size+1:0;return v;}
static int invoke(cm_host_context *context,const char *name,cm_host_value *args,size_t count,cm_host_value *result){
    char operation[128];error[0]=0;snprintf(operation,sizeof(operation),"cmotive_sys_db_%s",name);
    return cm_host_call(context,operation,args,count,result,error,sizeof(error));
}
static cm_host_value call(cm_host_context *context,const char *name,cm_host_value *args,size_t count){
    cm_host_value result={0};CHECK(invoke(context,name,args,count,&result));return result;
}
static int64_t number(cm_host_context *context,const char *name,cm_host_value *args,size_t count){
    cm_host_value result=call(context,name,args,count);int64_t n=result.integer;
    CHECK(result.kind==CM_HOST_INTEGER||result.kind==CM_HOST_HANDLE);cm_host_value_clear(&result);return n;
}
static void rejected(cm_host_context *context,const char *name,cm_host_value *args,size_t count){
    cm_host_value result={0};int accepted=invoke(context,name,args,count,&result);
    if(accepted)snprintf(error,sizeof(error),"unexpected success: %s",name);
    CHECK(!accepted);CHECK(error[0]);CHECK(!result.data);cm_host_value_clear(&result);
}
static int64_t last_error(cm_host_context *context){
    cm_host_value result={0};int64_t n;
    CHECK(cm_host_call(context,"cmotive_sys_error_last",NULL,0,&result,error,sizeof(error)));
    n=result.integer;cm_host_value_clear(&result);return n;
}

#if defined(CMOTIVE_HAVE_NETWORK)
static cm_host_value bytes(void *p,size_t n){cm_host_value v={0};v.kind=CM_HOST_BYTES;v.data=p;v.size=v.capacity=n;return v;}
static cm_host_value real(double n){cm_host_value v={0};v.kind=CM_HOST_NUMBER;v.number=n;return v;}
static int64_t one(cm_host_context *context,const char *name,int64_t resource){cm_host_value a=handle(resource);return number(context,name,&a,1);}
static int64_t new_connection(cm_host_context *context,const char *path,int mode){
    int64_t id=number(context,"connection_new",NULL,0);cm_host_value a[3]={handle(id),text(path),integer(mode)};
    CHECK(id>INT32_MAX);CHECK(number(context,"connection_open",a,3)==1);return id;
}
static int execute(cm_host_context *context,int64_t connection,const char *sql){cm_host_value a[2]={handle(connection),text(sql)};return (int)number(context,"connection_exec",a,2);}
static int64_t prepare(cm_host_context *context,int64_t connection,const char *sql,int limit){
    cm_host_value a[3]={handle(connection),text(sql),integer(limit)};return number(context,"prepare",a,3);
}
static int64_t column(cm_host_context *context,const char *name,int64_t statement,int index){
    cm_host_value a[2]={handle(statement),integer(index)};return number(context,name,a,2);
}
static void expect_string(cm_host_context *context,const char *name,cm_host_value *a,size_t n,const char *expected){
    cm_host_value result=call(context,name,a,n);CHECK(result.kind==CM_HOST_STRING);
    if(expected){CHECK(result.data&&result.size==strlen(expected));CHECK(!strcmp((char *)result.data,expected));CHECK(result.owned&&!result.managed_owned);}
    else CHECK(!result.data&&!result.owned);
    cm_host_value_clear(&result);
}
static int64_t scalar(cm_host_context *context,int64_t connection,const char *sql){
    int64_t statement=prepare(context,connection,sql,100);int64_t n;
    CHECK(statement);CHECK(one(context,"statement_step",statement)==1);
    n=column(context,"statement_column_int",statement,0);CHECK(one(context,"statement_step",statement)==0);
    CHECK(one(context,"statement_close",statement)==1);return n;
}

static void text_and_sql_policy(cm_host_context *context,int64_t connection){
    cm_host_value a[4],result;int64_t statement;char *long_sql;
    a[0]=handle(connection);a[1]=text(":memory:");a[2]=integer(1);rejected(context,"connection_open",a,3);
    a[0]=handle(number(context,"connection_new",NULL,0));a[1]=text("");rejected(context,"connection_open",a,3);
    a[1]=text("file:ignored.sqlite?mode=rwc");rejected(context,"connection_open",a,3);
    a[1]=text(":memory:");a[2]=integer(0);rejected(context,"connection_open",a,3);
    a[2]=integer(2);rejected(context,"connection_open",a,3);
    a[1]=text(NULL);a[2]=integer(1);rejected(context,"connection_open",a,3);
    a[1]=text("\xc0\xaf");rejected(context,"connection_open",a,3);
    CHECK(one(context,"connection_close",a[0].integer)==1);
    CHECK(execute(context,connection,"CREATE TABLE sample(value INTEGER UNIQUE)")==1);
    CHECK(execute(context,connection,"INSERT INTO sample VALUES(11); /* one */ -- tail\n ; ")==1);
    CHECK(execute(context,connection,"INSERT INTO sample VALUES(12); INSERT INTO sample VALUES(13)")==0);
    CHECK(scalar(context,connection,"SELECT count(*) FROM sample")==1);
    CHECK(execute(context,connection,"SELECT 1")==0);
    CHECK(prepare(context,connection,"",10)==0);
    CHECK(prepare(context,connection,"-- only a comment",10)==0);
    CHECK(prepare(context,connection,"SELECT 1; /* unterminated",10)==0);
    CHECK(prepare(context,connection,"SELECT 1; invalid_tail",10)==0);
    CHECK(prepare(context,connection,"SELECT load_extension('never-loaded')",10)==0);
    CHECK(execute(context,connection,"ATTACH ':memory:' AS extra")==0);
    CHECK((one(context,"connection_error_code",connection)&255)==SQLITE_AUTH);
    CHECK(execute(context,connection,"PRAGMA foreign_keys=OFF")==0);
    CHECK(scalar(context,connection,"PRAGMA foreign_keys")==1);
    CHECK(execute(context,connection,"PRAGMA writable_schema=ON")==0);
    CHECK(execute(context,connection,"PRAGMA trusted_schema=ON")==0);
    CHECK(execute(context,connection,"PRAGMA journal_mode=OFF")==0);
    CHECK(execute(context,connection,"CREATE TABLE trigger_log(value INTEGER)")==1);
    CHECK(execute(context,connection,"CREATE TRIGGER after_sample AFTER INSERT ON sample BEGIN INSERT INTO trigger_log VALUES(NEW.value); INSERT INTO trigger_log VALUES(NEW.value+1); END;")==1);
    CHECK(execute(context,connection,"INSERT INTO sample VALUES(21)")==1);
    CHECK(scalar(context,connection,"SELECT count(*) FROM trigger_log")==2);
    statement=prepare(context,connection,"SELECT 'a;b' AS quoted; -- okay",10);CHECK(statement);
    CHECK(one(context,"statement_step",statement)==1);a[0]=handle(statement);a[1]=integer(0);
    expect_string(context,"statement_column_text",a,2,"a;b");CHECK(one(context,"statement_close",statement)==1);
    a[0]=handle(connection);a[1]=text("SELECT 1");a[2]=integer(0);rejected(context,"prepare",a,3);
    a[2]=integer(100001);rejected(context,"prepare",a,3);a[2]=integer(1);
    a[1]=text("SELECT '\xed\xa0\x80'");rejected(context,"prepare",a,3);
    a[1]=text("SELECT 1\0; SELECT 2");a[1].size=19;a[1].capacity=20;rejected(context,"prepare",a,3);
    long_sql=malloc(65538);CHECK(long_sql);memset(long_sql,' ',65537);long_sql[65537]=0;
    a[1]=text(long_sql);rejected(context,"prepare",a,3);free(long_sql);
    CHECK(prepare(context,connection,"SELECT ?129",10)==0);
    a[0]=handle(connection);a[1]=integer(-1);rejected(context,"connection_busy_timeout",a,2);
    a[1]=integer(60001);rejected(context,"connection_busy_timeout",a,2);
    a[1]=integer(0);CHECK(number(context,"connection_busy_timeout",a,2)==1);
    a[0]=handle(connection);result=call(context,"connection_error_message",a,1);CHECK(result.kind==CM_HOST_STRING);cm_host_value_clear(&result);
}

static void typed_values(cm_host_context *context,int64_t connection){
    cm_host_value a[5],snapshot,result;int64_t statement;unsigned char blob[]={0,1,128,255,7},output[8];char input[]="M\xc3\xbcnchen";
    statement=prepare(context,connection,"SELECT ?1 AS whole, ?2 AS fraction, ?3 AS letters, ?4 AS octets, ?5 AS absent",100);CHECK(statement);
    CHECK(one(context,"statement_parameter_count",statement)==5);CHECK(one(context,"statement_column_count",statement)==5);
    a[0]=handle(statement);a[1]=integer(0);expect_string(context,"statement_column_name",a,2,"whole");
    rejected(context,"statement_column_int",a,2);a[1]=integer(-1);rejected(context,"statement_column_name",a,2);
    a[1]=integer(5);rejected(context,"statement_column_name",a,2);
    a[1]=integer(0);a[2]=integer(3);rejected(context,"statement_bind_int",a,3);
    a[1]=integer(6);rejected(context,"statement_bind_int",a,3);
    a[1]=integer(1);a[2]=integer(INT64_MAX);CHECK(number(context,"statement_bind_int",a,3)==1);
    a[1]=integer(2);a[2]=real(NAN);rejected(context,"statement_bind_double",a,3);
    a[2]=real(INFINITY);rejected(context,"statement_bind_double",a,3);
    a[2]=real(-17.25);CHECK(number(context,"statement_bind_double",a,3)==1);
    a[1]=integer(3);a[2]=text(input);CHECK(number(context,"statement_bind_text",a,3)==1);memset(input,'x',sizeof(input)-1);
    a[1]=integer(4);a[2]=bytes(blob,sizeof(blob));a[3]=integer(sizeof(blob));CHECK(number(context,"statement_bind_blob",a,4)==1);memset(blob,0xaa,sizeof(blob));
    a[1]=integer(5);CHECK(number(context,"statement_bind_null",a,2)==1);
    CHECK(one(context,"statement_step",statement)==1);
    CHECK(column(context,"statement_column_int",statement,0)==INT64_MAX);
    a[1]=integer(0);result=call(context,"statement_column_double",a,2);CHECK(result.kind==CM_HOST_NUMBER&&isfinite(result.number));cm_host_value_clear(&result);
    CHECK(column(context,"statement_column_type",statement,0)==SQLITE_INTEGER);
    a[1]=integer(1);result=call(context,"statement_column_double",a,2);CHECK(result.number==-17.25);cm_host_value_clear(&result);
    rejected(context,"statement_column_int",a,2);rejected(context,"statement_column_text",a,2);
    a[1]=integer(2);expect_string(context,"statement_column_text",a,2,"M\xc3\xbcnchen");
    snapshot=call(context,"statement_column_text",a,2);CHECK(column(context,"statement_column_bytes",statement,2)==8);
    rejected(context,"statement_column_double",a,2);
    CHECK(column(context,"statement_column_type",statement,3)==SQLITE_BLOB);CHECK(column(context,"statement_column_bytes",statement,3)==5);
    CHECK(column(context,"statement_column_type",statement,4)==SQLITE_NULL);a[1]=integer(4);expect_string(context,"statement_column_text",a,2,NULL);
    a[1]=integer(0);rejected(context,"statement_column_bytes",a,2);
    a[1]=integer(3);a[2]=integer(1);memset(output,0xa5,sizeof(output));a[3]=bytes(output,sizeof(output));a[4]=integer(3);
    CHECK(number(context,"statement_column_blob_copy",a,5)==3&&a[3].size==3);
    CHECK(output[0]==1&&output[1]==128&&output[2]==255&&output[3]==0xa5);
    memset(output,0xa5,sizeof(output));a[3].size=7;a[2]=integer(5);a[4]=integer(1);
    rejected(context,"statement_column_blob_copy",a,5);CHECK(a[3].size==7);for(size_t i=0;i<sizeof(output);++i)CHECK(output[i]==0xa5);
    a[2]=integer(-1);a[4]=integer(0);rejected(context,"statement_column_blob_copy",a,5);
    a[2]=integer(0);a[4]=integer(9);rejected(context,"statement_column_blob_copy",a,5);
    a[1]=integer(1);a[2]=integer(1);rejected(context,"statement_bind_int",a,3);
    CHECK(one(context,"statement_step",statement)==0);CHECK(one(context,"statement_step",statement)==0);
    rejected(context,"statement_column_int",a,2);rejected(context,"statement_bind_int",a,3);
    CHECK(one(context,"statement_reset",statement)==1);CHECK(one(context,"statement_step",statement)==1);
    CHECK(column(context,"statement_column_int",statement,0)==INT64_MAX);
    CHECK(one(context,"statement_reset",statement)==1);a[1]=integer(1);a[2]=integer(INT64_MIN);
    CHECK(number(context,"statement_bind_int",a,3)==1);CHECK(one(context,"statement_step",statement)==1);
    CHECK(column(context,"statement_column_int",statement,0)==INT64_MIN);
    CHECK(one(context,"statement_reset",statement)==1);CHECK(one(context,"statement_clear_bindings",statement)==1);
    CHECK(one(context,"statement_step",statement)==1);for(int i=0;i<5;++i)CHECK(column(context,"statement_column_type",statement,i)==SQLITE_NULL);
    CHECK(one(context,"statement_close",statement)==1);CHECK(!strcmp((char *)snapshot.data,"M\xc3\xbcnchen"));cm_host_value_clear(&snapshot);
    statement=prepare(context,connection,"SELECT ?1, ?2",10);CHECK(statement);a[0]=handle(statement);a[1]=integer(1);a[2]=bytes(NULL,0);a[3]=integer(0);
    CHECK(number(context,"statement_bind_blob",a,4)==1);a[1]=integer(2);a[2]=text("");CHECK(number(context,"statement_bind_text",a,3)==1);
    CHECK(one(context,"statement_step",statement)==1);CHECK(column(context,"statement_column_type",statement,0)==SQLITE_BLOB);
    CHECK(column(context,"statement_column_type",statement,1)==SQLITE_TEXT);CHECK(column(context,"statement_column_bytes",statement,0)==0);
    a[1]=integer(0);a[2]=integer(0);a[3]=bytes(NULL,0);a[4]=integer(0);CHECK(number(context,"statement_column_blob_copy",a,5)==0);
    a[1]=integer(1);expect_string(context,"statement_column_text",a,2,"");CHECK(one(context,"statement_close",statement)==1);
    const char *bad_text[]={"SELECT CAST(x'80' AS TEXT)","SELECT char(65,0,66)"};
    for(size_t i=0;i<sizeof(bad_text)/sizeof(bad_text[0]);++i){
        statement=prepare(context,connection,bad_text[i],10);CHECK(statement);CHECK(one(context,"statement_step",statement)==1);
        a[0]=handle(statement);a[1]=integer(0);rejected(context,"statement_column_text",a,2);CHECK(one(context,"statement_close",statement)==1);
    }
}

static void transactions_and_bounds(cm_host_context *context,int64_t connection){
    int64_t statement;cm_host_value a[3];
    CHECK(execute(context,connection,"CREATE TABLE records(id INTEGER PRIMARY KEY,value TEXT UNIQUE)")==1);
    CHECK(one(context,"connection_autocommit",connection)==1);CHECK(execute(context,connection,"BEGIN IMMEDIATE")==1);
    CHECK(one(context,"connection_autocommit",connection)==0);CHECK(execute(context,connection,"INSERT INTO records VALUES(9007199254740993,'wide')")==1);
    CHECK(one(context,"connection_changes",connection)==1);CHECK(one(context,"connection_last_insert_rowid",connection)==INT64_C(9007199254740993));
    CHECK(execute(context,connection,"ROLLBACK")==1);CHECK(scalar(context,connection,"SELECT count(*) FROM records")==0);
    CHECK(execute(context,connection,"BEGIN")==1);CHECK(execute(context,connection,"INSERT INTO records VALUES(7,'one')")==1);CHECK(execute(context,connection,"COMMIT")==1);
    statement=prepare(context,connection,"INSERT INTO records VALUES(?1,?2)",10);CHECK(statement);
    a[0]=handle(statement);a[1]=integer(1);a[2]=integer(8);CHECK(number(context,"statement_bind_int",a,3)==1);
    a[1]=integer(2);a[2]=text("one");CHECK(number(context,"statement_bind_text",a,3)==1);
    CHECK(one(context,"statement_step",statement)==-1);CHECK((one(context,"statement_error_code",statement)&255)==SQLITE_CONSTRAINT);
    a[0]=handle(statement);rejected(context,"statement_step",a,1);
    CHECK(one(context,"statement_reset",statement)==0);a[1]=integer(2);a[2]=text("two");CHECK(number(context,"statement_bind_text",a,3)==1);
    CHECK(one(context,"statement_step",statement)==0);CHECK(one(context,"statement_step",statement)==0);
    CHECK(scalar(context,connection,"SELECT count(*) FROM records")==2);CHECK(one(context,"statement_close",statement)==1);
    CHECK(execute(context,connection,"CREATE TABLE child(parent INTEGER REFERENCES records(id))")==1);
    CHECK(execute(context,connection,"INSERT INTO child VALUES(999)")==0);CHECK((one(context,"connection_error_code",connection)&255)==SQLITE_CONSTRAINT);
    statement=prepare(context,connection,"VALUES(1),(2),(3),(4)",3);CHECK(statement);
    for(int i=1;i<=3;++i){CHECK(one(context,"statement_step",statement)==1);CHECK(column(context,"statement_column_int",statement,0)==i);}
    CHECK(one(context,"statement_step",statement)==-1);CHECK(one(context,"statement_error_code",statement)==SQLITE_TOOBIG);
    a[0]=handle(statement);a[1]=integer(0);rejected(context,"statement_column_int",a,2);
    CHECK(one(context,"statement_reset",statement)==1);CHECK(one(context,"statement_step",statement)==1);CHECK(one(context,"statement_close",statement)==1);
    statement=prepare(context,connection,"WITH RECURSIVE sequence(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM sequence WHERE n<10000000) SELECT sum(n) FROM sequence",10);CHECK(statement);
    CHECK(one(context,"statement_step",statement)==-1);CHECK(one(context,"statement_error_code",statement)==SQLITE_INTERRUPT);
    CHECK(one(context,"statement_reset",statement)==0);CHECK(one(context,"statement_close",statement)==1);
    CHECK(scalar(context,connection,"SELECT 42")==42);
    statement=prepare(context,connection,"SELECT zeroblob(1048577)",10);CHECK(statement);
    CHECK(one(context,"statement_step",statement)==-1);CHECK((one(context,"statement_error_code",statement)&255)==SQLITE_TOOBIG);CHECK(one(context,"statement_close",statement)==1);
}

static void files_and_close_order(cm_host_context *context,const char *path){
    int64_t first,second,readonly,statement;cm_host_value a[3],snapshot;char missing[4096];
    remove(path);first=new_connection(context,path,1);CHECK(execute(context,first,"CREATE TABLE item(value INTEGER)")==1);
    second=new_connection(context,path,1);a[0]=handle(second);a[1]=integer(0);CHECK(number(context,"connection_busy_timeout",a,2)==1);
    CHECK(execute(context,first,"BEGIN IMMEDIATE")==1);CHECK(execute(context,first,"INSERT INTO item VALUES(1)")==1);
    CHECK(execute(context,second,"INSERT INTO item VALUES(2)")==0);CHECK((one(context,"connection_error_code",second)&255)==SQLITE_BUSY);
    CHECK(execute(context,first,"ROLLBACK")==1);CHECK(execute(context,second,"INSERT INTO item VALUES(2)")==1);
    readonly=new_connection(context,path,0);CHECK(scalar(context,readonly,"SELECT sum(value) FROM item")==2);
    CHECK(execute(context,readonly,"INSERT INTO item VALUES(3)")==0);CHECK((one(context,"connection_error_code",readonly)&255)==SQLITE_READONLY);
    CHECK(one(context,"connection_close",readonly)==1);CHECK(one(context,"connection_close",second)==1);
    CHECK(execute(context,first,"BEGIN")==1);CHECK(execute(context,first,"INSERT INTO item VALUES(9)")==1);
    statement=prepare(context,first,"SELECT 'saved snapshot'",10);CHECK(statement);CHECK(one(context,"statement_step",statement)==1);
    a[0]=handle(statement);a[1]=integer(0);snapshot=call(context,"statement_column_text",a,2);
    CHECK(one(context,"connection_close",first)==1);CHECK(one(context,"statement_is_open",statement)==0);
    rejected(context,"statement_step",a,1);CHECK(one(context,"statement_close",statement)==1);rejected(context,"statement_close",a,1);
    CHECK(!strcmp((char *)snapshot.data,"saved snapshot"));cm_host_value_clear(&snapshot);
    readonly=new_connection(context,path,0);CHECK(scalar(context,readonly,"SELECT sum(value) FROM item")==2);CHECK(one(context,"connection_close",readonly)==1);
    snprintf(missing,sizeof(missing),"%s.missing",path);remove(missing);first=number(context,"connection_new",NULL,0);
    a[0]=handle(first);a[1]=text(missing);a[2]=integer(0);CHECK(number(context,"connection_open",a,3)==0);
    CHECK((one(context,"connection_error_code",first)&255)==SQLITE_CANTOPEN);CHECK(one(context,"connection_is_open",first)==0);
    a[1]=text(":memory:");a[2]=integer(1);CHECK(number(context,"connection_open",a,3)==1);CHECK(one(context,"connection_close",first)==1);
    remove(path);
}

static void ownership(cm_host_context *context,int64_t connection){
    cm_host_context *other=cm_host_create(NULL,NULL,NULL);int64_t foreign,statement;cm_host_value a;int64_t *ids;
    CHECK(other);foreign=new_connection(other,":memory:",1);a=handle(foreign);rejected(context,"connection_is_open",&a,1);
    a=handle(connection);rejected(other,"connection_is_open",&a,1);rejected(context,"statement_step",&a,1);
    statement=prepare(context,connection,"SELECT 1",10);CHECK(statement);a=handle(statement);rejected(context,"connection_is_open",&a,1);
    CHECK(one(context,"statement_close",statement)==1);rejected(context,"statement_step",&a,1);
    CHECK(one(other,"connection_close",foreign)==1);cm_host_destroy(other);
    other=cm_host_create(NULL,NULL,NULL);CHECK(other);ids=calloc(CM_HOST_MAX_HANDLES,sizeof(*ids));CHECK(ids);
    for(size_t i=0;i<CM_HOST_MAX_HANDLES;++i){ids[i]=number(other,"connection_new",NULL,0);CHECK(ids[i]>INT32_MAX);}
    rejected(other,"connection_new",NULL,0);
    for(size_t i=0;i<CM_HOST_MAX_HANDLES;++i)CHECK(one(other,"connection_close",ids[i])==1);
    free(ids);cm_host_destroy(other);
    /* Context teardown must tolerate both registry orders: child slots can be
     * recycled below their connection's slot, or appear after it. */
    for(int order=0;order<2;++order){
        other=cm_host_create(NULL,NULL,NULL);CHECK(other);
        int64_t reserved=number(other,"connection_new",NULL,0);
        foreign=new_connection(other,":memory:",1);
        if(order)CHECK(one(other,"connection_close",reserved)==1);
        statement=prepare(other,foreign,"SELECT 1",10);CHECK(statement);CHECK(one(other,"statement_step",statement)==1);
        cm_host_destroy(other);
    }
    for(int i=0;i<4100;++i){
        int64_t id=new_connection(context,":memory:",1);statement=prepare(context,id,"SELECT 1",10);CHECK(statement);
        CHECK(one(context,"connection_close",id)==1);CHECK(one(context,"statement_close",statement)==1);
    }
    a=handle(0);CHECK(number(context,"connection_close",&a,1)==0);CHECK(number(context,"statement_close",&a,1)==0);
}
#endif

int main(int argc,char **argv){
    cm_host_context *context=cm_host_create(NULL,NULL,NULL);cm_host_value a[3],result;CHECK(context);
#if defined(CMOTIVE_HAVE_NETWORK)
    int64_t connection;CHECK(argc==2);CHECK(number(context,"available",NULL,0)==1);
    result=call(context,"version",NULL,0);CHECK(result.data&&!strcmp((char *)result.data,sqlite3_libversion()));cm_host_value_clear(&result);
    CHECK(sqlite3_compileoption_used("OMIT_LOAD_EXTENSION"));CHECK(sqlite3_threadsafe());
    connection=new_connection(context,":memory:",1);
    text_and_sql_policy(context,connection);typed_values(context,connection);transactions_and_bounds(context,connection);
    files_and_close_order(context,argv[1]);ownership(context,connection);
    a[0]=handle(connection);CHECK(number(context,"connection_close",a,1)==1);rejected(context,"connection_close",a,1);
    CHECK(last_error(context)==EINVAL);
#else
    (void)argc;(void)argv;(void)result;
    CHECK(number(context,"available",NULL,0)==0);
    rejected(context,"version",NULL,0);CHECK(last_error(context)==ENOSYS);
    rejected(context,"connection_new",NULL,0);CHECK(last_error(context)==ENOSYS);
    a[0]=handle(0);a[1]=text(":memory:");a[2]=integer(1);rejected(context,"connection_open",a,3);CHECK(last_error(context)==ENOSYS);
#endif
    cm_host_destroy(context);printf("database: %u checks passed\n",checks);return 0;
}
