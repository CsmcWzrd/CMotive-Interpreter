/* Engine services for the interpreted command frontends. BSL-1.0. */
#ifndef CMOTIVE_TOOL_SERVICES_H
#define CMOTIVE_TOOL_SERVICES_H
#include "host_bridge.h"
typedef struct CmToolTask CmToolTask;
CmToolTask *cm_tool_task_create(void);
void cm_tool_task_free(CmToolTask *task);
/* Execute only after the command-image interpreter has been destroyed. */
int cm_tool_task_execute(CmToolTask *task);
int cm_tool_dispatch(void *context, Parrot_PMC interpreter, const char *operation,
    Parrot_PMC request, Parrot_PMC *result, char *error, size_t error_capacity);
#endif
