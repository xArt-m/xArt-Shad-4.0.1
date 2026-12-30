package com.xart.shad

/**
 * Real llama.cpp runtime binding.
 *
 * The library is built by CMake (see android_overlay/cpp) and loaded here. If it
 * is missing or refuses to load, [available] stays false and [load] returns an
 * explicit error object — nothing pretends a model is running.
 */
object LlamaBridge {
    @Volatile
    private var libLoaded = false

    val available: Boolean
        get() = libLoaded

    private var loadError: String = ""

    init {
        libLoaded = try {
            System.loadLibrary("xart_llama")
            true
        } catch (t: Throwable) {
            loadError = t.message ?: t.javaClass.simpleName
            false
        }
    }

    fun diagnostic(): String =
        if (libLoaded) nativeInfo() else "{\"ok\":false,\"error\":\"library_not_loaded\",\"detail\":\"$loadError\"}"

    fun load(path: String, nCtx: Int, nThreads: Int, nGpuLayers: Int): String =
        if (libLoaded) nativeLoad(path, nCtx, nThreads, nGpuLayers)
        else "{\"ok\":false,\"error\":\"library_not_loaded\",\"detail\":\"$loadError\"}"

    fun generate(prompt: String, maxTokens: Int, temp: Float, topP: Float, stopCsv: String): String =
        if (libLoaded) nativeGenerate(prompt, maxTokens, temp, topP, stopCsv)
        else "{\"ok\":false,\"error\":\"library_not_loaded\"}"

    fun unload() {
        if (libLoaded) nativeFree()
    }

    private external fun nativeLoad(path: String, nCtx: Int, nThreads: Int, nGpuLayers: Int): String
    private external fun nativeGenerate(prompt: String, maxTokens: Int, temp: Float, topP: Float, stopCsv: String): String
    private external fun nativeInfo(): String
    private external fun nativeFree()
    private external fun nativeVersion(): String
}
