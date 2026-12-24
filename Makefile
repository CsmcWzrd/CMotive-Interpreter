CC ?= cc
CFLAGS ?= -O2 -g
CPPFLAGS += -Isrc -DCM_EXZ_LZMA_ABI_SHIM=1
WARN = -Wall -Wextra -Wpedantic
PARROT_SRC ?= vendor/parrot-master
PARROT_LIB ?= lib
CMOTIVE_NETWORK ?= 1
CMOTIVE_NETWORK_PREFIX ?= $(CURDIR)/3rd_party/install
ifneq ($(CMOTIVE_NETWORK),0)
ifneq ($(CMOTIVE_NETWORK),1)
$(error CMOTIVE_NETWORK must be 0 or 1)
endif
endif
PARROT_INCLUDE = $(PARROT_SRC)/include
LZMA_LIB ?= -l:liblzma.so.5
LDFLAGS += -L$(PARROT_LIB) -Wl,-rpath,'$$ORIGIN/../lib'
LDLIBS += -l:libparrot.so.8.2.0 $(LZMA_LIB) -lm -pthread
ifeq ($(CMOTIVE_NETWORK),1)
CPPFLAGS += -DCMOTIVE_HAVE_NETWORK=1 -DCMOTIVE_HAVE_XML=1 -DCMOTIVE_HAVE_REGEX=1 -DCMOTIVE_HAVE_UNICODE=1 -I$(CMOTIVE_NETWORK_PREFIX)/include -I$(CMOTIVE_NETWORK_PREFIX)/include/libxml2
LDFLAGS += -L$(CMOTIVE_NETWORK_PREFIX)/lib -Wl,-rpath,'$$ORIGIN/../3rd_party/install/lib'
LDLIBS += -lcurl -lssh -lnetsnmp -lssl -lcrypto -lz -lsqlite3 -lxml2 -lpcre2-8 -licuuc -licudata
endif
EXTENSIONS = src/host_web.c src/host_transfer.c src/host_ssh.c src/host_snmp.c src/host_tls.c src/host_quic.c src/host_backend.c src/host_database.c src/host_xml.c src/host_regex.c src/host_unicode.c
CMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE ?= 0
ifeq ($(CMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE),1)
CPPFLAGS += -DCMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE=1
endif
COMMON = src/source.c src/preprocess.c src/compiler.c src/exz.c src/parrot_bridge.c src/platform.c src/host_services.c src/host_extended.c src/extended80.c src/extended80_parse.c src/extended80_decimal.c src/extended80_hex.c $(EXTENSIONS) src/host_bridge.c src/tool_services.c src/tool_images.c src/driver.c
HEADERS = $(wildcard src/*.h)
DEFINITIONS = $(wildcard src/*intrinsics.def)
.PHONY: all clean check parrot stdlib test qualify tool-images FORCE
define COMPILE_OPTIONS
CC=$(CC)
CFLAGS=$(CFLAGS)
CPPFLAGS=$(CPPFLAGS)
LDFLAGS=$(LDFLAGS)
LDLIBS=$(LDLIBS)
PARROT_SRC=$(PARROT_SRC)
CMOTIVE_NETWORK=$(CMOTIVE_NETWORK)
endef
all: bin/CMotive bin/CMotiveBCC tool-images
ifeq ($(CMOTIVE_NETWORK),1)
.PHONY: network-sdk-check
network-sdk-check:
	python3 3rd_party/curl_patch.py --verify-sdk "$(CMOTIVE_NETWORK_PREFIX)"
	python3 3rd_party/backend_providers.py --verify-sdk "$(CMOTIVE_NETWORK_PREFIX)"
bin/CMotive bin/CMotiveBCC bin/build-tool-images: | network-sdk-check
endif
bin:
	mkdir -p bin
build:
	mkdir -p build
build/compile-options: FORCE | build
	$(file >build/compile-options.candidate,$(COMPILE_OPTIONS))
	@if ! cmp -s $@ $@.candidate; then mv -f $@.candidate $@; else rm -f $@.candidate; fi
bin/CMotive: $(COMMON) $(HEADERS) $(DEFINITIONS) build/compile-options | bin
	$(CC) -std=c11 $(CFLAGS) $(CPPFLAGS) -I$(PARROT_INCLUDE) $(WARN) $(COMMON) $(LDFLAGS) $(LDLIBS) -o $@.new
	mv -f $@.new $@
bin/CMotiveBCC: $(COMMON) $(HEADERS) $(DEFINITIONS) build/compile-options | bin
	$(CC) -std=c11 -DCMOTIVE_BCC $(CFLAGS) $(CPPFLAGS) -I$(PARROT_INCLUDE) $(WARN) $(COMMON) $(LDFLAGS) $(LDLIBS) -o $@.new
	mv -f $@.new $@
bin/build-tool-images: $(COMMON) $(HEADERS) $(DEFINITIONS) build/compile-options | bin
	$(CC) -std=c11 -DCMOTIVE_IMAGE_BUILDER $(CFLAGS) $(CPPFLAGS) -I$(PARROT_INCLUDE) $(WARN) $(COMMON) $(LDFLAGS) $(LDLIBS) -o $@.new
	mv -f $@.new $@
tool-images: bin/build-tool-images
	mkdir -p libexec
	bin/build-tool-images libexec
parrot:
	sh tools/build_parrot.sh $(PARROT_SRC)
stdlib: all
	bin/CMotiveBCC stdlib/CMotiveAndObjective.CMOT -I stdlib/include --library --module CMotiveAndObjective -o stdlib/CMotiveAndObjective.exz
	bin/CMotiveBCC stdlib/Sys.CMOT -I stdlib/include --library --module Sys -o stdlib/Sys.exz
	bin/CMotiveBCC stdlib/SysSTL.CMOT -I stdlib/include --library --module SysSTL -o stdlib/SysSTL.exz
test check: all
	python3 tests/test_integration.py
qualify: stdlib
	sh tools/build_examples.sh
	python3 tools/qualify_linux.py
clean:
	rm -f bin/CMotive bin/CMotiveBCC bin/build-tool-images libexec/CMotive.exz libexec/CMotiveBCC.exz
