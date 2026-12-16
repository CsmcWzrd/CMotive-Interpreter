/* Test fixture: release EXZ encode buffers using the allocating C runtime.
 * This matters on Windows, where Python and a native SDK can use different
 * CRT instances. The production codec API remains unchanged.
 * Boost Software License 1.0.
 */
#include <stdlib.h>
#ifdef _WIN32
# define CM_FIXTURE_EXPORT __declspec(dllexport)
#else
# define CM_FIXTURE_EXPORT
#endif
CM_FIXTURE_EXPORT void cmotive_fixture_free(void *buffer)
{
    free(buffer);
}
