/* Copyright 2026 CMotive contributors. Boost Software License 1.0.
 * Command parsing and control flow run in the .EXZCMOT images. These checked
 * services expose the C compiler, EXZ codec and embedded VM engines to them.
 */
#include "tool_services.h"
#include "driver.h"
#include "parrot_bridge.h"
#include "version.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct Strings { char **values; size_t count; } Strings;
struct CmToolTask {
    int kind;
    char *source, *output, *module, *pir, *path;
    Strings includes, links, arguments;
    int library, check, preprocess, inspect, verify;
};
static void strings_free(Strings *strings)
{
    for (size_t i = 0; i < strings->count; ++i) free(strings->values[i]);
    free(strings->values);
    memset(strings, 0, sizeof(*strings));
}
static int text_field(Parrot_PMC interp, Parrot_PMC object,
                       const char *name, char **value)
{
    Parrot_PMC element;
    *value = NULL;
    if (!cm_pmc_field(interp, object, name, &element)) return 0;
    if (cm_pmc_is_null(interp, element)) return 1;
    return cm_pmc_text(interp, element, 1048576, value);
}
static int boolean_field(Parrot_PMC interp, Parrot_PMC object,
                          const char *name, int *value)
{
    Parrot_PMC element;
    Parrot_Int integer;
    if (!cm_pmc_field(interp, object, name, &element)) return 0;
    if (cm_pmc_is_null(interp, element)) { *value = 0; return 1; }
    if (!Parrot_api_pmc_get_integer(interp, element, &integer) ||
        (integer != 0 && integer != 1)) return 0;
    *value = (int)integer;
    return 1;
}
static int strings_field(Parrot_PMC interp, Parrot_PMC object,
                          const char *name, size_t limit, Strings *strings)
{
    Parrot_PMC array, element;
    Parrot_Int count;
    size_t total = 0;
    if (!cm_pmc_field(interp, object, name, &array) ||
        cm_pmc_is_null(interp, array) ||
        !Parrot_api_pmc_get_integer(interp, array, &count) ||
        count < 0 || (size_t)count > limit) return 0;
    strings->values = calloc((size_t)count + 1, sizeof(char *));
    if (!strings->values) return 0;
    strings->count = (size_t)count;
    for (size_t i = 0; i < strings->count; ++i) {
        if (!Parrot_api_pmc_get_keyed_int(interp, array, (Parrot_Int)i, &element) ||
            !cm_pmc_text(interp, element, 1048576, &strings->values[i])) return 0;
        total += strlen(strings->values[i]);
        if (total > 16u * 1024u * 1024u) return 0;
    }
    return 1;
}
static int compile(CmToolTask *task, Parrot_PMC interp, Parrot_PMC options)
{
    char *source = NULL, *output = NULL, *module = NULL, *pir = NULL;
    Strings includes = {0}, links = {0};
    int library = 0, check = 0, preprocess = 0, ok = 0;
    if (!text_field(interp, options, "source", &source) || !source ||
        !text_field(interp, options, "output", &output) ||
        !text_field(interp, options, "module", &module) ||
        !text_field(interp, options, "emit_pir", &pir) ||
        !boolean_field(interp, options, "library", &library) ||
        !boolean_field(interp, options, "check", &check) ||
        !boolean_field(interp, options, "preprocess", &preprocess) ||
        !strings_field(interp, options, "includes", CM_DRIVER_MAX_OPTIONS, &includes) ||
        !strings_field(interp, options, "links", CM_DRIVER_MAX_OPTIONS, &links)) goto done;
    task->source=source; task->output=output; task->module=module; task->pir=pir;
    task->includes=includes; task->links=links;
    task->library=library; task->check=check; task->preprocess=preprocess;
    task->kind=1;
    source=output=module=pir=NULL;
    memset(&includes,0,sizeof(includes)); memset(&links,0,sizeof(links));
    ok = 1;
done:
    free(source); free(output); free(module); free(pir);
    strings_free(&includes); strings_free(&links);
    return ok;
}
static int run(CmToolTask *task, Parrot_PMC interp, Parrot_PMC options)
{
    char *path = NULL;
    Strings arguments = {0};
    int inspect = 0, verify = 0, ok = 0;
    if (!text_field(interp, options, "path", &path) || !path ||
        !boolean_field(interp, options, "inspect", &inspect) ||
        !boolean_field(interp, options, "verify", &verify) ||
        !strings_field(interp, options, "argv", 65536, &arguments)) goto done;
    task->path=path; task->inspect=inspect; task->verify=verify;
    task->arguments=arguments; task->kind=2;
    path=NULL; memset(&arguments,0,sizeof(arguments));
    ok = 1;
done:
    free(path); strings_free(&arguments);
    return ok;
}

CmToolTask *cm_tool_task_create(void) { return calloc(1,sizeof(CmToolTask)); }
void cm_tool_task_free(CmToolTask *task)
{
    if(!task)return;
    free(task->source); free(task->output); free(task->module); free(task->pir); free(task->path);
    strings_free(&task->includes); strings_free(&task->links); strings_free(&task->arguments);
    free(task);
}
int cm_tool_task_execute(CmToolTask *task)
{
    if(!task||!task->kind)return 0;
    if(task->kind==1){
        CmCompileOptions request={task->source,task->output,task->module,task->pir,
            (const char *const *)task->includes.values,(const char *const *)task->links.values,
            task->includes.count,task->links.count,task->library,task->check,task->preprocess};
        return cm_driver_compile(&request);
    }
    CmRunOptions request={task->path,task->inspect,task->verify,(int)task->arguments.count,
                          (const char *const *)task->arguments.values};
    return cm_driver_run(&request);
}

int cm_tool_dispatch(void *context, Parrot_PMC interp, const char *operation,
    Parrot_PMC request, Parrot_PMC *result, char *error, size_t capacity)
{
    Parrot_PMC options;
    CmToolTask *task=context;
    int ok = 0;
    if (!strcmp(operation, "cmotive_tool_version")) {
        char version[256];
        (void)snprintf(version, sizeof(version), "%s; %s; EXZ format 2; module ABI %d",
            CMOTIVE_VERSION, cm_parrot_version(), CMOTIVE_MODULE_ABI);
        return cm_pmc_box_text(interp, version, result);
    }
    if (!task || task->kind || !cm_pmc_field(interp, request, "options", &options) ||
        cm_pmc_is_null(interp, options)) goto done;
    if (!strcmp(operation, "cmotive_tool_compile")) ok = compile(task, interp, options);
    else if (!strcmp(operation, "cmotive_tool_run")) ok = run(task, interp, options);
    /* A command image makes one terminal engine request. The bootstrap runs
     * it after VM teardown, avoiding reentrant independent Parrot masters. */
    if (ok) ok = Parrot_api_pmc_box_integer(interp, 0, result);
done:
    if (!ok && error && capacity)
        (void)snprintf(error, capacity, "invalid command-image engine request: %.128s", operation);
    return ok;
}
