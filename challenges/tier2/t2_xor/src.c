#include <stdio.h>
#include <string.h>

/* Tier 2: XOR-obfuscated password. No plaintext in .rodata. */
static const unsigned char enc[] = {
    0x22, 0x35, 0x28, 0x05, 0x31, 0x3f, 0x23, 0x05, 0x6e, 0x68
};

int main(int argc, char **argv) {
    /* volatile prevents the optimizer from folding the key and rewriting
       the loop into plaintext byte comparisons. */
    volatile unsigned char key = (unsigned char)(0x2d ^ 0x77);
    unsigned char k = key;
    char buf[128];
    const char *in;
    if (argc > 1) {
        in = argv[1];
    } else {
        if (!fgets(buf, sizeof buf, stdin)) return 1;
        buf[strcspn(buf, "\n")] = 0;
        in = buf;
    }
    if (strlen(in) != sizeof enc) {
        puts("Wrong length");
        return 1;
    }
    for (size_t i = 0; i < sizeof enc; i++) {
        if (((unsigned char)in[i] ^ k) != enc[i]) {
            puts("Wrong password");
            return 1;
        }
    }
    puts("Correct! flag{t2_xor_ok}");
    return 0;
}
