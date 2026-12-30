// ---------------------------------------------------------------------------
// xart_probe — desktop rehearsal of the exact llama.cpp call sequence used by
// android_overlay/cpp/xart_llama.cpp (load → tokenize → decode → sample loop).
// It measures load time, prefill, generation speed and peak RSS and prints JSON.
// CI builds it against the same llama.cpp revision the APK ships.
// ---------------------------------------------------------------------------
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "llama.h"

static long rss_kb() {
    FILE *f = fopen("/proc/self/statm", "r");
    if (!f) return -1;
    long a = 0, b = 0;
    if (fscanf(f, "%ld %ld", &a, &b) != 2) { fclose(f); return -1; }
    fclose(f);
    return b * 4;  // pages * 4 KiB
}

static std::string read_file(const char *p) {
    FILE *f = fopen(p, "rb");
    if (!f) return "";
    std::string s;
    char buf[4096];
    size_t n;
    while ((n = fread(buf, 1, sizeof(buf), f)) > 0) s.append(buf, n);
    fclose(f);
    return s;
}

static std::string esc(const std::string &s) {
    std::string o;
    for (char c : s) {
        if (c == '"' || c == '\\') { o += '\\'; o += c; }
        else if (c == '\n') o += "\\n";
        else if (c == '\r') o += "\\r";
        else if ((unsigned char) c >= 0x20) o += c;
    }
    return o;
}

int main(int argc, char **argv) {
    if (argc < 4) {
        fprintf(stderr, "usage: xart_probe <model.gguf> <prompt-file> <max_tokens> [threads] [ctx]\n");
        return 2;
    }
    const char *model_path = argv[1];
    const std::string prompt = read_file(argv[2]);
    const int max_new = atoi(argv[3]);
    const int n_threads = argc > 4 ? atoi(argv[4]) : 4;
    const int n_ctx = argc > 5 ? atoi(argv[5]) : 2048;
    if (prompt.empty()) { fprintf(stderr, "empty prompt\n"); return 2; }

    llama_backend_init();
    llama_model_params mp = llama_model_default_params();
    mp.n_gpu_layers = 0;

    const auto t0 = std::chrono::steady_clock::now();
    llama_model *model = llama_model_load_from_file(model_path, mp);
    const auto t1 = std::chrono::steady_clock::now();
    if (!model) { fprintf(stderr, "model load failed\n"); return 3; }

    llama_context_params cp = llama_context_default_params();
    cp.n_ctx = n_ctx;
    cp.n_batch = 256;
    cp.n_ubatch = 256;
    cp.n_threads = n_threads;
    cp.n_threads_batch = n_threads;
    llama_context *ctx = llama_init_from_model(model, cp);
    if (!ctx) { fprintf(stderr, "context create failed\n"); return 4; }

    const llama_vocab *vocab = llama_model_get_vocab(model);
    int n_prompt = -llama_tokenize(vocab, prompt.c_str(), (int32_t) prompt.size(), nullptr, 0, true, true);
    std::vector<llama_token> tokens(n_prompt);
    llama_tokenize(vocab, prompt.c_str(), (int32_t) prompt.size(), tokens.data(), n_prompt, true, true);

    llama_sampler_chain_params sp = llama_sampler_chain_default_params();
    llama_sampler *smpl = llama_sampler_chain_init(sp);
    llama_sampler_chain_add(smpl, llama_sampler_init_penalties(
        llama_vocab_n_tokens(vocab), 64, 1.15f, 0.0f, 0.0f));
    llama_sampler_chain_add(smpl, llama_sampler_init_top_k(40));
    llama_sampler_chain_add(smpl, llama_sampler_init_top_p(0.9f, 1));
    llama_sampler_chain_add(smpl, llama_sampler_init_temp(0.2f));
    llama_sampler_chain_add(smpl, llama_sampler_init_dist(LLAMA_DEFAULT_SEED));

    const auto t2 = std::chrono::steady_clock::now();
    llama_batch batch = llama_batch_get_one(tokens.data(), (int32_t) tokens.size());
    if (llama_decode(ctx, batch) != 0) { fprintf(stderr, "decode failed\n"); return 5; }
    const auto t3 = std::chrono::steady_clock::now();

    std::string out;
    int generated = 0;
    char piece[256];
    for (int i = 0; i < max_new; ++i) {
        llama_token id = llama_sampler_sample(smpl, ctx, -1);
        if (llama_vocab_is_eog(vocab, id)) break;
        int n = llama_token_to_piece(vocab, id, piece, sizeof(piece), 0, false);
        if (n > 0) { out.append(piece, n); generated++; }
        llama_batch b = llama_batch_get_one(&id, 1);
        if (llama_decode(ctx, b) != 0) break;
    }
    const auto t4 = std::chrono::steady_clock::now();

    const double load_ms = std::chrono::duration<double, std::milli>(t1 - t0).count();
    const double ctx_ms = std::chrono::duration<double, std::milli>(t2 - t1).count();
    const double prefill_ms = std::chrono::duration<double, std::milli>(t3 - t2).count();
    const double gen_ms = std::chrono::duration<double, std::milli>(t4 - t3).count();
    const double tok_s = gen_ms > 0 ? generated * 1000.0 / gen_ms : 0.0;

    printf("{\"ok\":true,\"model\":\"%s\",\"n_ctx\":%d,\"threads\":%d,"
           "\"load_ms\":%.1f,\"ctx_ms\":%.1f,\"tokens_prompt\":%d,"
           "\"prefill_ms\":%.1f,\"tokens_out\":%d,\"gen_ms\":%.1f,"
           "\"tok_per_s\":%.2f,\"rss_kb\":%ld,\"text\":\"%s\"}\n",
           model_path, (int) llama_n_ctx(ctx), n_threads, load_ms, ctx_ms,
           (int) tokens.size(), prefill_ms, generated, gen_ms, tok_s, rss_kb(), esc(out).c_str());

    llama_sampler_free(smpl);
    llama_free(ctx);
    llama_model_free(model);
    llama_backend_free();
    return 0;
}
