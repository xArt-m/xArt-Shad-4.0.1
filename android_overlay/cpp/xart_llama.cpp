// ---------------------------------------------------------------------------
// X.Art Shad — llama.cpp JNI bridge (real on-device runtime)
//
// Built by CMake against the llama.cpp sources that CI clones into
// android/app/src/main/cpp/llama.cpp. Nothing here is a stub: every export
// either talks to llama.cpp or returns an explicit error to the caller.
//
// Exposed to Kotlin (com.xart.shad.LlamaBridge) as:
//   nativeLoad(path, nCtx, nThreads, nGpuLayers) -> String (JSON info)
//   nativeGenerate(prompt, maxTokens, temp, topP, stopCsv) -> String (JSON)
//   nativeInfo() -> String (JSON)
//   nativeFree()
// ---------------------------------------------------------------------------
#include <jni.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <mutex>
#include <string>
#include <vector>

#include <unistd.h>

#include "llama.h"

namespace {

std::mutex g_lock;
llama_model *g_model = nullptr;
llama_context *g_ctx = nullptr;
llama_sampler *g_smpl = nullptr;
int g_n_ctx = 0;
int g_n_threads = 0;
std::string g_model_path;

long rss_kb() {
    FILE *f = fopen("/proc/self/statm", "r");
    if (!f) return -1;
    long size = 0, resident = 0;
    if (fscanf(f, "%ld %ld", &size, &resident) != 2) {
        fclose(f);
        return -1;
    }
    fclose(f);
    return resident * (sysconf(_SC_PAGESIZE) / 1024);
}

std::string json_escape(const std::string &s) {
    std::string o;
    o.reserve(s.size() + 16);
    for (char c : s) {
        switch (c) {
            case '"': o += "\\\""; break;
            case '\\': o += "\\\\"; break;
            case '\n': o += "\\n"; break;
            case '\r': o += "\\r"; break;
            case '\t': o += "\\t"; break;
            default:
                if ((unsigned char) c < 0x20) {
                    char b[8];
                    snprintf(b, sizeof(b), "\\u%04x", (unsigned char) c);
                    o += b;
                } else {
                    o += c;
                }
        }
    }
    return o;
}

std::string env_str(JNIEnv *env, jstring js) {
    if (!js) return "";
    const char *c = env->GetStringUTFChars(js, nullptr);
    std::string out = c ? c : "";
    if (c) env->ReleaseStringUTFChars(js, c);
    return out;
}

void release_all() {
    if (g_smpl) { llama_sampler_free(g_smpl); g_smpl = nullptr; }
    if (g_ctx) { llama_free(g_ctx); g_ctx = nullptr; }
    if (g_model) { llama_model_free(g_model); g_model = nullptr; }
    g_n_ctx = 0;
    g_n_threads = 0;
    g_model_path.clear();
}

std::string info_json(bool ok, const std::string &extra = "") {
    char buf[512];
    snprintf(buf, sizeof(buf),
             "{\"ok\":%s,\"model_path\":\"%s\",\"n_ctx\":%d,\"n_threads\":%d,"
             "\"loaded\":%s,\"rss_kb\":%ld%s%s}",
             ok ? "true" : "false", json_escape(g_model_path).c_str(), g_n_ctx, g_n_threads,
             (g_model && g_ctx) ? "true" : "false", rss_kb(),
             extra.empty() ? "" : ",", extra.c_str());
    return std::string(buf);
}

}  // namespace

extern "C" {

JNIEXPORT jstring JNICALL
Java_com_xart_shad_LlamaBridge_nativeVersion(JNIEnv *env, jclass) {
    // llama.cpp does not expose a version string through the C API; report the
    // device count the runtime was compiled with instead of inventing a number.
    char buf[64];
    snprintf(buf, sizeof(buf), "{\"ok\":true,\"backend_devices\":%d}", (int) llama_max_devices());
    return env->NewStringUTF(buf);
}

JNIEXPORT jstring JNICALL
Java_com_xart_shad_LlamaBridge_nativeLoad(JNIEnv *env, jclass, jstring path, jint n_ctx,
                                          jint n_threads, jint n_gpu_layers) {
    std::lock_guard<std::mutex> guard(g_lock);
    const std::string p = env_str(env, path);
    if (p.empty()) return env->NewStringUTF("{\"ok\":false,\"error\":\"empty_path\"}");
    release_all();
    llama_backend_init();

    llama_model_params mp = llama_model_default_params();
    mp.n_gpu_layers = n_gpu_layers > 0 ? n_gpu_layers : 0;

    const auto t0 = std::chrono::steady_clock::now();
    g_model = llama_model_load_from_file(p.c_str(), mp);
    const auto t1 = std::chrono::steady_clock::now();
    if (!g_model) {
        char buf[256];
        snprintf(buf, sizeof(buf),
                 "{\"ok\":false,\"error\":\"model_load_failed\",\"model_path\":\"%s\"}",
                 json_escape(p).c_str());
        return env->NewStringUTF(buf);
    }

    llama_context_params cp = llama_context_default_params();
    cp.n_ctx = n_ctx > 0 ? n_ctx : 2048;
    cp.n_batch = 256;
    cp.n_ubatch = 256;
    cp.n_threads = n_threads > 0 ? n_threads : 4;
    cp.n_threads_batch = cp.n_threads;
    g_ctx = llama_init_from_model(g_model, cp);
    if (!g_ctx) {
        llama_model_free(g_model);
        g_model = nullptr;
        return env->NewStringUTF("{\"ok\":false,\"error\":\"context_create_failed\"}");
    }

    llama_sampler_chain_params sp = llama_sampler_chain_default_params();
    g_smpl = llama_sampler_chain_init(sp);
    llama_sampler_chain_add(g_smpl, llama_sampler_init_penalties(
        llama_vocab_n_tokens(llama_model_get_vocab(g_model)), 64, 1.15f, 0.0f, 0.0f));
    llama_sampler_chain_add(g_smpl, llama_sampler_init_top_k(40));
    llama_sampler_chain_add(g_smpl, llama_sampler_init_top_p(0.95f, 1));
    llama_sampler_chain_add(g_smpl, llama_sampler_init_temp(0.7f));
    llama_sampler_chain_add(g_smpl, llama_sampler_init_dist(LLAMA_DEFAULT_SEED));

    g_n_ctx = (int) llama_n_ctx(g_ctx);
    g_n_threads = cp.n_threads;
    g_model_path = p;

    char extra[192];
    snprintf(extra, sizeof(extra), "\"load_ms\":%lld,\"n_params\":%lld,\"model_size\":%lld",
             (long long) std::chrono::duration_cast<std::chrono::milliseconds>(t1 - t0).count(),
             (long long) llama_model_n_params(g_model),
             (long long) llama_model_size(g_model));

    std::string out = info_json(true, extra);
    out.pop_back();               // drop trailing '}'
    out += "}";
    return env->NewStringUTF(out.c_str());
}

JNIEXPORT jstring JNICALL
Java_com_xart_shad_LlamaBridge_nativeGenerate(JNIEnv *env, jclass, jstring prompt,
                                              jint max_tokens, jfloat temp, jfloat top_p,
                                              jstring stop_csv) {
    std::lock_guard<std::mutex> guard(g_lock);
    if (!g_model || !g_ctx) {
        return env->NewStringUTF("{\"ok\":false,\"error\":\"model_not_loaded\"}");
    }
    const std::string text = env_str(env, prompt);
    const std::string stops = env_str(env, stop_csv);

    const llama_vocab *vocab = llama_model_get_vocab(g_model);
    int n_prompt = -llama_tokenize(vocab, text.c_str(), (int32_t) text.size(), nullptr, 0, true, true);
    if (n_prompt <= 0) return env->NewStringUTF("{\"ok\":false,\"error\":\"tokenize_failed\"}");

    std::vector<llama_token> tokens(n_prompt);
    if (llama_tokenize(vocab, text.c_str(), (int32_t) text.size(), tokens.data(), (int32_t) tokens.size(),
                       true, true) < 0) {
        return env->NewStringUTF("{\"ok\":false,\"error\":\"tokenize_failed\"}");
    }
    // Never overflow the context window.
    const int budget = std::max(8, g_n_ctx - 8);
    if ((int) tokens.size() > budget) {
        tokens.erase(tokens.begin(), tokens.end() - budget);
    }
    llama_memory_clear(llama_get_memory(g_ctx), true);

    // Rebuild the sampler chain per call so temperature/top_p are honoured.
    llama_sampler_free(g_smpl);
    llama_sampler_chain_params sp = llama_sampler_chain_default_params();
    g_smpl = llama_sampler_chain_init(sp);
    llama_sampler_chain_add(g_smpl, llama_sampler_init_penalties(
        llama_vocab_n_tokens(vocab), 64, 1.15f, 0.0f, 0.0f));
    llama_sampler_chain_add(g_smpl, llama_sampler_init_top_k(40));
    llama_sampler_chain_add(g_smpl, llama_sampler_init_top_p(top_p > 0 ? top_p : 0.95f, 1));
    llama_sampler_chain_add(g_smpl, llama_sampler_init_temp(temp > 0 ? temp : 0.7f));
    llama_sampler_chain_add(g_smpl, llama_sampler_init_dist(LLAMA_DEFAULT_SEED));

    const auto t0 = std::chrono::steady_clock::now();
    llama_batch batch = llama_batch_get_one(tokens.data(), (int32_t) tokens.size());
    if (llama_decode(g_ctx, batch) != 0) {
        return env->NewStringUTF("{\"ok\":false,\"error\":\"decode_failed\"}");
    }
    const auto t1 = std::chrono::steady_clock::now();

    std::vector<std::string> stop_list;
    if (!stops.empty()) {
        size_t start = 0;
        while (start <= stops.size()) {
            size_t comma = stops.find(',', start);
            if (comma == std::string::npos) comma = stops.size();
            std::string s = stops.substr(start, comma - start);
            if (!s.empty()) stop_list.push_back(s);
            if (comma == stops.size()) break;
            start = comma + 1;
        }
    }

    std::string out;
    int generated = 0;
    const int max_new = max_tokens > 0 ? max_tokens : 192;
    bool hit_eog = false;
    char piece[256];
    for (int i = 0; i < max_new && (int) (tokens.size() + generated) < budget; ++i) {
        llama_token id = llama_sampler_sample(g_smpl, g_ctx, -1);
        if (llama_vocab_is_eog(vocab, id)) { hit_eog = true; break; }
        int n = llama_token_to_piece(vocab, id, piece, sizeof(piece), 0, false);
        if (n > 0) {
            out.append(piece, n);
            generated++;
        }
        bool stop = false;
        for (const auto &s : stop_list) {
            if (!s.empty() && out.size() >= s.size() &&
                out.compare(out.size() - s.size(), s.size(), s) == 0) {
                out.erase(out.size() - s.size());
                stop = true;
                break;
            }
        }
        if (stop) break;
        llama_batch b = llama_batch_get_one(&id, 1);
        if (llama_decode(g_ctx, b) != 0) break;
    }
    const auto t2 = std::chrono::steady_clock::now();
    const double prefill_ms =
        (double) std::chrono::duration_cast<std::chrono::microseconds>(t1 - t0).count() / 1000.0;
    const double gen_ms =
        (double) std::chrono::duration_cast<std::chrono::microseconds>(t2 - t1).count() / 1000.0;

    char head[320];
    snprintf(head, sizeof(head),
             "{\"ok\":true,\"text\":\"%s\",\"tokens_prompt\":%d,\"tokens_out\":%d,"
             "\"prefill_ms\":%.1f,\"gen_ms\":%.1f,\"tok_per_s\":%.2f,\"eog\":%s,"
             "\"rss_kb\":%ld",
             json_escape(out).c_str(), (int) tokens.size(), generated, prefill_ms, gen_ms,
             gen_ms > 0 ? (generated * 1000.0 / gen_ms) : 0.0, hit_eog ? "true" : "false", rss_kb());
    return env->NewStringUTF(head);
}

JNIEXPORT jstring JNICALL
Java_com_xart_shad_LlamaBridge_nativeInfo(JNIEnv *env, jclass) {
    std::lock_guard<std::mutex> guard(g_lock);
    std::string out = info_json(g_model != nullptr);
    if (!out.empty() && out.back() == ',' ) out.pop_back();
    return env->NewStringUTF(out.c_str());
}

JNIEXPORT void JNICALL
Java_com_xart_shad_LlamaBridge_nativeFree(JNIEnv *, jclass) {
    std::lock_guard<std::mutex> guard(g_lock);
    release_all();
    llama_backend_free();
}

}  // extern "C"
