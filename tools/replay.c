/* replay - a fast data-cache simulator for long traces, used by tools/real.py.
 *
 *   replay pack N OUT < champsim_records   keep the data accesses of the first N instructions
 *   replay run FILE WARMUP                 misses of every cache shape, as one line of JSON
 *
 * FILE holds one 64-bit word per data access: address * 2, plus 1 for a store.
 * WARMUP is the fraction of the accesses that fill the caches uncounted.
 *
 * Every decision is the one tools/cachesim.py and the RTL make (write-back,
 * write-allocate, 32-byte lines, an empty way first); tools/tests/test_real.py
 * compares the counts. Added here: Belady's optimal policy and a fully
 * associative LRU cache.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

enum { LRU, FIFO, RANDOM, PLRU, OPT };
enum { LINE_SHIFT = 5, LINES_PER_KIB = 32 };
#define NONE 0xffffffffu

static uint32_t *line_id;    /* per access: the line, numbered in order of first use */
static uint32_t *line_no;    /* per access: the low bits of the line's address, for the set */
static uint32_t *next_use;   /* per access: when the same line is used next */
static size_t accesses, warm;
static uint32_t lines;

static void *get(size_t count, size_t size) {
    void *p = calloc(count ? count : 1, size);
    if (!p) { fprintf(stderr, "replay: out of memory\n"); exit(1); }
    return p;
}

/* Misses of a set-associative cache. */
static uint64_t misses(int policy, uint32_t sets, int ways) {
    uint32_t *tags = get((size_t)sets * ways, sizeof *tags);
    uint32_t *stamps = get((size_t)sets * ways, sizeof *stamps);   /* last use, arrival or next use */
    unsigned char *trees = get((size_t)sets * (ways > 1 ? ways : 2), 1);
    uint32_t lfsr = 0xACE1, clock = 1;
    uint64_t count = 0;
    int levels = 0;
    memset(tags, 0xff, (size_t)sets * ways * sizeof *tags);
    while ((1 << levels) < ways) levels++;

    for (size_t i = 0; i < accesses; i++) {
        size_t base = (size_t)(line_no[i] & (sets - 1)) * ways;
        uint32_t *tag = tags + base, *stamp = stamps + base;
        unsigned char *tree = trees + base;
        int way = -1, k;
        clock++;
        for (k = 0; k < ways; k++)
            if (tag[k] == line_id[i]) { way = k; break; }
        if (way < 0) {
            if (i >= warm) count++;
            for (k = 0; k < ways; k++)
                if (tag[k] == NONE) { way = k; break; }
            if (way < 0 && policy == RANDOM) {
                way = lfsr % ways;
            } else if (way < 0 && policy == PLRU) {
                int node = 1;
                for (k = 0; k < levels; k++) node = 2 * node + tree[node];
                way = node - ways;
            } else if (way < 0) {           /* the oldest stamp, or the furthest next use */
                way = 0;
                for (k = 1; k < ways; k++)
                    if (policy == OPT ? stamp[k] > stamp[way] : stamp[k] < stamp[way]) way = k;
            }
            lfsr = ((lfsr << 1) | (((lfsr >> 15) ^ (lfsr >> 13) ^ (lfsr >> 12) ^ (lfsr >> 10)) & 1))
                   & 0xffff;
            tag[way] = line_id[i];
            if (policy == FIFO) stamp[way] = clock;
        }
        if (policy == LRU) stamp[way] = clock;
        if (policy == OPT) stamp[way] = next_use[i];
        if (policy == PLRU)                 /* point every node on the path away from it */
            for (int node = way + ways; node > 1; node >>= 1) tree[node >> 1] = 1 - (node & 1);
    }
    free(tags); free(stamps); free(trees);
    return count;
}

/* Misses of a fully associative LRU cache: a list of lines, newest first. */
static uint64_t fully_associative(uint32_t capacity) {
    uint32_t *prev = get((size_t)lines + 1, sizeof *prev), *next = get((size_t)lines + 1, sizeof *next);
    char *held = get((size_t)lines + 1, 1);
    uint32_t head = lines, used = 0;
    uint64_t count = 0;
    prev[head] = next[head] = head;
    for (size_t i = 0; i < accesses; i++) {
        uint32_t x = line_id[i];
        if (held[x]) {
            next[prev[x]] = next[x]; prev[next[x]] = prev[x];
        } else {
            if (i >= warm) count++;
            if (used == capacity) {
                uint32_t victim = prev[head];
                next[prev[victim]] = head; prev[head] = prev[victim]; held[victim] = 0;
            } else used++;
            held[x] = 1;
        }
        next[x] = next[head]; prev[x] = head; prev[next[head]] = x; next[head] = x;
    }
    free(prev); free(next); free(held);
    return count;
}

/* A whole file or stream of 64-bit words. */
static uint64_t *read_words(FILE *in, size_t *count) {
    size_t room = 1 << 20, n = 0, got;
    uint64_t *words = malloc(room * sizeof *words);
    while (words && (got = fread(words + n, sizeof *words, room - n, in)) > 0) {
        n += got;
        if (n == room) words = realloc(words, (room *= 2) * sizeof *words);
    }
    if (!words) { fprintf(stderr, "replay: out of memory\n"); exit(1); }
    *count = n;
    return words;
}

/* A ChampSim record is eight words: the pc; flags and registers; two addresses
 * written; four addresses read. An unused address is 0. Reads come first. */
static int pack(uint64_t wanted, const char *path) {
    static const int order[6] = {4, 5, 6, 7, 2, 3};
    uint64_t record[8], done = 0;
    FILE *out = fopen(path, "wb");
    if (!out) { perror(path); return 1; }
#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
#endif
    for (; done < wanted && fread(record, sizeof record, 1, stdin) == 1; done++)
        for (int k = 0; k < 6; k++) {
            uint64_t word = record[order[k]] << 1 | (k >= 4);
            if (record[order[k]]) fwrite(&word, sizeof word, 1, out);
        }
    if (fclose(out)) { perror(path); return 1; }
    printf("%llu\n", (unsigned long long)done);
    return done != wanted;
}

static int run(const char *path, double warmup) {
    static const char *names[] = {"lru", "fifo", "random", "plru", "opt"};
    FILE *in = fopen(path, "rb");
    if (!in) { perror(path); return 1; }
    uint64_t *words = read_words(in, &accesses);
    fclose(in);
    warm = (size_t)(accesses * warmup);

    /* Number the lines with a hash table. */
    size_t room = 1;
    while (room < accesses * 2 + 16) room <<= 1;
    uint64_t *key = get(room, sizeof *key);
    uint32_t *id = get(room, sizeof *id);
    line_id = get(accesses, sizeof *line_id);
    line_no = get(accesses, sizeof *line_no);
    next_use = get(accesses, sizeof *next_use);
    for (size_t i = 0; i < accesses; i++) {
        uint64_t line = (words[i] >> 1) >> LINE_SHIFT;
        size_t h = (line * 0x9E3779B97F4A7C15ull) >> 20 & (room - 1);
        while (key[h] && key[h] != line + 1) h = (h + 1) & (room - 1);
        if (!key[h]) { key[h] = line + 1; id[h] = lines++; }
        line_id[i] = id[h];
        line_no[i] = (uint32_t)line;
    }
    free(key); free(id); free(words);
    uint32_t *later = get(lines, sizeof *later);
    memset(later, 0xff, (size_t)lines * sizeof *later);
    for (size_t i = accesses; i--;) { next_use[i] = later[line_id[i]]; later[line_id[i]] = (uint32_t)i; }
    free(later);

    printf("{\"accesses\":%llu,\"lines\":%u", (unsigned long long)(accesses - warm), lines);
    for (uint32_t kib = 1; kib <= 64; kib *= 2) {
        uint32_t total = kib * LINES_PER_KIB;
        for (int ways = 1; ways <= 16; ways *= 2)
            printf(",\"%u-lru-%d\":%llu", kib, ways, (unsigned long long)misses(LRU, total / ways, ways));
        printf(",\"%u-lru-full\":%llu", kib, (unsigned long long)fully_associative(total));
        for (int ways = 4; ways <= 8; ways *= 2)
            for (int policy = FIFO; policy <= OPT; policy++)
                printf(",\"%u-%s-%d\":%llu", kib, names[policy], ways,
                       (unsigned long long)misses(policy, total / ways, ways));
    }
    puts("}");
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 4 && !strcmp(argv[1], "pack")) return pack(strtoull(argv[2], 0, 10), argv[3]);
    if (argc == 4 && !strcmp(argv[1], "run")) return run(argv[2], atof(argv[3]));
    fprintf(stderr, "usage: replay pack N OUT < records | replay run FILE WARMUP\n");
    return 2;
}
