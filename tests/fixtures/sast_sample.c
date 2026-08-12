#include <string.h>
#include <stdlib.h>

void copy_name(char *dst, const char *src) {
    strcpy(dst, src);
}

void copy_bytes(char *dst, const char *src, size_t size) {
    memcpy(dst, src, size);
}

int run_command(const char *command) {
    return system(command);
}

int safe_add(int left, int right) {
    return left + right;
}
