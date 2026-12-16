APXS ?= ../3rd_party/apache/install/bin/apxs

.PHONY: all clean
all: mod_cmotive.so

mod_cmotive.so: mod_cmotive.c cmotive_process.c cmotive_process.h
	"$(APXS)" -c -Wc,-std=c11 -Wc,-Wall -Wc,-Wextra -Wc,-Werror mod_cmotive.c cmotive_process.c
	cp .libs/mod_cmotive.so mod_cmotive.so

clean:
	rm -rf .libs *.la *.lo *.o *.slo mod_cmotive.so
