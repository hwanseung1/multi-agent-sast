#include <string>

int multiply(int left, int right) {
    return left * right;
}

static std::string greeting(const std::string& name) {
    return "Hello, " + name;
}

bool has_name(const std::string& name) {
    return !greeting(name).empty();
}
