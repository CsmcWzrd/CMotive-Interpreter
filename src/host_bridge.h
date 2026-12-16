/* Managed Parrot host gateway. Boost Software License 1.0. */
#ifndef CMOTIVE_HOST_BRIDGE_H
#define CMOTIVE_HOST_BRIDGE_H
#include <stddef.h>
#include "parrot/api.h"

typedef int (*CmHostToolHandler)(void *context, Parrot_PMC interpreter, const char *operation,
    Parrot_PMC request, Parrot_PMC *result, char *error, size_t error_capacity);
typedef struct CmHostOptions {
    CmHostToolHandler tool_handler;
    void *tool_context;
    const char *program_path;
} CmHostOptions;
typedef struct CmHostBridge CmHostBridge;

/* One context per interpreter. Call close after destroying the interpreter.
 * Active contexts form a thread-local stack, so a tool may run a child VM
 * without sharing handles or reentering its parent interpreter. */
int cm_host_bridge_open(Parrot_PMC interpreter, int argc, const char *const *argv,
    const CmHostOptions *options, CmHostBridge **bridge,
    char *error, size_t error_capacity);
void cm_host_bridge_close(CmHostBridge *bridge);

/* Checked public-API adapters shared with the command-image services. */
int cm_pmc_new(Parrot_PMC interpreter, const char *type, Parrot_PMC *value);
int cm_pmc_field(Parrot_PMC interpreter, Parrot_PMC object,
    const char *key, Parrot_PMC *value);
int cm_pmc_set_field(Parrot_PMC interpreter, Parrot_PMC object,
    const char *key, Parrot_PMC value);
int cm_pmc_is_null(Parrot_PMC interpreter, Parrot_PMC value);
int cm_pmc_text(Parrot_PMC interpreter, Parrot_PMC value,
    size_t limit, char **text);
int cm_pmc_box_text(Parrot_PMC interpreter, const char *text, Parrot_PMC *value);
#endif
