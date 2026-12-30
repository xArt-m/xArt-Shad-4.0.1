#!/usr/bin/env python3
"""
Run from the project root AFTER `flutter create --platforms=android`.
Turns the generated android/ folder into the xArt Shad host app:
  * package / applicationId  -> com.xart.shad, label -> "xArt Shad", minSdk 24
  * Chaquopy (Python 3.13) + darkob==1.20.0
  * Kotlin bridge (MainActivity, SessionVault, KeepAliveService), manifest, icons
Works with both Groovy and Kotlin-DSL templates. Fails loudly if a marker is missing.
"""
import os, re, shutil, sys

ROOT = os.getcwd()
AND = os.path.join(ROOT, "android")
APP = os.path.join(AND, "app")
CHAQUOPY = "17.0.0"
PY_VER = "3.13"
DARKOB = "darkob==1.20.0"
PKG = "com.xart.shad"

def die(msg):
    print("PATCH ERROR:", msg); sys.exit(1)

def rd(p):
    with open(p, encoding="utf-8") as f: return f.read()

def wr(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f: f.write(s)

def pick(*names):
    for n in names:
        if os.path.exists(n): return n
    die("none of these exist: " + ", ".join(names))

# ---------------------------------------------------------------- settings.gradle(.kts)
settings = pick(os.path.join(AND, "settings.gradle.kts"), os.path.join(AND, "settings.gradle"))
s = rd(settings)
kts = settings.endswith(".kts")
if "com.chaquo.python" not in s:
    m = re.search(r'^(\s*)id\s*\(?\s*["\']com\.android\.application["\']\s*\)?\s*version\s*["\'][^"\']+["\']\s*apply\s*false.*$', s, re.M)
    if not m: die("cannot find com.android.application plugin line in " + settings)
    ind = m.group(1)
    line = (ind + 'id("com.chaquo.python") version "%s" apply false' if kts else ind + 'id "com.chaquo.python" version "%s" apply false') % CHAQUOPY
    s = s[:m.end()] + "\n" + line + s[m.end():]
    # Repositories required for Android, Kotlin and Chaquopy plugin resolution.
    mm = re.search(r'pluginManagement\s*\{.*?repositories\s*\{', s, re.S)
    if not mm: die("cannot find pluginManagement.repositories in " + settings)
    repos = [
        "        google()",
        "        mavenCentral()",
        ('        maven { url = uri("https://chaquo.com/maven") }'
         if kts else '        maven { url "https://chaquo.com/maven" }'),
    ]
    s = s[:mm.end()] + "\n" + "\n".join(repos) + s[mm.end():]
    wr(settings, s)
    print("patched", os.path.basename(settings))

# root build.gradle(.kts): add chaquo maven to allprojects repositories
rootb = pick(os.path.join(AND, "build.gradle.kts"), os.path.join(AND, "build.gradle"))
r = rd(rootb)
if "chaquo.com/maven" not in r:
    mm = re.search(r'allprojects\s*\{\s*repositories\s*\{', r)
    if mm:
        repo = ('        maven { url = uri("https://chaquo.com/maven") }' if rootb.endswith(".kts") else '        maven { url "https://chaquo.com/maven" }')
        r = r[:mm.end()] + "\n" + repo + r[mm.end():]
        wr(rootb, r); print("patched", os.path.basename(rootb))

# ---------------------------------------------------------------- app/build.gradle(.kts)
appb = pick(os.path.join(APP, "build.gradle.kts"), os.path.join(APP, "build.gradle"))
a = rd(appb)
akts = appb.endswith(".kts")
if "com.chaquo.python" not in a:
    m = re.search(r'^(\s*)id\s*\(?\s*["\']com\.android\.application["\']\s*\)?\s*$', a, re.M)
    if not m: die("cannot find id(com.android.application) in " + appb)
    ind = m.group(1)
    a = a[:m.end()] + "\n" + ind + ('id("com.chaquo.python")' if akts else 'id "com.chaquo.python"') + a[m.end():]

a, n1 = re.subn(r'(namespace\s*=?\s*)["\'][^"\']*["\']', r'\1"%s"' % PKG, a)
a, n2 = re.subn(r'(applicationId\s*=?\s*)["\'][^"\']*["\']', r'\1"%s"' % PKG, a)
if n1 == 0 or n2 == 0: die("namespace/applicationId markers not found in " + appb)
a = re.sub(r'minSdk(Version)?\s*=?\s*flutter\.minSdkVersion', 'minSdk = 24' if akts else 'minSdkVersion 24', a)
if "minSdk" not in a: die("minSdk marker not found")

abi = ('        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }' if akts
       else '        ndk { abiFilters "arm64-v8a", "x86_64" }')
if "abiFilters" not in a:
    m = re.search(r'defaultConfig\s*\{', a)
    if not m: die("defaultConfig not found")
    a = a[:m.end()] + "\n" + abi + a[m.end():]
# ---- native build (llama.cpp runtime -> libxart_llama.so)
ndk_line = ('    ndkVersion = "27.0.12077973"' if akts else '    ndkVersion "27.0.12077973"')
if "ndkVersion" not in a:
    m = re.search(r'^android\s*\{', a, re.M)
    if not m: die("android block not found")
    a = a[:m.end()] + "\n" + ndk_line + a[m.end():]

ext_block = (
    '    externalNativeBuild {\n'
    '        cmake {\n'
    '            path = file("src/main/cpp/CMakeLists.txt")\n'
    '            version = "3.22.1"\n'
    '        }\n'
    '    }\n'
    '    packagingOptions {\n'
    '        jniLibs { useLegacyPackaging = false }\n'
    '    }\n'
) if akts else (
    '    externalNativeBuild {\n'
    '        cmake {\n'
    '            path "src/main/cpp/CMakeLists.txt"\n'
    '            version "3.22.1"\n'
    '        }\n'
    '    }\n'
)
if "externalNativeBuild" not in a:
    m = re.search(r'^android\s*\{', a, re.M)
    a = a[:m.end()] + "\n" + ext_block + a[m.end():]

cmake_args = ('        externalNativeBuild {\n'
              '            cmake {\n'
              '                arguments += listOf("-DANDROID_STL=c++_shared")\n'
              '                cppFlags += listOf("-O2")\n'
              '            }\n'
              '        }\n') if akts else (
              '        externalNativeBuild {\n'
              '            cmake {\n'
              '                arguments "-DANDROID_STL=c++_shared"\n'
              '                cppFlags "-O2"\n'
              '            }\n'
              '        }\n')
if "ANDROID_STL" not in a:
    m = re.search(r'defaultConfig\s*\{', a)
    a = a[:m.end()] + "\n" + cmake_args + a[m.end():]

# keep the .gguf asset uncompressed so llama.cpp can mmap the extracted copy
a = a.replace('apply from: "modelassets.gradle"', '')
if "modelassets.gradle" not in a:
    a = a.rstrip() + ("\n\napply(from = \"modelassets.gradle\")\n" if akts
                      else '\n\napply from: "modelassets.gradle"\n')
wr(os.path.join(APP, "modelassets.gradle"), '''// Model asset packaging (Groovy, shared by Groovy/Kotlin app scripts)
android {
    androidResources {
        noCompress += ["gguf"]
    }
}
''')

# chaquopy configuration lives in a Groovy script (valid from Kotlin DSL too)
apply_line = 'apply(from = "chaquopy.gradle")' if akts else 'apply from: "chaquopy.gradle"'
if "chaquopy.gradle" not in a:
    a = a.rstrip() + "\n\n" + apply_line + "\n"
wr(appb, a)
print("patched", os.path.basename(appb))

wr(os.path.join(APP, "chaquopy.gradle"), '''// Chaquopy configuration (Groovy, shared by Groovy/Kotlin app scripts)
def cfg = {
    version = "%(py)s"
    pip {
        install "%(darkob)s"
        install "aiohttp"
        install "requests"
        install "pycryptodome"
    }
}
dependencies {
    implementation "androidx.core:core:1.13.1"
}
if (project.extensions.findByName("chaquopy") != null) {
    project.extensions.getByName("chaquopy").defaultConfig(cfg)
} else {
    android.defaultConfig.python(cfg)
}
''' % {"py": PY_VER, "darkob": DARKOB})

# ---------------------------------------------------------------- sources
shutil.rmtree(os.path.join(APP, "src/main/kotlin"), ignore_errors=True)
shutil.rmtree(os.path.join(APP, "src/main/java"), ignore_errors=True)
kdir = os.path.join(APP, "src/main/kotlin/com/xart/shad")
os.makedirs(kdir, exist_ok=True)
for f in ("MainActivity.kt", "SessionVault.kt", "KeepAliveService.kt",
          "LlamaBridge.kt", "ModelProvisioner.kt"):
    shutil.copy(os.path.join(ROOT, "android_overlay/kotlin", f), os.path.join(kdir, f))
shutil.copy(os.path.join(ROOT, "android_overlay/AndroidManifest.xml"), os.path.join(APP, "src/main/AndroidManifest.xml"))

cpp_dst = os.path.join(APP, "src/main/cpp")
os.makedirs(cpp_dst, exist_ok=True)
for f in ("CMakeLists.txt", "xart_llama.cpp"):
    shutil.copy(os.path.join(ROOT, "android_overlay/cpp", f), os.path.join(cpp_dst, f))
model_assets = os.path.join(APP, "src/main/assets/models")
os.makedirs(model_assets, exist_ok=True)
print("native sources copied to", cpp_dst)

pydst = os.path.join(APP, "src/main/python")
shutil.rmtree(pydst, ignore_errors=True)
shutil.copytree(os.path.join(ROOT, "python"), pydst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

# ---------------------------------------------------------------- icons
res = os.path.join(APP, "src/main/res")
icons = os.path.join(ROOT, "assets/icon")
for d in ("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"):
    dst = os.path.join(res, "mipmap-" + d)
    os.makedirs(dst, exist_ok=True)
    for n in ("ic_launcher.png", "ic_launcher_round.png"):
        shutil.copy(os.path.join(icons, "legacy", "mipmap-" + d, n), os.path.join(dst, n))
xx = os.path.join(res, "mipmap-xxxhdpi")
shutil.copy(os.path.join(icons, "adaptive_fg.png"), os.path.join(xx, "ic_launcher_foreground.png"))
shutil.copy(os.path.join(icons, "adaptive_bg.png"), os.path.join(xx, "ic_launcher_background.png"))
adaptive = '''<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@mipmap/ic_launcher_background"/>
    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>
</adaptive-icon>
'''
wr(os.path.join(res, "mipmap-anydpi-v26/ic_launcher.xml"), adaptive)
wr(os.path.join(res, "mipmap-anydpi-v26/ic_launcher_round.xml"), adaptive)
print("android project patched OK")
