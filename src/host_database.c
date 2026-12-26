/* Bounded SQLite host adapter. Boost Software License 1.0.
 * Native pointers never cross the managed resource/typed buffer gateway. */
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

static int db_integer(cm_host_value *result,int64_t value) {
    result->kind=CM_HOST_INTEGER;result->integer=value;return 1;
}
static int db_invalid(cm_host_context *context,char *error,size_t capacity,int code,const char *message) {
    /* Report the error, then return failure explicitly to every caller. */
    cm_host_set_error(context,code);cm_host_fail(error,capacity,"%s",message);return 0;
}

#if defined(CMOTIVE_HAVE_NETWORK)
static int db_handle(cm_host_value *result,int64_t value) {
    result->kind=CM_HOST_HANDLE;result->integer=value;return 1;
}
#define DB_SQL_LIMIT 65536u
#define DB_PATH_LIMIT 4095u
#define DB_ROW_LIMIT 100000u
#define DB_PROGRESS_CALLS 10000u
static const char connection_tag[]="cmotive.database.connection.v1";
static const char statement_tag[]="cmotive.database.statement.v1";
static const unsigned char empty_blob=0;
typedef struct db_connection db_connection;
typedef struct db_statement db_statement;
struct db_connection {
    sqlite3 *native;
    db_statement *children;
    unsigned progress_left;
    int code;
    char message[192];
};
struct db_statement {
    sqlite3_stmt *native;
    db_connection *owner;
    db_statement *previous,*next;
    size_t rows,row_limit;
    int state; /* 0 ready, 1 current row, 2 done, 3 failed, 4 closed owner */
    int types[128]; /* Original types, before any explicit numeric conversion. */
    int code;
    char message[192];
};

static int utf8_valid(const unsigned char *p,size_t n) {
    size_t i=0;while(i<n) {
        unsigned c=p[i++],need,min;uint32_t value;
        if(c<0x80) {if(!c)return 0;continue;}
        if(c>=0xc2&&c<=0xdf){need=1;min=0x80;value=c&31;}
        else if(c>=0xe0&&c<=0xef){need=2;min=0x800;value=c&15;}
        else if(c>=0xf0&&c<=0xf4){need=3;min=0x10000;value=c&7;}
        else return 0;
        if(n-i<need)return 0;
        while(need--){c=p[i++];if((c&0xc0)!=0x80)return 0;value=(value<<6)|(c&63);}
        if(value<min||value>0x10ffff||(value>=0xd800&&value<=0xdfff))return 0;
    }return 1;
}
static int db_text(cm_host_context *context,const cm_host_value *value,size_t maximum,
                   const char **text,size_t *length,char *error,size_t capacity) {
    if(!value||value->kind!=CM_HOST_STRING||!value->data||value->size>maximum||
       value->capacity<=value->size||value->data[value->size]||!utf8_valid(value->data,value->size))
        return db_invalid(context,error,capacity,EINVAL,"database text must be bounded, non-Null UTF-8 without embedded NUL");
    *text=(const char *)value->data;*length=value->size;return 1;
}
static int db_bytes(cm_host_context *context,const cm_host_value *value,int64_t count,
                    const unsigned char **data,size_t *length,char *error,size_t capacity) {
    if(!value||value->kind!=CM_HOST_BYTES||value->capacity>CM_HOST_MAX_BUFFER||value->size>value->capacity||
       (!value->data&&value->capacity)||count<0||(uint64_t)count>value->capacity)
        return db_invalid(context,error,capacity,EINVAL,"database byte count is outside a bounded managed buffer");
    *data=count?value->data:&empty_blob;*length=(size_t)count;return 1;
}
static int db_snapshot(cm_host_context *context,cm_host_value *result,const char *text,size_t length,
                       char *error,size_t capacity) {
    int ok=cm_host_return_string(result,text,length,error,capacity);
    if(!ok)cm_host_set_error(context,ENOMEM);
    return ok;
}
static void db_status(cm_host_context *context,db_connection *connection,db_statement *statement,
                       int code,const char *message) {
    const char *description=message?message:(code==SQLITE_OK?"":sqlite3_errstr(code));
    if(connection){connection->code=code;snprintf(connection->message,sizeof(connection->message),"%s",description);}
    if(statement){statement->code=code;snprintf(statement->message,sizeof(statement->message),"%s",description);}
    cm_host_set_error(context,code);
}
static int db_progress(void *object) {
    db_connection *connection=(db_connection *)object;
    if(!connection->progress_left)return 1;
    --connection->progress_left;return 0;
}
static int equal_ascii(const char *a,const char *b) {
    unsigned x,y;if(!a||!b)return 0;
    do{x=(unsigned char)*a++;y=(unsigned char)*b++;if(x>='A'&&x<='Z')x+='a'-'A';if(y>='A'&&y<='Z')y+='a'-'A';if(x!=y)return 0;}while(x);
    return 1;
}
static int db_authorize(void *unused,int action,const char *a,const char *b,const char *database,const char *trigger) {
    static const char *const metadata[]={"table_info","table_xinfo","index_list","index_info","index_xinfo",
        "foreign_key_list","foreign_key_check","integrity_check","quick_check","database_list","compile_options",
        "collation_list","function_list","module_list",NULL};
    static const char *const values[]={"user_version","application_id","journal_mode","synchronous","foreign_keys",
        "encoding","query_only","data_version","schema_version","freelist_count","page_count","page_size",NULL};
    size_t i;
    (void)unused;(void)database;(void)trigger;
    if(action==SQLITE_ATTACH||action==SQLITE_DETACH)return SQLITE_DENY;
    if(action==SQLITE_FUNCTION&&equal_ascii(b,"load_extension"))return SQLITE_DENY;
    if(action==SQLITE_PRAGMA){
        for(i=0;metadata[i];++i)if(equal_ascii(a,metadata[i]))return SQLITE_OK;
        if(!b)for(i=0;values[i];++i)if(equal_ascii(a,values[i]))return SQLITE_OK;
        return SQLITE_DENY;
    }
    return SQLITE_OK;
}
static void statement_destroy(void *object) {
    db_statement *statement=(db_statement *)object;
    if(statement->native)sqlite3_finalize(statement->native);
    if(statement->owner){
        if(statement->previous)statement->previous->next=statement->next;
        else statement->owner->children=statement->next;
        if(statement->next)statement->next->previous=statement->previous;
    }
    free(statement);
}
static void connection_destroy(void *object) {
    db_connection *connection=(db_connection *)object;db_statement *statement=connection->children;
    while(statement){
        db_statement *next=statement->next;
        if(statement->native)sqlite3_finalize(statement->native);
        statement->native=NULL;statement->owner=NULL;statement->previous=statement->next=NULL;statement->state=4;
        statement->code=SQLITE_MISUSE;snprintf(statement->message,sizeof(statement->message),"database connection is closed");
        statement=next;
    }
    if(connection->native)sqlite3_close_v2(connection->native);
    free(connection);
}
static db_connection *get_connection(cm_host_context *context,int64_t handle,int require_open,char *error,size_t capacity) {
    db_connection *connection=(db_connection *)cm_host_resource_get(context,handle,connection_tag,error,capacity);
    if(!connection){cm_host_set_error(context,EINVAL);return NULL;}
    if(require_open&&!connection->native){db_invalid(context,error,capacity,EINVAL,"database connection is not open");return NULL;}
    return connection;
}
static db_statement *get_statement(cm_host_context *context,int64_t handle,int require_open,char *error,size_t capacity) {
    db_statement *statement=(db_statement *)cm_host_resource_get(context,handle,statement_tag,error,capacity);
    if(!statement){cm_host_set_error(context,EINVAL);return NULL;}
    if(require_open&&(!statement->native||!statement->owner||!statement->owner->native)){
        db_invalid(context,error,capacity,EINVAL,"database statement connection is closed");return NULL;
    }return statement;
}
static int configure_connection(db_connection *connection) {
    sqlite3 *native=connection->native;int rc;
    /* The private source build omits the loading machinery entirely. Refuse a
     * substituted provider which does not satisfy that build contract. */
    if(!sqlite3_compileoption_used("OMIT_LOAD_EXTENSION")||!sqlite3_threadsafe())return SQLITE_MISUSE;
    if((rc=sqlite3_extended_result_codes(native,1))!=SQLITE_OK)return rc;
    if((rc=sqlite3_db_config(native,SQLITE_DBCONFIG_DEFENSIVE,1,NULL))!=SQLITE_OK)return rc;
    if((rc=sqlite3_db_config(native,SQLITE_DBCONFIG_TRUSTED_SCHEMA,0,NULL))!=SQLITE_OK)return rc;
    if((rc=sqlite3_db_config(native,SQLITE_DBCONFIG_ENABLE_FKEY,1,NULL))!=SQLITE_OK)return rc;
    if((rc=sqlite3_db_config(native,SQLITE_DBCONFIG_DQS_DDL,0,NULL))!=SQLITE_OK)return rc;
    if((rc=sqlite3_db_config(native,SQLITE_DBCONFIG_DQS_DML,0,NULL))!=SQLITE_OK)return rc;
    sqlite3_limit(native,SQLITE_LIMIT_LENGTH,(int)CM_HOST_MAX_BUFFER);
    sqlite3_limit(native,SQLITE_LIMIT_SQL_LENGTH,(int)DB_SQL_LIMIT);
    sqlite3_limit(native,SQLITE_LIMIT_COLUMN,128);
    sqlite3_limit(native,SQLITE_LIMIT_EXPR_DEPTH,64);
    sqlite3_limit(native,SQLITE_LIMIT_COMPOUND_SELECT,32);
    sqlite3_limit(native,SQLITE_LIMIT_VARIABLE_NUMBER,128);
    sqlite3_limit(native,SQLITE_LIMIT_ATTACHED,0);
    sqlite3_limit(native,SQLITE_LIMIT_LIKE_PATTERN_LENGTH,4096);
    sqlite3_limit(native,SQLITE_LIMIT_TRIGGER_DEPTH,16);
    if((rc=sqlite3_set_authorizer(native,db_authorize,NULL))!=SQLITE_OK)return rc;
    sqlite3_progress_handler(native,1000,db_progress,connection);
    return sqlite3_busy_timeout(native,1000);
}
static int open_connection(cm_host_context *context,db_connection *connection,cm_host_value *arguments,
                           cm_host_value *result,char *error,size_t capacity) {
    const char *path;size_t length;int rc,mode=(int)arguments[2].integer,flags;
    if(connection->native)return db_invalid(context,error,capacity,EINVAL,"database connection is already open; Close before reopening");
    if(arguments[2].integer!=0&&arguments[2].integer!=1)return db_invalid(context,error,capacity,EINVAL,"database open mode must be 0 (read-only) or 1 (read/write-create)");
    if(!db_text(context,arguments+1,DB_PATH_LIMIT,&path,&length,error,capacity))return 0;
    if(!length||!strncmp(path,"file:",5)||(mode==0&&!strcmp(path,":memory:")))
        return db_invalid(context,error,capacity,EINVAL,"database path must be explicit; URI, empty and read-only :memory: paths are unsupported");
    flags=(mode?SQLITE_OPEN_READWRITE|SQLITE_OPEN_CREATE:SQLITE_OPEN_READONLY)|SQLITE_OPEN_FULLMUTEX|SQLITE_OPEN_PRIVATECACHE|SQLITE_OPEN_EXRESCODE;
    rc=sqlite3_open_v2(path,&connection->native,flags,NULL);
    if(rc==SQLITE_OK&&mode&&sqlite3_db_readonly(connection->native,"main")!=0)rc=SQLITE_READONLY;
    if(rc==SQLITE_OK)rc=configure_connection(connection);
    if(rc!=SQLITE_OK){
        db_status(context,connection,NULL,rc,NULL);
        if(connection->native)sqlite3_close_v2(connection->native);
        connection->native=NULL;return db_integer(result,0);
    }
    db_status(context,connection,NULL,SQLITE_OK,NULL);return db_integer(result,1);
}
/* SQLite identifies the end of the first complete SQL statement, including
 * quoted semicolons and trigger bodies. The remaining input may contain only
 * trivia. Never prepare rejected tail SQL: some PRAGMAs act during prepare. */
static int empty_tail(const char *tail,const char *end) {
    while(tail<end){
        unsigned c=(unsigned char)*tail;
        if(c==' '||c=='\t'||c=='\r'||c=='\n'||c=='\f'||c==';'){++tail;continue;}
        if(end-tail>=2&&tail[0]=='-'&&tail[1]=='-'){
            tail+=2;while(tail<end&&*tail!='\n')++tail;continue;
        }
        if(end-tail>=2&&tail[0]=='/'&&tail[1]=='*'){
            tail+=2;while(end-tail>=2&&(tail[0]!='*'||tail[1]!='/'))++tail;
            if(end-tail<2)return 0;
            tail+=2;continue;
        }
        return 0;
    }return 1;
}
static int prepare_one(cm_host_context *context,db_connection *connection,const cm_host_value *value,
                        sqlite3_stmt **output,char *error,size_t capacity) {
    const char *sql,*tail;size_t length;sqlite3_stmt *statement=NULL;int rc;
    *output=NULL;
    if(!db_text(context,value,DB_SQL_LIMIT,&sql,&length,error,capacity))return -1;
    connection->progress_left=DB_PROGRESS_CALLS;
    rc=sqlite3_prepare_v3(connection->native,sql,(int)length+1,SQLITE_PREPARE_PERSISTENT,&statement,&tail);
    if(rc!=SQLITE_OK){db_status(context,connection,NULL,rc,NULL);return 0;}
    if(!statement){db_status(context,connection,NULL,SQLITE_ERROR,"database SQL must contain exactly one statement");return 0;}
    if(!empty_tail(tail,sql+length)){
        sqlite3_finalize(statement);
        db_status(context,connection,NULL,SQLITE_MISUSE,"database SQL must contain one statement with only an empty/comment tail");return 0;
    }
    *output=statement;db_status(context,connection,NULL,SQLITE_OK,NULL);return 1;
}
static int connection_exec(cm_host_context *context,db_connection *connection,cm_host_value *arguments,
                            cm_host_value *result,char *error,size_t capacity) {
    sqlite3_stmt *statement=NULL;int rc,prepared=prepare_one(context,connection,arguments+1,&statement,error,capacity);
    if(prepared<0)return 0;
    if(!prepared)return db_integer(result,0);
    if(sqlite3_column_count(statement)!=0){
        sqlite3_finalize(statement);db_status(context,connection,NULL,SQLITE_MISUSE,"database Exec requires a statement without result columns; use Prepare and Step");return db_integer(result,0);
    }
    connection->progress_left=DB_PROGRESS_CALLS;rc=sqlite3_step(statement);
    if(rc==SQLITE_DONE)rc=sqlite3_finalize(statement);else sqlite3_finalize(statement);
    db_status(context,connection,NULL,rc,NULL);return db_integer(result,rc==SQLITE_OK);
}
static int statement_prepare(cm_host_context *context,db_connection *connection,cm_host_value *arguments,
                             cm_host_value *result,char *error,size_t capacity) {
    sqlite3_stmt *native=NULL;db_statement *statement;int prepared;int64_t id;
    if(arguments[2].integer<1||(uint64_t)arguments[2].integer>DB_ROW_LIMIT)
        return db_invalid(context,error,capacity,EINVAL,"database row limit must be 1..100000");
    prepared=prepare_one(context,connection,arguments+1,&native,error,capacity);
    if(prepared<0)return 0;
    if(!prepared)return db_handle(result,0);
    statement=(db_statement *)calloc(1,sizeof(*statement));
    if(!statement){sqlite3_finalize(native);return db_invalid(context,error,capacity,ENOMEM,"out of memory allocating database statement");}
    statement->native=native;statement->owner=connection;statement->row_limit=(size_t)arguments[2].integer;
    statement->next=connection->children;if(statement->next)statement->next->previous=statement;connection->children=statement;
    id=cm_host_resource_add(context,statement_tag,statement,statement_destroy,error,capacity);
    if(!id){statement_destroy(statement);return 0;}return db_handle(result,id);
}
static int bind_statement(cm_host_context *context,db_statement *statement,const char *operation,
                           cm_host_value *arguments,cm_host_value *result,char *error,size_t capacity) {
    int64_t index=arguments[1].integer;int rc;
    if(statement->state!=0)return db_invalid(context,error,capacity,EINVAL,"database bindings require a prepared or reset statement");
    if(index<1||index>sqlite3_bind_parameter_count(statement->native))
        return db_invalid(context,error,capacity,EINVAL,"database parameter index is outside the statement");
    if(!strcmp(operation,"statement_bind_null"))rc=sqlite3_bind_null(statement->native,(int)index);
    else if(!strcmp(operation,"statement_bind_int"))rc=sqlite3_bind_int64(statement->native,(int)index,(sqlite3_int64)arguments[2].integer);
    else if(!strcmp(operation,"statement_bind_double")){
        if(!isfinite(arguments[2].number))return db_invalid(context,error,capacity,EINVAL,"database Double binding must be finite");
        rc=sqlite3_bind_double(statement->native,(int)index,arguments[2].number);
    }else if(!strcmp(operation,"statement_bind_text")){
        const char *text;size_t n;if(!db_text(context,arguments+2,CM_HOST_MAX_BUFFER-1,&text,&n,error,capacity))return 0;
        rc=sqlite3_bind_text(statement->native,(int)index,text,(int)n,SQLITE_TRANSIENT);
    }else{
        const unsigned char *bytes;size_t n;if(!db_bytes(context,arguments+2,arguments[3].integer,&bytes,&n,error,capacity))return 0;
        rc=sqlite3_bind_blob(statement->native,(int)index,bytes,(int)n,SQLITE_TRANSIENT);
    }
    db_status(context,statement->owner,statement,rc,NULL);return db_integer(result,rc==SQLITE_OK);
}
static int statement_step(cm_host_context *context,db_statement *statement,cm_host_value *result,
                           char *error,size_t capacity) {
    int rc;
    if(statement->state==2){db_status(context,statement->owner,statement,SQLITE_OK,NULL);return db_integer(result,0);}
    if(statement->state==3)return db_invalid(context,error,capacity,EINVAL,"database failed statement requires Reset before Step");
    statement->owner->progress_left=DB_PROGRESS_CALLS;rc=sqlite3_step(statement->native);
    if(rc==SQLITE_ROW){
        int column,count;
        if(statement->rows>=statement->row_limit){
            sqlite3_reset(statement->native);statement->state=3;
            db_status(context,statement->owner,statement,SQLITE_TOOBIG,"database statement row limit exceeded");return db_integer(result,-1);
        }
        count=sqlite3_column_count(statement->native);
        if(count>128)return db_invalid(context,error,capacity,EINVAL,"database provider exceeded the column limit");
        for(column=0;column<count;++column)statement->types[column]=sqlite3_column_type(statement->native,column);
        ++statement->rows;statement->state=1;db_status(context,statement->owner,statement,SQLITE_OK,NULL);return db_integer(result,1);
    }
    if(rc==SQLITE_DONE){statement->state=2;db_status(context,statement->owner,statement,SQLITE_OK,NULL);return db_integer(result,0);}
    statement->state=3;db_status(context,statement->owner,statement,rc,NULL);return db_integer(result,-1);
}
static int column_index(cm_host_context *context,db_statement *statement,int64_t index,int require_row,
                         char *error,size_t capacity) {
    if(index<0||index>=sqlite3_column_count(statement->native))
        return db_invalid(context,error,capacity,EINVAL,"database column index is outside the statement");
    if(require_row&&statement->state!=1)
        return db_invalid(context,error,capacity,EINVAL,"database column value requires a current row");
    return 1;
}
static int column_value(cm_host_context *context,db_statement *statement,const char *operation,
                         cm_host_value *arguments,cm_host_value *result,char *error,size_t capacity) {
    int index=(int)arguments[1].integer,type;
    if(!column_index(context,statement,arguments[1].integer,1,error,capacity))return 0;
    type=statement->types[index];
    if(!strcmp(operation,"statement_column_type"))return db_integer(result,type);
    if(!strcmp(operation,"statement_column_int")){
        if(type!=SQLITE_INTEGER)return db_invalid(context,error,capacity,EINVAL,"database column is not INTEGER");
        return db_integer(result,(int64_t)sqlite3_column_int64(statement->native,index));
    }
    if(!strcmp(operation,"statement_column_double")){
        if(type!=SQLITE_FLOAT&&type!=SQLITE_INTEGER)return db_invalid(context,error,capacity,EINVAL,"database column is not numeric");
        result->kind=CM_HOST_NUMBER;result->number=sqlite3_column_double(statement->native,index);return 1;
    }
    if(!strcmp(operation,"statement_column_text")){
        const unsigned char *text;int n;
        if(type==SQLITE_NULL)return db_snapshot(context,result,NULL,0,error,capacity);
        if(type!=SQLITE_TEXT)return db_invalid(context,error,capacity,EINVAL,"database column is not TEXT or NULL");
        text=sqlite3_column_text(statement->native,index);n=sqlite3_column_bytes(statement->native,index);
        if(!text)return db_invalid(context,error,capacity,ENOMEM,"database could not materialize column text");
        if(n<0||(size_t)n>=CM_HOST_MAX_BUFFER||!utf8_valid(text,(size_t)n))
            return db_invalid(context,error,capacity,EINVAL,"database text column is not bounded UTF-8 without embedded NUL");
        return db_snapshot(context,result,(const char *)text,(size_t)n,error,capacity);
    }
    if(!strcmp(operation,"statement_column_bytes")){
        if(type==SQLITE_NULL)return db_integer(result,0);
        if(type!=SQLITE_TEXT&&type!=SQLITE_BLOB)return db_invalid(context,error,capacity,EINVAL,"database byte length requires TEXT, BLOB or NULL");
        if(type==SQLITE_TEXT&&!sqlite3_column_text(statement->native,index))return db_invalid(context,error,capacity,ENOMEM,"database could not materialize column text");
        return db_integer(result,sqlite3_column_bytes(statement->native,index));
    }
    if(!strcmp(operation,"statement_column_blob_copy")){
        const unsigned char *unused,*source;size_t count;int n;int64_t offset=arguments[2].integer;
        if(type!=SQLITE_BLOB)return db_invalid(context,error,capacity,EINVAL,"database column is not BLOB");
        if(!db_bytes(context,arguments+3,arguments[4].integer,&unused,&count,error,capacity))return 0;
        source=(const unsigned char *)sqlite3_column_blob(statement->native,index);n=sqlite3_column_bytes(statement->native,index);
        if(n<0||(uint64_t)n>CM_HOST_MAX_BUFFER||(!source&&n))return db_invalid(context,error,capacity,ENOMEM,"database could not materialize column blob");
        if(offset<0||(uint64_t)offset>(uint64_t)n||count>(size_t)n-(size_t)offset)
            return db_invalid(context,error,capacity,EINVAL,"database blob slice is outside the current value");
        if(count)memcpy(arguments[3].data,source+(size_t)offset,count);
        arguments[3].size=count;return db_integer(result,(int64_t)count);
    }
    return db_invalid(context,error,capacity,EINVAL,"unsupported database column operation");
}
#endif

int cm_database_call(cm_host_context *context,const char *operation,cm_host_value *arguments,
                cm_host_value *result,char *error,size_t capacity) {
    if(!context||!operation||!result)return cm_host_fail(error,capacity,"invalid managed database call");
    cm_host_set_error(context,0);
    if(!strcmp(operation,"available")){
#if defined(CMOTIVE_HAVE_NETWORK)
        return db_integer(result,1);
#else
        return db_integer(result,0);
#endif
    }
#if defined(CMOTIVE_HAVE_NETWORK)
    if(!strcmp(operation,"version"))return db_snapshot(context,result,sqlite3_libversion(),strlen(sqlite3_libversion()),error,capacity);
    if(!strcmp(operation,"connection_new")){
        db_connection *connection=(db_connection *)calloc(1,sizeof(*connection));int64_t id;
        if(!connection)return db_invalid(context,error,capacity,ENOMEM,"out of memory allocating database connection");
        id=cm_host_resource_add(context,connection_tag,connection,connection_destroy,error,capacity);
        if(!id){free(connection);return 0;}return db_handle(result,id);
    }
    if(!strcmp(operation,"connection_close")||!strcmp(operation,"statement_close")){
        const char *tag=!strcmp(operation,"connection_close")?connection_tag:statement_tag;
        if(!cm_host_resource_close(context,arguments[0].integer,tag,error,capacity)){cm_host_set_error(context,EINVAL);return 0;}
        return db_integer(result,arguments[0].integer!=0);
    }
    if(!strncmp(operation,"connection_",11)||!strcmp(operation,"prepare")){
        db_connection *connection=get_connection(context,arguments[0].integer,0,error,capacity);int rc;
        if(!connection)return 0;
        if(!strcmp(operation,"connection_is_open"))return db_integer(result,connection->native!=NULL);
        if(!strcmp(operation,"connection_error_code"))return db_integer(result,connection->code);
        if(!strcmp(operation,"connection_error_message"))return db_snapshot(context,result,connection->message,strlen(connection->message),error,capacity);
        if(!strcmp(operation,"connection_open"))return open_connection(context,connection,arguments,result,error,capacity);
        if(!connection->native)return db_invalid(context,error,capacity,EINVAL,"database connection is not open");
        if(!strcmp(operation,"connection_busy_timeout")){
            if(arguments[1].integer<0||arguments[1].integer>60000)return db_invalid(context,error,capacity,EINVAL,"database busy timeout must be 0..60000 milliseconds");
            rc=sqlite3_busy_timeout(connection->native,(int)arguments[1].integer);db_status(context,connection,NULL,rc,NULL);return db_integer(result,rc==SQLITE_OK);
        }
        if(!strcmp(operation,"connection_exec"))return connection_exec(context,connection,arguments,result,error,capacity);
        if(!strcmp(operation,"connection_changes"))return db_integer(result,(int64_t)sqlite3_changes64(connection->native));
        if(!strcmp(operation,"connection_last_insert_rowid"))return db_integer(result,(int64_t)sqlite3_last_insert_rowid(connection->native));
        if(!strcmp(operation,"connection_autocommit"))return db_integer(result,sqlite3_get_autocommit(connection->native)!=0);
        if(!strcmp(operation,"prepare"))return statement_prepare(context,connection,arguments,result,error,capacity);
    }else if(!strncmp(operation,"statement_",10)){
        db_statement *statement=get_statement(context,arguments[0].integer,0,error,capacity);int rc;
        if(!statement)return 0;
        if(!strcmp(operation,"statement_is_open"))return db_integer(result,statement->native&&statement->owner);
        if(!statement->native||!statement->owner)return db_invalid(context,error,capacity,EINVAL,"database statement connection is closed");
        if(!strcmp(operation,"statement_error_code"))return db_integer(result,statement->code);
        if(!strcmp(operation,"statement_error_message"))return db_snapshot(context,result,statement->message,strlen(statement->message),error,capacity);
        if(!strcmp(operation,"statement_parameter_count"))return db_integer(result,sqlite3_bind_parameter_count(statement->native));
        if(!strcmp(operation,"statement_column_count"))return db_integer(result,sqlite3_column_count(statement->native));
        if(!strcmp(operation,"statement_column_name")){
            const char *name;size_t n;
            if(!column_index(context,statement,arguments[1].integer,0,error,capacity))return 0;
            name=sqlite3_column_name(statement->native,(int)arguments[1].integer);
            if(!name)return db_invalid(context,error,capacity,ENOMEM,"database could not materialize column name");
            n=strlen(name);if(n>=CM_HOST_MAX_BUFFER||!utf8_valid((const unsigned char *)name,n))return db_invalid(context,error,capacity,EINVAL,"database column name is not bounded UTF-8");
            return db_snapshot(context,result,name,n,error,capacity);
        }
        if(!strncmp(operation,"statement_bind_",15))return bind_statement(context,statement,operation,arguments,result,error,capacity);
        if(!strcmp(operation,"statement_step"))return statement_step(context,statement,result,error,capacity);
        if(!strcmp(operation,"statement_reset")){
            rc=sqlite3_reset(statement->native);statement->state=0;statement->rows=0;
            db_status(context,statement->owner,statement,rc,NULL);return db_integer(result,rc==SQLITE_OK);
        }
        if(!strcmp(operation,"statement_clear_bindings")){
            if(statement->state!=0)return db_invalid(context,error,capacity,EINVAL,"database ClearBindings requires a prepared or reset statement");
            rc=sqlite3_clear_bindings(statement->native);db_status(context,statement->owner,statement,rc,NULL);return db_integer(result,rc==SQLITE_OK);
        }
        if(!strncmp(operation,"statement_column_",17))return column_value(context,statement,operation,arguments,result,error,capacity);
    }
    return db_invalid(context,error,capacity,EINVAL,"unsupported managed database operation");
#else
    (void)arguments;
    return db_invalid(context,error,capacity,ENOSYS,"database services require the external dependency profile");
#endif
}
