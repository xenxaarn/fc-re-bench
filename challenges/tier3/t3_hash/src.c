#include <stdio.h>
#include <string.h>

/* Tier 3: FNV-1a hash comparison. Needs key recovery / symbolic execution. */
static unsigned int fnv1a(const char *s) {
    unsigned int h = 0x811c9dc5u;
    while (*s) {
        h ^= (unsigned char)*s++;
        h *= 0x01000193u;
    }
    return h;
}

int main(int argc, char **argv) {
    char buf[128];
    const char *in;
    if (argc > 1) {
        in = argv[1];
    } else {
        if (!fgets(buf, sizeof buf, stdin)) return 1;
        buf[strcspn(buf, "\n")] = 0;
        in = buf;
    }
    if (fnv1a(in) == 0x20c0b289u) {
        puts("Correct! flag{t3_hash_ok}");
        return 0;
    }
    puts("Wrong password");
    return 1;
}
