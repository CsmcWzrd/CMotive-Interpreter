/* api.h
 *  Copyright (C) 2001-2011, Parrot Foundation.
 *  Overview:
 *     Parrot embed API's private macros
 */

#ifndef PARROT_EMBED_PRIVATE_H_GUARD
#define PARROT_EMBED_PRIVATE_H_GUARD

#include "pmc/pmc_parrotinterpreter.h"

/* Don't add ';' at the end of these macros.
 * they are expressions, not statements */
#define GET_RAW_INTERP(p) (((Parrot_ParrotInterpreter_attributes*)(p)->data)->interp)
#define GET_INTERPARG(p) (PMCARG_IS_NULL(p) ? NULL : GET_RAW_INTERP(p))
#define GET_INTERP(p) (PMC_IS_NULL(p) ? NULL : GET_RAW_INTERP(p))

/* CMotive 2026-12-08: public APIs may be called from an NCI callback.
 * Preserve the enclosing API jump target and GC stack boundary on every exit. */
#define EMBED_API_CALLIN(p, i) \
    Parrot_jump_buff env; \
    Interp * const __api_interp = GET_INTERP(p); \
    Parrot_jump_buff * const __api_oldjmp = __api_interp->api_jmp_buf; \
    void * const _oldtop = __api_interp->lo_var_ptr; \
    if (setjmp(env)) { \
        __api_interp->api_jmp_buf = __api_oldjmp; \
        __api_interp->lo_var_ptr = _oldtop; \
        return !__api_interp->exit_code; \
    } \
    else { \
        Interp * const (i) = __api_interp; \
        if (_oldtop == NULL) \
            (i)->lo_var_ptr = &_oldtop; \
        (i)->api_jmp_buf = &env; \
        {

#define EMBED_API_CALLIN_NONNULL(p, i) \
    Parrot_jump_buff env; \
    Interp * const __api_interp = GET_INTERPARG(p); \
    Parrot_jump_buff * const __api_oldjmp = __api_interp->api_jmp_buf; \
    void * const _oldtop = __api_interp->lo_var_ptr; \
    if (setjmp(env)) { \
        __api_interp->api_jmp_buf = __api_oldjmp; \
        __api_interp->lo_var_ptr = _oldtop; \
        return !__api_interp->exit_code; \
    } \
    else { \
        Interp * const (i) = __api_interp; \
        if (_oldtop == NULL) \
            (i)->lo_var_ptr = &_oldtop; \
        (i)->api_jmp_buf = &env; \
        {

#define EMBED_API_CALLOUT(p, i) \
        } \
        (i)->api_jmp_buf = __api_oldjmp; \
        (i)->lo_var_ptr = _oldtop; \
        return 1; \
    }

#endif /* PARROT_EMBED_PRIVATE_H_GUARD */

/*
 * Local variables:
 *   c-file-style: "parrot"
 * End:
 * vim: expandtab shiftwidth=4 cinoptions='\:2=2' :
 */
