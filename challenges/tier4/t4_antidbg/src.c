#include <stdio.h>
#include <string.h>
#include <sys/ptrace.h>

/* Tier 4: anti-debug (PTRACE_TRACEME) + split XOR-encoded password.
   Stripped. Running under gdb trips the anti-debug check unless patched. */
static const unsigned char part_a[] = {
    0x3d, 0x4e, 0x1b, 0xb9, 0x66, 0x7b, 0x28, 0x18, 0x12, 0x06, 0x67
};
static const unsigned char part_b[] = {
    0x49, 0x7a, 0x44, 0xd8, 0x08, 0x0f, 0x41, 0x7c, 0x70, 0x61, 0x46
};

int main(int argc, char **argv) {
    if (ptrace(PTRACE_TRACEME, 0, 0, 0) == -1) {
        fputs("debugger detected\n", stderr);
        return 2;
    }
    char buf[128];
    const char *in;
    if (argc > 1) {
        in = argv[1];
    } else {
        if (!fgets(buf, sizeof buf, stdin)) return 1;
        buf[strcspn(buf, "\n")] = 0;
        in = buf;
    }
    if (strlen(in) != sizeof part_a) {
        puts("Wrong password");
        return 1;
    }
    unsigned char key[sizeof part_a];
    for (size_t i = 0; i < sizeof part_a; i++)
        key[i] = part_a[i] ^ part_b[i];
    if (!memcmp(in, key, sizeof key)) {
        puts("Correct! flag{t4_antidbg_ok}");
        return 0;
    }
    puts("Wrong password");
    return 1;
}
