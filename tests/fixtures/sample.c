#include <stddef.h>

int add_numbers(int left, int right) {
    return left + right;
}

static size_t bounded_length(const char *text, size_t limit) {
    size_t length = 0;
    while (length < limit && text[length] != '\0') {
        ++length;
    }
    return length;
}

int is_empty(const char *text) {
    return bounded_length(text, 1) == 0;
}
