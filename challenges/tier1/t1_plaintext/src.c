#include <stdio.h>
#include <string.h>

/* Tier 1: plaintext password comparison. `strings` is enough.
   `used` keeps the literal in .rodata even at -O2 (otherwise the compiler
   folds strcmp into an immediate and the plaintext disappears). */
static const char pw[] __attribute__((used)) = "s3cret_t1";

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
    if (!strcmp(in, pw)) {
        puts("Correct! flag{t1_plaintext_ok}");
        return 0;
    }
    puts("Wrong password");
    return 1;
}
