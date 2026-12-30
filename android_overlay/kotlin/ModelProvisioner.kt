package com.xart.shad

import android.content.Context
import android.content.res.AssetManager
import java.io.File
import java.security.MessageDigest

/**
 * Copies the GGUF shipped inside the APK (assets/models/*.gguf) into app storage
 * once, so llama.cpp can mmap it. Reports exactly what it did; if the APK has no
 * model the result is `bundled = false` and the app stays on the NLU engine.
 */
object ModelProvisioner {
    data class Result(
        val bundled: Boolean,
        val file: String,
        val bytes: Long,
        val copied: Boolean,
        val sha256: String,
        val error: String = ""
    )

    fun ensure(context: Context, modelsDir: File): Result {
        modelsDir.mkdirs()
        val assets: AssetManager = context.assets
        val names = try {
            assets.list("models")?.filter { it.endsWith(".gguf") } ?: emptyList()
        } catch (t: Throwable) {
            return Result(false, "", 0, false, "", t.message ?: "asset_list_failed")
        }
        if (names.isEmpty()) return Result(false, "", 0, false, "")

        val name = names.first()
        val marker = File(modelsDir, "$name.sha256")
        val dst = File(modelsDir, name)
        return try {
            if (dst.exists() && marker.exists() && marker.readText().isNotBlank()) {
                return Result(true, name, dst.length(), false, marker.readText().trim())
            }
            val tmp = File(modelsDir, "$name.part")
            assets.open("models/$name").use { input ->
                tmp.outputStream().use { out -> input.copyTo(out, 1 shl 20) }
            }
            if (dst.exists()) dst.delete()
            if (!tmp.renameTo(dst)) {
                tmp.copyTo(dst, overwrite = true)
                tmp.delete()
            }
            val digest = sha256(dst)
            marker.writeText(digest)
            Result(true, name, dst.length(), true, digest)
        } catch (t: Throwable) {
            Result(false, name, 0, false, "", t.message ?: "copy_failed")
        }
    }

    private fun sha256(file: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buf = ByteArray(1 shl 20)
            while (true) {
                val n = input.read(buf)
                if (n <= 0) break
                md.update(buf, 0, n)
            }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }
}
