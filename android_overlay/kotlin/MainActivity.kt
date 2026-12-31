package com.xart.shad

import android.Manifest
import android.app.Activity
import android.content.ContentValues
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.provider.OpenableColumns
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.util.concurrent.Executors

class MainActivity : FlutterActivity() {
    private val channelName = "xart/bridge"
    private val main = Handler(Looper.getMainLooper())
    private val pool = Executors.newFixedThreadPool(4)
    private val initLock = Any()
    @Volatile private var bridge: PyObject? = null
    private lateinit var vault: SessionVault
    private var pendingPick: MethodChannel.Result? = null
    private var pendingFilePick: MethodChannel.Result? = null
    private val pickCode = 4101
    private val pickFileCode = 4103

    private fun homeDir(): File = File(noBackupFilesDir, "xart_home").apply { mkdirs() }
    private fun dataDir(): File = File(filesDir, "xart_data").apply { mkdirs() }
    private fun sessionsDir(): File = File(homeDir(), ".darkob/sessions").apply { mkdirs() }

    private fun ensurePython(): PyObject {
        bridge?.let { return it }
        synchronized(initLock) {
            bridge?.let { return it }
            if (!Python.isStarted()) Python.start(AndroidPlatform(applicationContext))
            vault = SessionVault(applicationContext, sessionsDir())
            vault.unsealAll()
            val mod = Python.getInstance().getModule("xart.bridge")
            mod.callAttr("init", homeDir().absolutePath, dataDir().absolutePath)
            bridge = mod
            return mod
        }
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        vault = SessionVault(applicationContext, sessionsDir())
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, channelName).setMethodCallHandler { call, result ->
            when (call.method) {
                "py" -> {
                    val m = call.argument<String>("m") ?: ""
                    val a = call.argument<String>("a") ?: "{}"
                    pool.execute {
                        try {
                            val mod = ensurePython()
                            val out = mod.callAttr("call", m, a).toString()
                            try {
                                if (m == "logout") {
                                    val acc = org.json.JSONObject(a).optString("account")
                                    if (acc.isNotEmpty()) vault.remove(acc)
                                }
                                vault.syncAll()
                            } catch (_: Throwable) { }
                            main.post { result.success(out) }
                        } catch (t: Throwable) {
                            val msg = (t.message ?: t.javaClass.simpleName).replace("\"", "'")
                            main.post { result.success("{\"ok\":false,\"error\":\"Python: $msg\",\"code\":\"NATIVE\"}") }
                        }
                    }
                }
                "keepAlive" -> {
                    val on = call.argument<Boolean>("on") ?: false
                    val text = call.argument<String>("text") ?: ""
                    if (on) {
                        requestNotifPermission()
                        KeepAliveService.start(applicationContext, text)
                    } else KeepAliveService.stop(applicationContext)
                    result.success(true)
                }
                "notify" -> {
                    KeepAliveService.notifyDone(applicationContext, call.argument<String>("title") ?: "", call.argument<String>("text") ?: "")
                    result.success(true)
                }
                "saveBackup" -> {
                    val src = call.argument<String>("path") ?: ""
                    pool.execute {
                        try {
                            val name = saveToDownloads(File(src))
                            main.post { result.success(name) }
                        } catch (t: Throwable) {
                            main.post { result.error("SAVE", t.message, null) }
                        }
                    }
                }
                "pickBackup" -> {
                    pendingPick = result
                    val i = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE); type = "*/*"
                    }
                    startActivityForResult(i, pickCode)
                }
                "pickFile" -> {
                    // SAF grants access only to the file the user explicitly picks.
                    pendingFilePick = result
                    val i = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE); type = "*/*"
                    }
                    startActivityForResult(i, pickFileCode)
                }
                "cacheDir" -> result.success(cacheDir.absolutePath)
                "openUrl" -> {
                    try {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(call.argument<String>("url"))))
                        result.success(true)
                    } catch (t: Throwable) { result.success(false) }
                }
                else -> result.notImplemented()
            }
        }
    }

    private fun requestNotifPermission() {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            ActivityCompat.requestPermissions(this, arrayOf(Manifest.permission.POST_NOTIFICATIONS), 4102)
        }
    }

    private fun saveToDownloads(src: File): String {
        val name = "xArt-Shad-backup-" + System.currentTimeMillis() / 1000 + ".zip"
        if (Build.VERSION.SDK_INT >= 29) {
            val cv = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.MIME_TYPE, "application/zip")
                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
            }
            val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv)
                ?: throw IllegalStateException("cannot create file")
            contentResolver.openOutputStream(uri)!!.use { out -> src.inputStream().use { it.copyTo(out) } }
        } else {
            val dir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: filesDir
            dir.mkdirs()
            src.copyTo(File(dir, name), overwrite = true)
            return File(dir, name).absolutePath
        }
        return "Downloads/$name"
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        val isBackup = requestCode == pickCode
        val isFile = requestCode == pickFileCode
        if (!isBackup && !isFile) return
        val res = if (isBackup) pendingPick else pendingFilePick
        if (isBackup) pendingPick = null else pendingFilePick = null
        val uri = data?.data
        if (res == null) return
        if (resultCode != Activity.RESULT_OK || uri == null) { res.success(null); return }
        pool.execute {
            try {
                val dst = if (isBackup) {
                    File(cacheDir, "restore.zip")
                } else {
                    val name = contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor ->
                        if (cursor.moveToFirst()) cursor.getString(0) else null
                    } ?: "selected-${System.currentTimeMillis()}"
                    val safeName = name.replace(Regex("[^A-Za-z0-9._-]"), "_")
                    File(cacheDir, safeName)
                }
                contentResolver.openInputStream(uri)!!.use { input -> dst.outputStream().use { output -> input.copyTo(output) } }
                main.post { res.success(dst.absolutePath) }
            } catch (t: Throwable) {
                main.post { res.error("PICK", t.message, null) }
            }
        }
    }

    override fun onStop() {
        super.onStop()
        // Persist (encrypt) any session change as soon as the UI leaves the foreground.
        pool.execute { try { vault.syncAll() } catch (_: Throwable) { } }
    }

    override fun onDestroy() {
        if (isFinishing) {
            try { if (bridge != null) bridge!!.callAttr("call", "shutdown", "{}") } catch (_: Throwable) { }
            try { vault.syncAll(); vault.wipePlain() } catch (_: Throwable) { }
        }
        super.onDestroy()
    }
}
