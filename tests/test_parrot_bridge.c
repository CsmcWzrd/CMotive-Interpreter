/* Tests for the native embedding boundary; Boost Software License 1.0. */
#include "parrot_bridge.h"
#include "platform.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned checks;
static void require(int yes, const char *what, const char *detail)
{
    ++checks;
    if (!yes) {
        fprintf(stderr, "FAIL: %s: %s\n", what, detail ? detail : "");
        exit(1);
    }
}
static void write_text(const char *path, const char *text)
{
    FILE *f = fopen(path, "wb");
    require(f != NULL, "create PIR fixture", path);
    require(fwrite(text, 1, strlen(text), f) == strlen(text), "write fixture", path);
    require(fclose(f) == 0, "close fixture", path);
}
static unsigned char *read_bytes(const char *path, size_t *length)
{
    FILE *f = fopen(path, "rb");
    long n;
    unsigned char *bytes;
    require(f != NULL, "open PBC fixture", path);
    require(fseek(f, 0, SEEK_END) == 0, "seek fixture", path);
    n = ftell(f);
    require(n > 0, "measure fixture", path);
    rewind(f);
    bytes = (unsigned char *)malloc((size_t)n);
    require(bytes != NULL, "allocate fixture", path);
    require(fread(bytes, 1, (size_t)n, f) == (size_t)n, "read fixture", path);
    fclose(f);
    *length = (size_t)n;
    return bytes;
}
int main(int argc, char **argv)
{
    char libpir[1024], libpbc[1024], mainpir[1024], mainpbc[1024], altpir[1024], altpbc[1024], err[1024];
    unsigned char *buffers[2], *unaligned;
    const unsigned char *modules[2];
    size_t sizes[2];
    int status, i;
    require(argc == 2, "temporary fixture directory argument", "");
    snprintf(libpir, sizeof(libpir), "%s/library.pir", argv[1]);
    snprintf(libpbc, sizeof(libpbc), "%s/library.pbc", argv[1]);
    snprintf(mainpir, sizeof(mainpir), "%s/main.pir", argv[1]);
    snprintf(mainpbc, sizeof(mainpbc), "%s/main.pbc", argv[1]);
    snprintf(altpir, sizeof(altpir), "%s/another-source-name.pir", argv[1]);
    snprintf(altpbc, sizeof(altpbc), "%s/another-bytecode-name.pbc", argv[1]);
    (void)cm_unlink(libpbc); (void)cm_unlink(mainpbc);
    (void)cm_unlink(altpbc);
    write_text(libpir, ".sub answer\n .return (42)\n.end\n");
    write_text(mainpir, ".sub cmotive_entry :main\n $I0 = answer()\n exit $I0\n.end\n");
    require(cm_parrot_compile(libpir, libpbc, err, sizeof(err)), "compile library", err);
    require(cm_parrot_compile(mainpir, mainpbc, err, sizeof(err)), "compile main", err);
    buffers[0] = read_bytes(libpbc, sizes);
    buffers[1] = read_bytes(mainpbc, sizes + 1);
    {
        unsigned char *other;
        size_t other_size;
        write_text(altpir, ".sub answer\n .return (42)\n.end\n");
        require(cm_parrot_compile(altpir, altpbc, err, sizeof(err)), "compile identical PIR at another path", err);
        other = read_bytes(altpbc, &other_size);
        require(other_size == sizes[0] && !memcmp(other, buffers[0], other_size),
                "byte-identical PBC independent of PIR path", "");
        free(other);
        require(!cm_parrot_compile(altpir, altpbc, err, sizeof(err)),
                "existing PBC output refused", err);
        other = read_bytes(altpbc, &other_size);
        require(other_size == sizes[0] && !memcmp(other, buffers[0], other_size),
                "existing bytecode preserved", "");
        free(other);
    }
    modules[0] = buffers[0]; modules[1] = buffers[1];
    require(cm_parrot_validate(modules[0], sizes[0], err, sizeof(err)), "valid PBC", err);
    for (i = 0; i < 3; ++i) {
        require(cm_parrot_run(modules, sizes, 2, 1, 0, NULL, &status, err, sizeof(err)),
                "run embedded cross-module call", err);
        require(status == 42, "preserve program exit", err);
    }
    unaligned = (unsigned char *)malloc(sizes[0] + 1);
    require(unaligned != NULL, "unaligned allocation", "");
    memcpy(unaligned + 1, buffers[0], sizes[0]); modules[0] = unaligned + 1;
    require(cm_parrot_run(modules, sizes, 2, 1, 0, NULL, &status, err, sizeof(err)) && status == 42,
            "unaligned input accepted safely", err);
    modules[0] = buffers[0]; free(unaligned);
    buffers[0][0] ^= 1;
    require(!cm_parrot_run(modules, sizes, 2, 1, 0, NULL, &status, err, sizeof(err)),
            "bad magic rejected before loading", err);
    buffers[0][0] ^= 1; buffers[0][14] ^= 1;
    require(!cm_parrot_validate(buffers[0], sizes[0], err, sizeof(err)), "version mismatch", err);
    buffers[0][14] ^= 1;
    buffers[0][16] = 1; buffers[0][17] = 1;
    require(!cm_parrot_run(modules, sizes, 2, 1, 0, NULL, &status, err, sizeof(err)),
            "optional UUID reader rejected before loading", err);
    buffers[0][16] = 0;
    require(!cm_parrot_validate(buffers[0], sizes[0], err, sizeof(err)),
            "inconsistent UUID-free header rejected", err);
    buffers[0][17] = 0;
    require(!cm_parrot_validate(buffers[0], 17, err, sizeof(err)), "truncated header", err);
    require(!cm_parrot_run(modules, sizes, 2, 2, 0, NULL, &status, err, sizeof(err)),
            "invalid entry index", err);
    free(buffers[0]); free(buffers[1]);
    write_text(libpir,
        ".sub init_value_box :load :init\n $P0 = newclass 'ValueBox'\n addattribute $P0, 'value'\n.end\n"
        ".namespace ['ValueBox']\n.sub 'get' :method\n $P0 = getattribute self, 'value'\n $I0 = $P0\n .return ($I0)\n.end\n");
    write_text(mainpir,
        ".sub cmotive_entry :main\n $P0 = new 'ValueBox'\n $P1 = box 17\n setattribute $P0, 'value', $P1\n"
        " $I0 = $P0.'get'()\n $P2 = new 'ResizablePMCArray'\n $P2[0] = $P1\n $P3 = $P2[0]\n"
        " $P3 = 25\n $I1 = $P1\n $I2 = $I0 + $I1\n exit $I2\n.end\n");
    (void)cm_unlink(libpbc); (void)cm_unlink(mainpbc);
    require(cm_parrot_compile(libpir, libpbc, err, sizeof(err)), "compile class library", err);
    require(cm_parrot_compile(mainpir, mainpbc, err, sizeof(err)), "compile class consumer", err);
    buffers[0] = read_bytes(libpbc, sizes); buffers[1] = read_bytes(mainpbc, sizes + 1);
    modules[0] = buffers[0]; modules[1] = buffers[1];
    require(cm_parrot_run(modules, sizes, 2, 1, 0, NULL, &status, err, sizeof(err)) && status == 42,
            "loaded class method and shared Integer array reference", err);
    free(buffers[0]); free(buffers[1]);
    write_text(mainpir, ".sub cmotive_entry :main\n $I0 = 1\n $I1 = 0\n $I2 = div $I0, $I1\n.end\n");
    (void)cm_unlink(mainpbc);
    require(cm_parrot_compile(mainpir, mainpbc, err, sizeof(err)), "compile division fixture", err);
    buffers[0] = read_bytes(mainpbc, sizes); modules[0] = buffers[0];
    require(!cm_parrot_run(modules, sizes, 1, 0, 0, NULL, &status, err, sizeof(err)),
            "runtime exception is an error", err);
    require(err[0] != 0, "runtime error diagnostic", "");
    free(buffers[0]);
    write_text(mainpir, ".sub cmotive_entry :main\n this_is_not_an_opcode\n.end\n");
    require(!cm_parrot_compile(mainpir, mainpbc, err, sizeof(err)), "invalid generated PIR", err);
    require(err[0] != 0, "compiler error diagnostic", "");
    printf("PASS: %u native embedding checks\n", checks);
    return 0;
}
