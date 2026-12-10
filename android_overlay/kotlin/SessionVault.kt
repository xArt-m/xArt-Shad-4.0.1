package com.xart.shad

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * darkob keeps its login in <sessions>/<account>.max (plain file, app-private, no-backup dir).
 * This vault stores an AES-256-GCM encrypted copy of every session; the key lives in the
 * Android Keystore and never leaves it. Plain copies are removed when the app is closed.
 */
class SessionVault(ctx: Context, private val plainDir: File) {
    private val dir = File(ctx.filesDir, "vault").apply { mkdirs() }
    private val alias = "xart_shad_session_key_v1"

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(alias, null) as? SecretKey)?.let { return it }
        val kg = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        kg.init(
            KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return kg.generateKey()
    }

    private fun enc(bytes: ByteArray): ByteArray {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, key())
        return c.iv + c.doFinal(bytes)
    }

    private fun dec(blob: ByteArray): ByteArray {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, blob.copyOfRange(0, 12)))
        return c.doFinal(blob, 12, blob.size - 12)
    }

    @Synchronized fun unsealAll(): Int {
        plainDir.mkdirs()
        var n = 0
        dir.listFiles { f -> f.name.endsWith(".max.enc") }?.forEach { f ->
            val target = File(plainDir, f.name.removeSuffix(".enc"))
            if (!target.exists()) {
                try {
                    target.writeBytes(dec(f.readBytes())); n++
                } catch (_: Throwable) { /* unreadable entry is kept untouched */ }
            }
        }
        return n
    }

    @Synchronized fun syncAll() {
        plainDir.listFiles { f -> f.name.endsWith(".max") }?.forEach { p ->
            val e = File(dir, p.name + ".enc")
            if (!e.exists() || p.lastModified() > e.lastModified()) {
                val tmp = File(dir, p.name + ".tmp")
                tmp.writeBytes(enc(p.readBytes()))
                tmp.renameTo(e)
            }
        }
    }

    @Synchronized fun remove(account: String) {
        File(dir, "$account.max.enc").delete()
        File(plainDir, "$account.max").delete()
    }

    @Synchronized fun wipePlain() {
        plainDir.listFiles()?.forEach { if (it.name.endsWith(".max")) it.delete() }
    }
}
