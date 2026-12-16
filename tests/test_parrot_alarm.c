/* Alarm counter synchronization and complete VM start/stop lifecycle. BSL-1.0.
 * No interpreter is entered from a foreign native thread. The library's own
 * alarm worker produces events while this owning thread checks them. */
#include "parrot/parrot.h"
#include "parrot/api.h"
#include "parrot/alarm.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef PARROT_HAS_THREADS
static unsigned checks;

static void require(int condition, const char *message)
{
    ++checks;
    if (!condition) {
        fprintf(stderr, "FAIL: %s\n", message);
        exit(1);
    }
}

static void observe_alarm(UINTVAL *serial)
{
    UINTVAL previous = *serial;
    FLOATVAL deadline = Parrot_floatval_time() + 2.0;
    Parrot_alarm_set(Parrot_floatval_time() + 0.001);
    while (!Parrot_alarm_check(serial)) {
        require(Parrot_floatval_time() < deadline, "alarm did not fire before the bounded deadline");
        Parrot_usleep(50);
    }
    require(*serial != previous, "new alarm advances the observed serial");
    require(!Parrot_alarm_check(serial), "one serial is acknowledged only once");
}
#endif

int main(void)
{
#ifdef PARROT_HAS_THREADS
    UINTVAL serial = 0;
    unsigned round;
    for (round = 0; round < 36; ++round) {
        Parrot_Init_Args init;
        Parrot_PMC interpreter = NULL, exception = NULL;
        Parrot_Int is_error = 0, code = 0;
        Parrot_String message = NULL;
        memset(&init, 0, sizeof(init));
        init.stacktop = &init;
        require(Parrot_api_make_interpreter(NULL, 512, &init, &interpreter),
                "public API creates a complete interpreter and alarm worker");
        (void)Parrot_alarm_check(&serial);
        require(!Parrot_alarm_check(&serial), "fresh observer has no duplicate notification");
        observe_alarm(&serial);
        observe_alarm(&serial);
        require(Parrot_api_get_result(interpreter, &is_error, &exception, &code, &message) && !is_error,
                "drain successful API result before interpreter destruction");
        require(Parrot_api_destroy_interpreter(interpreter), "destroy interpreter and join its alarm worker");
        require(!Parrot_alarm_check(&serial), "joined alarm worker produces no further notification");
    }
    puts("ALARM: 36 complete interpreter lifetimes and 72 observed alarms");
    printf("PASS: %u alarm checks\n", checks);
    return 0;
#else
    fputs("SKIP: the alarm synchronization fixture requires a threaded Parrot SDK\n", stderr);
    return 77;
#endif
}
