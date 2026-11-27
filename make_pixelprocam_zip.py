import os
import zipfile

PROJECT_DIR = "PixelProCam"
ZIP_NAME = "PixelProCam.zip"

FILES = {
    ".gitignore": r'''*.iml
.gradle/
.idea/
local.properties
build/
app/build/
captures/
.cxx/
''',

    "settings.gradle.kts": r'''pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "PixelProCam"
include(":app")
''',

    "build.gradle.kts": r'''plugins {
    id("com.android.application") version "8.7.3" apply false
    id("org.jetbrains.kotlin.android") version "2.0.21" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.0.21" apply false
}
''',

    "gradle.properties": r'''org.gradle.jvmargs=-Xmx2048m -Dfile.encoding=UTF-8
android.useAndroidX=true
kotlin.code.style=official
''',

    ".github/workflows/build-apk.yml": r'''name: Build PixelProCam APK

on:
  push:
    branches: [ "main" ]
  workflow_dispatch:

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: 17
      - name: Setup Gradle
        uses: gradle/actions/setup-gradle@v4
        with:
          gradle-version: 8.11.1
      - name: Build Debug APK
        run: gradle assembleDebug
      - name: Upload APK
        uses: actions/upload-artifact@v4
        with:
          name: PixelProCam-debug-apk
          path: app/build/outputs/apk/debug/app-debug.apk
''',

    "app/build.gradle.kts": r'''plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "com.pixelprocam.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.pixelprocam.app"
        minSdk = 34
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"

        ndk {
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
        externalNativeBuild {
            cmake {
                cppFlags += listOf("-std=c++17", "-O3", "-ffast-math")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    externalNativeBuild {
        cmake {
            path = file("src/main/cpp/CMakeLists.txt")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.10.01")
    implementation(composeBom)
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.material3:material3")
}
''',

    "app/src/main/AndroidManifest.xml": r'''<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">

    <uses-feature android:name="android.hardware.camera" android:required="true" />
    <uses-feature android:name="android.hardware.camera.raw" android:required="false" />
    <uses-feature android:glEsVersion="0x00030000" android:required="true" />

    <uses-permission android:name="android.permission.CAMERA" />
    <uses-permission android:name="android.permission.RECORD_AUDIO" />

    <application
        android:allowBackup="true"
        android:label="PixelProCam"
        android:supportsRtl="true"
        android:theme="@android:style/Theme.Material.NoActionBar">
        <activity
            android:name=".MainActivity"
            android:exported="true"
            android:screenOrientation="portrait">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
    </application>
</manifest>
''',

    "app/src/main/cpp/CMakeLists.txt": r'''cmake_minimum_required(VERSION 3.22.1)
project("pixelprocam_native")

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_library(
    pixelprocam_native
    SHARED
    raw_stacker.cpp
)

find_library(log-lib log)
target_link_libraries(pixelprocam_native ${log-lib})
''',

    "app/src/main/cpp/raw_stacker.cpp": r'''#include <jni.h>
#include <cstdint>
#include <cstdlib>
#include <cmath>
#include <limits>
#include <algorithm>
#include <vector>

namespace {

inline uint16_t readPixel(const uint8_t* base, int x, int y, int rowStride) {
    const auto* row = reinterpret_cast<const uint16_t*>(base + static_cast<size_t>(y) * rowStride);
    return row[x];
}

void estimateBayerShift(
    const uint8_t* refBase,
    const uint8_t* curBase,
    int width,
    int height,
    int rowStride,
    int& bestDx,
    int& bestDy
) {
    const int searchRadius = 12;
    const int margin = searchRadius + 16;
    const int startX = (width / 4) & ~1;
    const int endX = std::min(width - margin, (width * 3 / 4) & ~1);
    const int startY = (height / 4) & ~1;
    const int endY = std::min(height - margin, (height * 3 / 4) & ~1);

    int64_t bestCost = std::numeric_limits<int64_t>::max();
    bestDx = 0;
    bestDy = 0;

    for (int dy = -searchRadius; dy <= searchRadius; dy += 2) {
        for (int dx = -searchRadius; dx <= searchRadius; dx += 2) {
            int64_t cost = 0;
            for (int y = startY; y < endY; y += 16) {
                const auto* refRow = reinterpret_cast<const uint16_t*>(refBase + static_cast<size_t>(y) * rowStride);
                const auto* curRow = reinterpret_cast<const uint16_t*>(curBase + static_cast<size_t>(y + dy) * rowStride);
                for (int x = startX; x < endX; x += 16) {
                    cost += std::abs(static_cast<int>(refRow[x]) - static_cast<int>(curRow[x + dx]));
                }
            }
            if (cost < bestCost) {
                bestCost = cost;
                bestDx = dx;
                bestDy = dy;
            }
        }
    }
}

} // namespace

extern "C" JNIEXPORT void JNICALL
Java_com_pixelprocam_app_processing_RawStackerNative_stackRawFrames(
    JNIEnv* env,
    jobject /* this */,
    jobjectArray frameBuffers,
    jint width,
    jint height,
    jint rowStride,
    jobject outputBuffer
) {
    const jsize frameCount = env->GetArrayLength(frameBuffers);
    if (frameCount <= 0) return;

    std::vector<const uint8_t*> frames(frameCount);
    for (jsize i = 0; i < frameCount; ++i) {
        jobject buf = env->GetObjectArrayElement(frameBuffers, i);
        frames[i] = static_cast<const uint8_t*>(env->GetDirectBufferAddress(buf));
        env->DeleteLocalRef(buf);
    }

    auto* outPtr = static_cast<uint16_t*>(env->GetDirectBufferAddress(outputBuffer));
    if (!outPtr || !frames[0]) return;

    std::vector<int> shiftX(frameCount, 0);
    std::vector<int> shiftY(frameCount, 0);
    for (jsize i = 1; i < frameCount; ++i) {
        if (frames[i]) {
            estimateBayerShift(frames[0], frames[i], width, height, rowStride, shiftX[i], shiftY[i]);
        }
    }

    const uint8_t* refBase = frames[0];

    for (int y = 0; y < height; ++y) {
        const auto* refRow = reinterpret_cast<const uint16_t*>(refBase + static_cast<size_t>(y) * rowStride);
        uint16_t* dstRow = outPtr + static_cast<size_t>(y) * width;

        for (int x = 0; x < width; ++x) {
            const float refVal = static_cast<float>(refRow[x]);
            const float threshold = 48.0f + 0.08f * refVal;

            float weightedSum = refVal;
            float weightTotal = 1.0f;

            for (jsize i = 1; i < frameCount; ++i) {
                const int sx = x + shiftX[i];
                const int sy = y + shiftY[i];
                if (sx < 0 || sx >= width || sy < 0 || sy >= height || !frames[i]) continue;

                const float val = static_cast<float>(readPixel(frames[i], sx, sy, rowStride));
                const float diff = std::fabs(val - refVal);

                if (diff < threshold) {
                    const float w = 1.0f - (diff / threshold);
                    weightedSum += val * w;
                    weightTotal += w;
                }
            }

            const int merged = static_cast<int>(weightedSum / weightTotal + 0.5f);
            dstRow[x] = static_cast<uint16_t>(std::clamp(merged, 0, 65535));
        }
    }
}
''',

    "app/src/main/java/com/pixelprocam/app/processing/RawStackerNative.kt": r'''package com.pixelprocam.app.processing

import java.nio.ByteBuffer

object RawStackerNative {
    init {
        System.loadLibrary("pixelprocam_native")
    }

    external fun stackRawFrames(
        frameBuffers: Array<ByteBuffer>,
        width: Int,
        height: Int,
        rowStride: Int,
        outputBuffer: ByteBuffer
    )
}
''',

    "app/src/main/java/com/pixelprocam/app/camera/CameraModels.kt": r'''package com.pixelprocam.app.camera

import android.content.Context
import kotlin.math.roundToInt

enum class CaptureType { PHOTO, VIDEO }
enum class ShootMode { AUTO, M, C1, C2 }

enum class DialParam(val shortLabel: String) {
    ISO("ISO"),
    SHUTTER("S"),
    FOCUS("MF"),
    WB("WB"),
    EV("EV")
}

enum class VideoFps(val fps: Int) {
    FPS_24(24),
    FPS_30(30),
    FPS_60(60);

    val shutter180Ns: Long
        get() = 1_000_000_000L / (fps * 2L)
}

enum class ExtensionMode(val label: String) {
    OFF("PRO"),
    NIGHT("NIGHT"),
    HDR("HDR")
}

data class CameraCapabilities(
    val minIso: Int = 50,
    val maxIso: Int = 6400,
    val minExposureNs: Long = 100_000L,
    val maxExposureNs: Long = 4_000_000_000L,
    val minFocusDistance: Float = 10f,
    val minZoom: Float = 0.67f,
    val maxZoom: Float = 8.0f,
    val minEv: Int = -12,
    val maxEv: Int = 12,
    val evStep: Float = 0.1667f,
    val supportsRaw: Boolean = true,
    val supportsHlg10: Boolean = false,
    val supportsUnprocessedAudio: Boolean = false,
    val supportsNightExtension: Boolean = false,
    val supportsHdrExtension: Boolean = false
)

data class CameraUiState(
    val captureType: CaptureType = CaptureType.PHOTO,
    val mode: ShootMode = ShootMode.M,
    val activeDial: DialParam = DialParam.SHUTTER,
    val iso: Int = 200,
    val shutterNs: Long = 16_666_666L,
    val focusDistance: Float? = null,
    val wbKelvin: Int = 0,
    val evIndex: Int = 0,
    val zoomRatio: Float = 1.0f,
    val captureRaw: Boolean = true,
    val rawBurstStack: Boolean = false,
    val extensionMode: ExtensionMode = ExtensionMode.OFF,
    val focusPeaking: Boolean = false,
    val zebraStripes: Boolean = false,
    val showGrid: Boolean = true,
    val lutEnabled: Boolean = false,
    val lutName: String = "OFF",
    val lutIntensity: Float = 1.0f,
    val videoFps: VideoFps = VideoFps.FPS_30,
    val hlg10Enabled: Boolean = true,
    val shutterAngle180Lock: Boolean = true,
    val unprocessedAudio: Boolean = true,
    val isRecording: Boolean = false,
    val isCapturing: Boolean = false,
    val statusBanner: String = "PixelProCam Ready"
) {
    val effectiveShutterNs: Long
        get() = if (captureType == CaptureType.VIDEO && shutterAngle180Lock) {
            videoFps.shutter180Ns
        } else {
            shutterNs
        }
}

object CameraStops {
    val standardIsos = listOf(
        50, 64, 80, 100, 125, 160, 200, 250, 320, 400,
        500, 640, 800, 1000, 1250, 1600, 2000, 2500, 3200, 4000, 5000, 6400
    )

    val standardShuttersNs = listOf(
        250_000L,
        500_000L,
        1_000_000L,
        2_000_000L,
        4_000_000L,
        8_000_000L,
        16_666_666L,
        33_333_333L,
        66_666_666L,
        125_000_000L,
        250_000_000L,
        500_000_000L,
        1_000_000_000L,
        2_000_000_000L,
        4_000_000_000L
    )

    val standardKelvins = listOf(
        0, 2500, 2800, 3200, 3600, 4000, 4500, 5000, 5500, 6000, 6500, 7000, 7500, 8000
    )

    fun formatShutter(ns: Long): String {
        val sec = ns / 1_000_000_000.0
        return if (sec >= 0.5) {
            if (sec >= 1.0) "${sec.roundToInt()}s" else "1/2s"
        } else {
            "1/${(1.0 / sec).roundToInt()}s"
        }
    }

    fun formatFocus(diopter: Float?): String = when {
        diopter == null -> "AF"
        diopter <= 0.05f -> "INF"
        else -> "%.1fd".format(diopter)
    }

    fun formatWb(kelvin: Int): String = if (kelvin == 0) "AWB" else "${kelvin}K"
}

class PresetStore(context: Context) {
    private val prefs = context.getSharedPreferences("pixel_pro_presets", Context.MODE_PRIVATE)

    fun savePreset(slot: ShootMode, state: CameraUiState) {
        val key = slot.name
        prefs.edit()
            .putInt("${key}_iso", state.iso)
            .putLong("${key}_shutter", state.shutterNs)
            .putFloat("${key}_focus", state.focusDistance ?: -1f)
            .putInt("${key}_wb", state.wbKelvin)
            .putFloat("${key}_zoom", state.zoomRatio)
            .putBoolean("${key}_raw", state.captureRaw)
            .putBoolean("${key}_rawstack", state.rawBurstStack)
            .putBoolean("${key}_peak", state.focusPeaking)
            .putBoolean("${key}_zebra", state.zebraStripes)
            .apply()
    }

    fun loadPreset(slot: ShootMode, fallback: CameraUiState): CameraUiState {
        val key = slot.name
        if (!prefs.contains("${key}_iso")) return fallback.copy(mode = slot)
        val focusRaw = prefs.getFloat("${key}_focus", -1f)
        return fallback.copy(
            mode = slot,
            iso = prefs.getInt("${key}_iso", fallback.iso),
            shutterNs = prefs.getLong("${key}_shutter", fallback.shutterNs),
            focusDistance = if (focusRaw < 0f) null else focusRaw,
            wbKelvin = prefs.getInt("${key}_wb", fallback.wbKelvin),
            zoomRatio = prefs.getFloat("${key}_zoom", fallback.zoomRatio),
            captureRaw = prefs.getBoolean("${key}_raw", fallback.captureRaw),
            rawBurstStack = prefs.getBoolean("${key}_rawstack", fallback.rawBurstStack),
            focusPeaking = prefs.getBoolean("${key}_peak", fallback.focusPeaking),
            zebraStripes = prefs.getBoolean("${key}_zebra", fallback.zebraStripes)
        )
    }
}
''',

    "app/src/main/java/com/pixelprocam/app/camera/PixelVideoRecorder.kt": r'''package com.pixelprocam.app.camera

import android.content.ContentValues
import android.content.Context
import android.media.AudioManager
import android.media.MediaCodecInfo
import android.media.MediaRecorder
import android.net.Uri
import android.os.Environment
import android.os.ParcelFileDescriptor
import android.provider.MediaStore
import android.util.Size
import android.view.Surface
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class PixelVideoRecorder(private val context: Context) {

    private var recorder: MediaRecorder? = null
    private var outputPfd: ParcelFileDescriptor? = null
    private var outputUri: Uri? = null

    val supportsUnprocessedAudio: Boolean by lazy {
        val am = context.getSystemService(AudioManager::class.java)
        am.getProperty(AudioManager.PROPERTY_SUPPORT_AUDIO_SOURCE_UNPROCESSED) == "true"
    }

    fun prepare(
        videoSize: Size,
        fps: Int,
        enableHlg10: Boolean,
        useUnprocessedMic: Boolean
    ): Surface {
        release()

        val stamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
        val tag = if (enableHlg10) "HLG10" else "SDR"
        val values = ContentValues().apply {
            put(MediaStore.Video.Media.DISPLAY_NAME, "PPRO_${tag}_${fps}fps_$stamp.mp4")
            put(MediaStore.Video.Media.MIME_TYPE, "video/mp4")
            put(MediaStore.Video.Media.RELATIVE_PATH, "${Environment.DIRECTORY_DCIM}/PixelProCam")
            put(MediaStore.Video.Media.IS_PENDING, 1)
        }

        val uri = context.contentResolver.insert(
            MediaStore.Video.Media.EXTERNAL_CONTENT_URI,
            values
        ) ?: error("Could not create MediaStore video entry")

        val pfd = context.contentResolver.openFileDescriptor(uri, "rw")
            ?: error("Could not open video file descriptor")

        outputUri = uri
        outputPfd = pfd

        val audioSource = if (useUnprocessedMic && supportsUnprocessedAudio) {
            MediaRecorder.AudioSource.UNPROCESSED
        } else {
            MediaRecorder.AudioSource.CAMCORDER
        }

        val bitrate = when {
            videoSize.width >= 3840 && fps >= 60 -> 85_000_000
            videoSize.width >= 3840 -> 65_000_000
            else -> 32_000_000
        }

        val mr = MediaRecorder(context).apply {
            setAudioSource(audioSource)
            setVideoSource(MediaRecorder.VideoSource.SURFACE)
            setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            setOutputFile(pfd.fileDescriptor)

            setVideoEncoder(MediaRecorder.VideoEncoder.HEVC)
            if (enableHlg10) {
                setVideoEncodingProfileLevel(
                    MediaCodecInfo.CodecProfileLevel.HEVCProfileMain10,
                    MediaCodecInfo.CodecProfileLevel.HEVCMainTierLevel51
                )
            }
            setVideoSize(videoSize.width, videoSize.height)
            setVideoFrameRate(fps)
            setVideoEncodingBitRate(bitrate)

            setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            setAudioSamplingRate(48_000)
            setAudioEncodingBitRate(256_000)
            setAudioChannels(2)

            setOrientationHint(90)
            prepare()
        }

        recorder = mr
        return mr.surface
    }

    fun start() {
        recorder?.start()
    }

    fun stopAndFinalize(): Boolean {
        val stoppedCleanly = runCatching {
            recorder?.stop()
            true
        }.getOrDefault(false)

        val uri = outputUri
        release()

        if (uri != null) {
            if (stoppedCleanly) {
                val done = ContentValues().apply { put(MediaStore.Video.Media.IS_PENDING, 0) }
                context.contentResolver.update(uri, done, null, null)
            } else {
                context.contentResolver.delete(uri, null, null)
            }
        }
        return stoppedCleanly
    }

    fun release() {
        runCatching { recorder?.reset() }
        runCatching { recorder?.release() }
        runCatching { outputPfd?.close() }
        recorder = null
        outputPfd = null
        outputUri = null
    }
}
''',

    "app/src/main/java/com/pixelprocam/app/render/CubeLutLoader.kt": r'''package com.pixelprocam.app.render

import android.content.Context
import android.net.Uri
import java.io.BufferedReader
import java.io.InputStreamReader
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.pow
import kotlin.math.roundToInt

data class CubeLut(
    val title: String,
    val size: Int,
    val domainMin: FloatArray = floatArrayOf(0f, 0f, 0f),
    val domainMax: FloatArray = floatArrayOf(1f, 1f, 1f),
    val rgbaBuffer: ByteBuffer
)

object CubeLutLoader {

    fun loadFromUri(context: Context, uri: Uri, fallbackName: String = "Custom LUT"): Result<CubeLut> =
        runCatching {
            val stream = context.contentResolver.openInputStream(uri)
                ?: error("Cannot open selected .cube file")

            stream.use { input ->
                val reader = BufferedReader(InputStreamReader(input))
                var title = fallbackName
                var size = 0
                var domainMin = floatArrayOf(0f, 0f, 0f)
                var domainMax = floatArrayOf(1f, 1f, 1f)

                val triplets = ArrayList<Float>(33 * 33 * 33 * 3)

                reader.forEachLine { rawLine ->
                    val line = rawLine.substringBefore('#').trim()
                    if (line.isEmpty()) return@forEachLine

                    when {
                        line.startsWith("TITLE", ignoreCase = true) -> {
                            title = line.substringAfter("TITLE").trim().trim('"')
                                .ifEmpty { fallbackName }
                        }
                        line.startsWith("LUT_1D_SIZE", ignoreCase = true) -> {
                            error("1D .cube LUTs are not supported; please pick a 3D .cube LUT")
                        }
                        line.startsWith("LUT_3D_SIZE", ignoreCase = true) -> {
                            size = line.split(Regex("\\s+")).getOrNull(1)?.toIntOrNull()
                                ?: error("Invalid LUT_3D_SIZE")
                        }
                        line.startsWith("DOMAIN_MIN", ignoreCase = true) -> {
                            val parts = line.split(Regex("\\s+"))
                            if (parts.size >= 4) {
                                domainMin = floatArrayOf(
                                    parts[1].toFloat(),
                                    parts[2].toFloat(),
                                    parts[3].toFloat()
                                )
                            }
                        }
                        line.startsWith("DOMAIN_MAX", ignoreCase = true) -> {
                            val parts = line.split(Regex("\\s+"))
                            if (parts.size >= 4) {
                                domainMax = floatArrayOf(
                                    parts[1].toFloat(),
                                    parts[2].toFloat(),
                                    parts[3].toFloat()
                                )
                            }
                        }
                        else -> {
                            val parts = line.split(Regex("\\s+"))
                            if (parts.size >= 3) {
                                val r = parts[0].toFloatOrNull()
                                val g = parts[1].toFloatOrNull()
                                val b = parts[2].toFloatOrNull()
                                if (r != null && g != null && b != null) {
                                    triplets.add(r)
                                    triplets.add(g)
                                    triplets.add(b)
                                }
                            }
                        }
                    }
                }

                if (size !in 2..65) error("Unsupported 3D LUT size: $size")
                val expectedFloats = size * size * size * 3
                if (triplets.size < expectedFloats) {
                    error("Incomplete .cube file: expected ${expectedFloats / 3} entries, found ${triplets.size / 3}")
                }

                val buffer = ByteBuffer
                    .allocateDirect(size * size * size * 4)
                    .order(ByteOrder.nativeOrder())

                var i = 0
                while (i < expectedFloats) {
                    buffer.put(toUByte(triplets[i]))
                    buffer.put(toUByte(triplets[i + 1]))
                    buffer.put(toUByte(triplets[i + 2]))
                    buffer.put(255.toByte())
                    i += 3
                }
                buffer.position(0)

                CubeLut(
                    title = title.take(18),
                    size = size,
                    domainMin = domainMin,
                    domainMax = domainMax,
                    rgbaBuffer = buffer
                )
            }
        }

    fun builtInWarmFilm(): CubeLut = buildProceduralLut("Warm Film", 17) { r, g, b ->
        val rOut = (sCurve(r) * 1.05f + 0.02f).coerceIn(0f, 1f)
        val gOut = (sCurve(g) * 1.00f + 0.01f).coerceIn(0f, 1f)
        val bOut = (sCurve(b) * 0.90f + 0.04f * (1f - b)).coerceIn(0f, 1f)
        Triple(rOut, gOut, bOut)
    }

    fun builtInNoirBw(): CubeLut = buildProceduralLut("Noir B&W", 17) { r, g, b ->
        val luma = (0.26f * r + 0.64f * g + 0.10f * b).coerceIn(0f, 1f)
        val contrast = sCurve(luma.pow(1.08f))
        Triple(contrast, contrast, contrast)
    }

    private fun buildProceduralLut(
        title: String,
        size: Int,
        transform: (Float, Float, Float) -> Triple<Float, Float, Float>
    ): CubeLut {
        val buf = ByteBuffer.allocateDirect(size * size * size * 4).order(ByteOrder.nativeOrder())
        val denom = (size - 1).toFloat()
        for (bi in 0 until size) {
            val b = bi / denom
            for (gi in 0 until size) {
                val g = gi / denom
                for (ri in 0 until size) {
                    val r = ri / denom
                    val (ro, go, bo) = transform(r, g, b)
                    buf.put(toUByte(ro))
                    buf.put(toUByte(go))
                    buf.put(toUByte(bo))
                    buf.put(255.toByte())
                }
            }
        }
        buf.position(0)
        return CubeLut(title = title, size = size, rgbaBuffer = buf)
    }

    private fun sCurve(x: Float): Float = x * x * (3f - 2f * x)

    private fun toUByte(v: Float): Byte =
        (v.coerceIn(0f, 1f) * 255f).roundToInt().toByte()
}
''',

    "app/src/main/java/com/pixelprocam/app/render/GlCameraSurfaceView.kt": r'''package com.pixelprocam.app.render

import android.content.Context
import android.graphics.SurfaceTexture
import android.opengl.GLES11Ext
import android.opengl.GLES30
import android.opengl.GLSurfaceView
import android.view.Surface
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.FloatBuffer
import javax.microedition.khronos.egl.EGLConfig
import javax.microedition.khronos.opengles.GL10

class GlCameraSurfaceView(
    context: Context,
    private val onSurfaceReady: (Surface) -> Unit
) : GLSurfaceView(context) {

    private val renderer: CameraGlRenderer
    private var lastUploadedLut: CubeLut? = null

    init {
        setEGLContextClientVersion(3)
        renderer = CameraGlRenderer(
            onFrameAvailable = { requestRender() },
            onSurfaceReady = onSurfaceReady
        )
        setRenderer(renderer)
        renderMode = RENDERMODE_WHEN_DIRTY
    }

    fun setOverlays(
        focusPeaking: Boolean,
        zebraStripes: Boolean,
        lut: CubeLut? = null,
        lutEnabled: Boolean = false,
        lutIntensity: Float = 1.0f
    ) {
        renderer.focusPeakingEnabled = focusPeaking
        renderer.zebraEnabled = zebraStripes
        renderer.lutEnabled = lutEnabled && lut != null
        renderer.lutIntensity = lutIntensity.coerceIn(0f, 1f)

        if (lut != null && lut !== lastUploadedLut) {
            lastUploadedLut = lut
            queueEvent {
                renderer.uploadLut(lut)
                requestRender()
            }
        } else {
            requestRender()
        }
    }

    fun releaseSurface() {
        queueEvent { renderer.release() }
    }
}

private class CameraGlRenderer(
    private val onFrameAvailable: () -> Unit,
    private val onSurfaceReady: (Surface) -> Unit
) : GLSurfaceView.Renderer {

    @Volatile var focusPeakingEnabled = false
    @Volatile var zebraEnabled = false
    @Volatile var lutEnabled = false
    @Volatile var lutIntensity = 1.0f

    private var program = 0
    private var cameraTextureId = 0
    private var lutTextureId = 0
    private var lutSize = 0
    private var lutDomainMin = floatArrayOf(0f, 0f, 0f)
    private var lutDomainMax = floatArrayOf(1f, 1f, 1f)
    private var pendingLut: CubeLut? = null

    private var surfaceTexture: SurfaceTexture? = null
    private var outputSurface: Surface? = null
    private val stMatrix = FloatArray(16)
    private var frameCounter = 0f

    private var uTextureLoc = 0
    private var uLutTexLoc = 0
    private var uTexMatrixLoc = 0
    private var uPeakingLoc = 0
    private var uZebraLoc = 0
    private var uTimeLoc = 0
    private var uTexelSizeLoc = 0
    private var uLutEnabledLoc = 0
    private var uLutSizeLoc = 0
    private var uLutIntensityLoc = 0
    private var uDomainMinLoc = 0
    private var uDomainMaxLoc = 0

    private val vertexData: FloatBuffer = ByteBuffer
        .allocateDirect(4 * 4 * 4)
        .order(ByteOrder.nativeOrder())
        .asFloatBuffer()
        .apply {
            put(
                floatArrayOf(
                    -1f, -1f, 0f, 0f,
                     1f, -1f, 1f, 0f,
                    -1f,  1f, 0f, 1f,
                     1f,  1f, 1f, 1f
                )
            )
            position(0)
        }

    override fun onSurfaceCreated(gl: GL10?, config: EGLConfig?) {
        program = createProgram(VERTEX_SHADER, FRAGMENT_SHADER)
        uTextureLoc = GLES30.glGetUniformLocation(program, "uTexture")
        uLutTexLoc = GLES30.glGetUniformLocation(program, "uLutTex")
        uTexMatrixLoc = GLES30.glGetUniformLocation(program, "uTexMatrix")
        uPeakingLoc = GLES30.glGetUniformLocation(program, "uPeaking")
        uZebraLoc = GLES30.glGetUniformLocation(program, "uZebra")
        uTimeLoc = GLES30.glGetUniformLocation(program, "uTime")
        uTexelSizeLoc = GLES30.glGetUniformLocation(program, "uTexelSize")
        uLutEnabledLoc = GLES30.glGetUniformLocation(program, "uLutEnabled")
        uLutSizeLoc = GLES30.glGetUniformLocation(program, "uLutSize")
        uLutIntensityLoc = GLES30.glGetUniformLocation(program, "uLutIntensity")
        uDomainMinLoc = GLES30.glGetUniformLocation(program, "uDomainMin")
        uDomainMaxLoc = GLES30.glGetUniformLocation(program, "uDomainMax")

        val textures = IntArray(2)
        GLES30.glGenTextures(2, textures, 0)
        cameraTextureId = textures[0]
        lutTextureId = textures[1]

        GLES30.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, cameraTextureId)
        GLES30.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES30.GL_TEXTURE_MIN_FILTER, GLES30.GL_LINEAR)
        GLES30.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES30.GL_TEXTURE_MAG_FILTER, GLES30.GL_LINEAR)
        GLES30.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES30.GL_TEXTURE_WRAP_S, GLES30.GL_CLAMP_TO_EDGE)
        GLES30.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES30.GL_TEXTURE_WRAP_T, GLES30.GL_CLAMP_TO_EDGE)

        GLES30.glBindTexture(GLES30.GL_TEXTURE_3D, lutTextureId)
        GLES30.glTexParameteri(GLES30.GL_TEXTURE_3D, GLES30.GL_TEXTURE_MIN_FILTER, GLES30.GL_LINEAR)
        GLES30.glTexParameteri(GLES30.GL_TEXTURE_3D, GLES30.GL_TEXTURE_MAG_FILTER, GLES30.GL_LINEAR)
        GLES30.glTexParameteri(GLES30.GL_TEXTURE_3D, GLES30.GL_TEXTURE_WRAP_S, GLES30.GL_CLAMP_TO_EDGE)
        GLES30.glTexParameteri(GLES30.GL_TEXTURE_3D, GLES30.GL_TEXTURE_WRAP_T, GLES30.GL_CLAMP_TO_EDGE)
        GLES30.glTexParameteri(GLES30.GL_TEXTURE_3D, GLES30.GL_TEXTURE_WRAP_R, GLES30.GL_CLAMP_TO_EDGE)

        pendingLut?.let {
            uploadLutInternal(it)
            pendingLut = null
        }

        val st = SurfaceTexture(cameraTextureId).apply {
            setDefaultBufferSize(1440, 1080)
            setOnFrameAvailableListener { onFrameAvailable() }
        }
        surfaceTexture = st
        val surf = Surface(st)
        outputSurface = surf
        onSurfaceReady(surf)
    }

    fun uploadLut(lut: CubeLut) {
        if (lutTextureId == 0) {
            pendingLut = lut
            return
        }
        uploadLutInternal(lut)
    }

    private fun uploadLutInternal(lut: CubeLut) {
        lut.rgbaBuffer.position(0)
        GLES30.glBindTexture(GLES30.GL_TEXTURE_3D, lutTextureId)
        GLES30.glPixelStorei(GLES30.GL_UNPACK_ALIGNMENT, 4)
        GLES30.glTexImage3D(
            GLES30.GL_TEXTURE_3D,
            0,
            GLES30.GL_RGBA8,
            lut.size,
            lut.size,
            lut.size,
            0,
            GLES30.GL_RGBA,
            GLES30.GL_UNSIGNED_BYTE,
            lut.rgbaBuffer
        )
        lutSize = lut.size
        lutDomainMin = lut.domainMin
        lutDomainMax = lut.domainMax
    }

    override fun onSurfaceChanged(gl: GL10?, width: Int, height: Int) {
        GLES30.glViewport(0, 0, width, height)
    }

    override fun onDrawFrame(gl: GL10?) {
        val st = surfaceTexture ?: return
        st.updateTexImage()
        st.getTransformMatrix(stMatrix)
        frameCounter += 0.15f

        GLES30.glClear(GLES30.GL_COLOR_BUFFER_BIT)
        GLES30.glUseProgram(program)

        GLES30.glActiveTexture(GLES30.GL_TEXTURE0)
        GLES30.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, cameraTextureId)
        GLES30.glUniform1i(uTextureLoc, 0)

        GLES30.glActiveTexture(GLES30.GL_TEXTURE1)
        GLES30.glBindTexture(GLES30.GL_TEXTURE_3D, lutTextureId)
        GLES30.glUniform1i(uLutTexLoc, 1)

        val applyLut = lutEnabled && lutSize >= 2
        GLES30.glUniformMatrix4fv(uTexMatrixLoc, 1, false, stMatrix, 0)
        GLES30.glUniform1i(uPeakingLoc, if (focusPeakingEnabled) 1 else 0)
        GLES30.glUniform1i(uZebraLoc, if (zebraEnabled) 1 else 0)
        GLES30.glUniform1f(uTimeLoc, frameCounter)
        GLES30.glUniform2f(uTexelSizeLoc, 1f / 1080f, 1f / 1440f)
        GLES30.glUniform1i(uLutEnabledLoc, if (applyLut) 1 else 0)
        GLES30.glUniform1f(uLutSizeLoc, lutSize.toFloat().coerceAtLeast(2f))
        GLES30.glUniform1f(uLutIntensityLoc, lutIntensity)
        GLES30.glUniform3fv(uDomainMinLoc, 1, lutDomainMin, 0)
        GLES30.glUniform3fv(uDomainMaxLoc, 1, lutDomainMax, 0)

        vertexData.position(0)
        GLES30.glEnableVertexAttribArray(0)
        GLES30.glVertexAttribPointer(0, 2, GLES30.GL_FLOAT, false, 16, vertexData)

        vertexData.position(2)
        GLES30.glEnableVertexAttribArray(1)
        GLES30.glVertexAttribPointer(1, 2, GLES30.GL_FLOAT, false, 16, vertexData)

        GLES30.glDrawArrays(GLES30.GL_TRIANGLE_STRIP, 0, 4)
    }

    fun release() {
        val textures = intArrayOf(cameraTextureId, lutTextureId).filter { it != 0 }.toIntArray()
        if (textures.isNotEmpty()) {
            GLES30.glDeleteTextures(textures.size, textures, 0)
        }
        cameraTextureId = 0
        lutTextureId = 0
        outputSurface?.release()
        surfaceTexture?.release()
        outputSurface = null
        surfaceTexture = null
    }

    private fun createProgram(vSrc: String, fSrc: String): Int {
        val vs = compileShader(GLES30.GL_VERTEX_SHADER, vSrc)
        val fs = compileShader(GLES30.GL_FRAGMENT_SHADER, fSrc)
        return GLES30.glCreateProgram().also { prog ->
            GLES30.glAttachShader(prog, vs)
            GLES30.glAttachShader(prog, fs)
            GLES30.glLinkProgram(prog)
        }
    }

    private fun compileShader(type: Int, src: String): Int {
        return GLES30.glCreateShader(type).also { shader ->
            GLES30.glShaderSource(shader, src)
            GLES30.glCompileShader(shader)
        }
    }

    companion object {
        private const val VERTEX_SHADER = """#version 300 es
            layout(location = 0) in vec2 aPos;
            layout(location = 1) in vec2 aTexCoord;
            uniform mat4 uTexMatrix;
            out vec2 vTexCoord;
            void main() {
                gl_Position = vec4(aPos, 0.0, 1.0);
                vTexCoord = (uTexMatrix * vec4(aTexCoord, 0.0, 1.0)).xy;
            }
        """

        private const val FRAGMENT_SHADER = """#version 300 es
            #extension GL_OES_EGL_image_external_essl3 : require
            precision mediump float;

            in vec2 vTexCoord;
            uniform samplerExternalOES uTexture;
            uniform mediump sampler3D uLutTex;
            uniform int uPeaking;
            uniform int uZebra;
            uniform float uTime;
            uniform vec2 uTexelSize;

            uniform int uLutEnabled;
            uniform float uLutSize;
            uniform float uLutIntensity;
            uniform vec3 uDomainMin;
            uniform vec3 uDomainMax;

            out vec4 fragColor;

            float luma(vec3 c) {
                return dot(c, vec3(0.299, 0.587, 0.114));
            }

            void main() {
                vec3 rawColor = texture(uTexture, vTexCoord).rgb;
                vec3 color = rawColor;

                if (uLutEnabled == 1) {
                    vec3 range = max(uDomainMax - uDomainMin, vec3(0.0001));
                    vec3 norm = clamp((rawColor - uDomainMin) / range, 0.0, 1.0);
                    vec3 lutCoord = (norm * (uLutSize - 1.0) + 0.5) / uLutSize;
                    vec3 graded = texture(uLutTex, lutCoord).rgb;
                    color = mix(rawColor, graded, uLutIntensity);
                }

                if (uZebra == 1 && luma(rawColor) > 0.95) {
                    float stripe = mod(gl_FragCoord.x + gl_FragCoord.y + uTime * 20.0, 16.0);
                    if (stripe < 6.0) {
                        color = vec3(1.0, 0.25, 0.2);
                    }
                }

                if (uPeaking == 1) {
                    vec2 t = uTexelSize;
                    float tl = luma(texture(uTexture, vTexCoord + vec2(-t.x,  t.y)).rgb);
                    float tc = luma(texture(uTexture, vTexCoord + vec2( 0.0,  t.y)).rgb);
                    float tr = luma(texture(uTexture, vTexCoord + vec2( t.x,  t.y)).rgb);
                    float ml = luma(texture(uTexture, vTexCoord + vec2(-t.x,  0.0)).rgb);
                    float mr = luma(texture(uTexture, vTexCoord + vec2( t.x,  0.0)).rgb);
                    float bl = luma(texture(uTexture, vTexCoord + vec2(-t.x, -t.y)).rgb);
                    float bc = luma(texture(uTexture, vTexCoord + vec2( 0.0, -t.y)).rgb);
                    float br = luma(texture(uTexture, vTexCoord + vec2( t.x, -t.y)).rgb);

                    float gx = -tl - 2.0 * ml - bl + tr + 2.0 * mr + br;
                    float gy = -tl - 2.0 * tc - tr + bl + 2.0 * bc + br;
                    float edge = sqrt(gx * gx + gy * gy);

                    if (edge > 0.35) {
                        color = mix(color, vec3(0.1, 1.0, 0.4), 0.85);
                    }
                }

                fragColor = vec4(color, 1.0);
            }
        """
    }
}
''',

    "app/src/main/java/com/pixelprocam/app/camera/PixelCameraEngine.kt": r'''package com.pixelprocam.app.camera

import android.annotation.SuppressLint
import android.content.ContentValues
import android.content.Context
import android.graphics.ImageFormat
import android.hardware.camera2.*
import android.hardware.camera2.params.DynamicRangeProfiles
import android.hardware.camera2.params.ExtensionSessionConfiguration
import android.hardware.camera2.params.OutputConfiguration
import android.hardware.camera2.params.RggbChannelVector
import android.hardware.camera2.params.SessionConfiguration
import android.media.ExifInterface
import android.media.Image
import android.media.ImageReader
import android.media.MediaRecorder
import android.os.Environment
import android.os.Handler
import android.os.HandlerThread
import android.provider.MediaStore
import android.util.Range
import android.util.Size
import android.view.Surface
import com.pixelprocam.app.processing.RawStackerNative
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
import kotlin.math.ln
import kotlin.math.pow

class PixelCameraEngine(
    private val context: Context,
    private val onCapabilitiesLoaded: (CameraCapabilities) -> Unit,
    private val onStatusMessage: (String) -> Unit
) {
    private val cameraManager = context.getSystemService(CameraManager::class.java)
    private val cameraExecutor = Executors.newSingleThreadExecutor()
    private val videoRecorder = PixelVideoRecorder(context)

    private var bgThread: HandlerThread? = null
    private var bgHandler: Handler? = null

    private var cameraId: String = "0"
    private lateinit var characteristics: CameraCharacteristics
    private var capabilities = CameraCapabilities()

    private var cameraDevice: CameraDevice? = null
    private var captureSession: CameraCaptureSession? = null
    private var extensionSession: CameraExtensionSession? = null
    private var activeExtensionMode: ExtensionMode = ExtensionMode.OFF

    private var previewSurface: Surface? = null
    private var videoRecordSurface: Surface? = null
    private var isRecordingSession = false

    private var jpegReader: ImageReader? = null
    private var rawReader: ImageReader? = null

    @Volatile private var currentState = CameraUiState()

    private val rawLock = Any()
    private val pendingRawImages = LinkedHashMap<Long, Image>()
    private val pendingRawResults = LinkedHashMap<Long, TotalCaptureResult>()

    private val burstTargetCount = 6
    @Volatile private var isBurstInProgress = false
    private val burstImages = mutableListOf<Image>()
    private var burstRefResult: TotalCaptureResult? = null

    @SuppressLint("MissingPermission")
    fun start(surface: Surface, initialState: CameraUiState) {
        stop()
        previewSurface = surface
        currentState = initialState
        activeExtensionMode = initialState.extensionMode

        bgThread = HandlerThread("PixelCameraBg").also { it.start() }
        bgHandler = Handler(bgThread!!.looper)

        cameraId = findPrimaryBackCamera()
        characteristics = cameraManager.getCameraCharacteristics(cameraId)
        capabilities = extractCapabilities(characteristics)
        onCapabilitiesLoaded(capabilities)

        setupImageReaders()

        cameraManager.openCamera(cameraId, object : CameraDevice.StateCallback() {
            override fun onOpened(device: CameraDevice) {
                cameraDevice = device
                if (activeExtensionMode != ExtensionMode.OFF) {
                    createExtensionSession(activeExtensionMode)
                } else {
                    createSession()
                }
            }

            override fun onDisconnected(device: CameraDevice) {
                device.close()
                cameraDevice = null
            }

            override fun onError(device: CameraDevice, error: Int) {
                device.close()
                cameraDevice = null
                onStatusMessage("Camera error: $error")
            }
        }, bgHandler)
    }

    fun updateSettings(state: CameraUiState) {
        currentState = state
        if (activeExtensionMode != ExtensionMode.OFF) {
            applyExtensionPreview()
        } else {
            applyRepeatingPreview()
        }
    }

    fun switchExtensionMode(mode: ExtensionMode) {
        if (mode == activeExtensionMode || isRecordingSession) return
        activeExtensionMode = mode

        bgHandler?.post {
            closeActiveSessions()
            if (mode == ExtensionMode.OFF) {
                createSession()
                onStatusMessage("Manual Pro Camera2 Ready")
            } else {
                createExtensionSession(mode)
            }
        }
    }

    fun capturePhoto() {
        when {
            activeExtensionMode != ExtensionMode.OFF -> captureExtensionPhoto()
            currentState.rawBurstStack && capabilities.supportsRaw -> captureRawBurstStack()
            else -> captureSinglePhoto()
        }
    }

    fun startVideoRecording() {
        val device = cameraDevice ?: return
        val preview = previewSurface ?: return
        if (isRecordingSession) return

        val state = currentState
        val useHlg10 = state.hlg10Enabled && capabilities.supportsHlg10
        val videoSize = pickBestVideoSize()

        bgHandler?.post {
            try {
                closeActiveSessions()
                activeExtensionMode = ExtensionMode.OFF

                val recSurface = videoRecorder.prepare(
                    videoSize = videoSize,
                    fps = state.videoFps.fps,
                    enableHlg10 = useHlg10,
                    useUnprocessedMic = state.unprocessedAudio
                )
                videoRecordSurface = recSurface

                val previewOut = OutputConfiguration(preview)
                val recordOut = OutputConfiguration(recSurface)

                if (useHlg10) {
                    recordOut.dynamicRangeProfile = DynamicRangeProfiles.HLG10
                    val profiles = characteristics.get(
                        CameraCharacteristics.REQUEST_AVAILABLE_DYNAMIC_RANGE_PROFILES
                    )
                    val constraints = profiles?.getProfileCaptureRequestConstraints(
                        DynamicRangeProfiles.HLG10
                    ) ?: emptySet()
                    previewOut.dynamicRangeProfile =
                        if (DynamicRangeProfiles.STANDARD in constraints) {
                            DynamicRangeProfiles.STANDARD
                        } else {
                            DynamicRangeProfiles.HLG10
                        }
                }

                val config = SessionConfiguration(
                    SessionConfiguration.SESSION_REGULAR,
                    listOf(previewOut, recordOut),
                    cameraExecutor,
                    object : CameraCaptureSession.StateCallback() {
                        override fun onConfigured(session: CameraCaptureSession) {
                            captureSession = session
                            isRecordingSession = true
                            applyRepeatingPreview()
                            try {
                                videoRecorder.start()
                                val tag = if (useHlg10) "HLG10 10-bit" else "SDR 8-bit"
                                val mic = if (state.unprocessedAudio && capabilities.supportsUnprocessedAudio) "RAW MIC" else "CAM MIC"
                                onStatusMessage("REC $tag ${state.videoFps.fps}fps | $mic")
                            } catch (e: Exception) {
                                isRecordingSession = false
                                videoRecorder.release()
                                onStatusMessage("Record start failed: ${e.message}")
                                createSession()
                            }
                        }

                        override fun onConfigureFailed(session: CameraCaptureSession) {
                            isRecordingSession = false
                            videoRecorder.release()
                            onStatusMessage("HLG10 session failed, reverting")
                            createSession()
                        }
                    }
                )
                device.createCaptureSession(config)
            } catch (e: Exception) {
                isRecordingSession = false
                videoRecorder.release()
                onStatusMessage("Video setup error: ${e.message}")
                createSession()
            }
        }
    }

    fun stopVideoRecording() {
        if (!isRecordingSession) return
        bgHandler?.post {
            isRecordingSession = false
            runCatching { captureSession?.stopRepeating() }
            runCatching { captureSession?.abortCaptures() }

            val saved = videoRecorder.stopAndFinalize()
            videoRecordSurface = null

            onStatusMessage(if (saved) "Saved MP4 to DCIM/PixelProCam" else "Clip too short (discarded)")
            createSession()
        }
    }

    fun stop() {
        if (isRecordingSession) {
            isRecordingSession = false
            videoRecorder.stopAndFinalize()
            videoRecordSurface = null
        }
        closeActiveSessions()
        runCatching { cameraDevice?.close() }
        runCatching { jpegReader?.close() }
        runCatching { rawReader?.close() }
        synchronized(rawLock) {
            isBurstInProgress = false
            pendingRawImages.values.forEach { it.close() }
            pendingRawImages.clear()
            pendingRawResults.clear()
            burstImages.forEach { it.close() }
            burstImages.clear()
            burstRefResult = null
        }
        cameraDevice = null
        jpegReader = null
        rawReader = null
        activeExtensionMode = ExtensionMode.OFF
        bgThread?.quitSafely()
        bgThread = null
        bgHandler = null
    }

    private fun closeActiveSessions() {
        runCatching { captureSession?.close() }
        runCatching { extensionSession?.close() }
        captureSession = null
        extensionSession = null
    }

    private fun setupImageReaders() {
        val map = characteristics.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP) ?: return

        val jpegSize = map.getOutputSizes(ImageFormat.JPEG)
            ?.maxByOrNull { it.width * it.height } ?: return
        jpegReader = ImageReader.newInstance(jpegSize.width, jpegSize.height, ImageFormat.JPEG, 3).apply {
            setOnImageAvailableListener({ reader ->
                val img = reader.acquireLatestImage() ?: return@setOnImageAvailableListener
                try {
                    val buf = img.planes[0].buffer
                    val bytes = ByteArray(buf.remaining())
                    buf.get(bytes)
                    saveJpegToMediaStore(bytes)
                } finally {
                    img.close()
                }
            }, bgHandler)
        }

        if (capabilities.supportsRaw) {
            val rawSize = map.getOutputSizes(ImageFormat.RAW_SENSOR)
                ?.maxByOrNull { it.width * it.height }
            if (rawSize != null) {
                rawReader = ImageReader.newInstance(
                    rawSize.width,
                    rawSize.height,
                    ImageFormat.RAW_SENSOR,
                    10
                ).apply {
                    setOnImageAvailableListener({ reader ->
                        val img = reader.acquireNextImage() ?: return@setOnImageAvailableListener
                        if (isBurstInProgress) {
                            handleBurstRawImage(img)
                        } else {
                            synchronized(rawLock) {
                                if (pendingRawImages.size >= 2) {
                                    val oldestKey = pendingRawImages.keys.first()
                                    pendingRawImages.remove(oldestKey)?.close()
                                }
                                pendingRawImages[img.timestamp] = img
                                tryFlushDngLocked(img.timestamp)
                            }
                        }
                    }, bgHandler)
                }
            }
        }
    }

    private fun createSession() {
        val device = cameraDevice ?: return
        val preview = previewSurface ?: return
        val outputs = mutableListOf(OutputConfiguration(preview))
        jpegReader?.surface?.let { outputs.add(OutputConfiguration(it)) }
        rawReader?.surface?.let { outputs.add(OutputConfiguration(it)) }

        val config = SessionConfiguration(
            SessionConfiguration.SESSION_REGULAR,
            outputs,
            cameraExecutor,
            object : CameraCaptureSession.StateCallback() {
                override fun onConfigured(session: CameraCaptureSession) {
                    captureSession = session
                    applyRepeatingPreview()
                }

                override fun onConfigureFailed(session: CameraCaptureSession) {
                    onStatusMessage("Camera session failed")
                }
            }
        )
        device.createCaptureSession(config)
    }

    private fun createExtensionSession(mode: ExtensionMode) {
        val device = cameraDevice ?: return
        val preview = previewSurface ?: return
        val jpegSurf = jpegReader?.surface ?: return

        val extType = when (mode) {
            ExtensionMode.NIGHT -> CameraExtensionCharacteristics.EXTENSION_NIGHT
            ExtensionMode.HDR -> CameraExtensionCharacteristics.EXTENSION_HDR
            ExtensionMode.OFF -> return
        }

        val outputs = listOf(
            OutputConfiguration(preview),
            OutputConfiguration(jpegSurf)
        )

        val config = ExtensionSessionConfiguration(
            extType,
            outputs,
            cameraExecutor,
            object : CameraExtensionSession.StateCallback() {
                override fun onConfigured(session: CameraExtensionSession) {
                    extensionSession = session
                    applyExtensionPreview()
                    onStatusMessage("Pixel ${mode.label} Extension Active")
                }

                override fun onConfigureFailed(session: CameraExtensionSession) {
                    activeExtensionMode = ExtensionMode.OFF
                    onStatusMessage("${mode.label} not supported, reverting to Pro")
                    createSession()
                }
            }
        )
        runCatching {
            device.createExtensionSession(config)
        }.onFailure {
            activeExtensionMode = ExtensionMode.OFF
            onStatusMessage("Extension error: ${it.message}")
            createSession()
        }
    }

    private fun applyRepeatingPreview() {
        val device = cameraDevice ?: return
        val session = captureSession ?: return
        val preview = previewSurface ?: return
        val state = currentState

        val template = if (isRecordingSession) {
            CameraDevice.TEMPLATE_RECORD
        } else {
            CameraDevice.TEMPLATE_PREVIEW
        }

        val builder = device.createCaptureRequest(template).apply {
            addTarget(preview)
            if (isRecordingSession) {
                videoRecordSurface?.let { addTarget(it) }
            }
            applyManualParams(this, state)
        }
        runCatching {
            session.setRepeatingRequest(builder.build(), null, bgHandler)
        }
    }

    private fun applyExtensionPreview() {
        val device = cameraDevice ?: return
        val extSession = extensionSession ?: return
        val preview = previewSurface ?: return

        val builder = device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
            addTarget(preview)
            val clampedZoom = currentState.zoomRatio.coerceIn(capabilities.minZoom, capabilities.maxZoom)
            set(CaptureRequest.CONTROL_ZOOM_RATIO, clampedZoom)
        }
        runCatching {
            extSession.setRepeatingRequest(
                builder.build(),
                cameraExecutor,
                object : CameraExtensionSession.ExtensionCaptureCallback() {}
            )
        }
    }

    private fun captureSinglePhoto() {
        val device = cameraDevice ?: return
        val session = captureSession ?: return
        val jpegSurf = jpegReader?.surface ?: return
        val state = currentState

        val captureBuilder = device.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE).apply {
            addTarget(jpegSurf)
            if (state.captureRaw && capabilities.supportsRaw) {
                rawReader?.surface?.let { addTarget(it) }
            }
            applyManualParams(this, state)
            set(CaptureRequest.JPEG_QUALITY, 98.toByte())
            set(CaptureRequest.JPEG_ORIENTATION, 90)
        }

        session.capture(captureBuilder.build(), object : CameraCaptureSession.CaptureCallback() {
            override fun onCaptureCompleted(
                session: CameraCaptureSession,
                request: CaptureRequest,
                result: TotalCaptureResult
            ) {
                if (state.captureRaw && capabilities.supportsRaw) {
                    val ts = result.get(CaptureResult.SENSOR_TIMESTAMP) ?: return
                    synchronized(rawLock) {
                        pendingRawResults[ts] = result
                        tryFlushDngLocked(ts)
                    }
                }
            }
        }, bgHandler)
    }

    private fun captureExtensionPhoto() {
        val device = cameraDevice ?: return
        val extSession = extensionSession ?: return
        val jpegSurf = jpegReader?.surface ?: return

        val builder = device.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE).apply {
            addTarget(jpegSurf)
            val clampedZoom = currentState.zoomRatio.coerceIn(capabilities.minZoom, capabilities.maxZoom)
            set(CaptureRequest.CONTROL_ZOOM_RATIO, clampedZoom)
            set(CaptureRequest.JPEG_QUALITY, 98.toByte())
            set(CaptureRequest.JPEG_ORIENTATION, 90)
        }

        extSession.capture(
            builder.build(),
            cameraExecutor,
            object : CameraExtensionSession.ExtensionCaptureCallback() {
                override fun onCaptureProcessProgressed(
                    session: CameraExtensionSession,
                    request: CaptureRequest,
                    progress: Int
                ) {
                    onStatusMessage("${activeExtensionMode.label} processing: $progress%")
                }

                override fun onCaptureProcessStarted(
                    session: CameraExtensionSession,
                    request: CaptureRequest
                ) {
                    onStatusMessage("${activeExtensionMode.label} capturing...")
                }

                override fun onCaptureFailed(
                    session: CameraExtensionSession,
                    request: CaptureRequest
                ) {
                    onStatusMessage("${activeExtensionMode.label} capture failed")
                }
            }
        )
    }

    private fun captureRawBurstStack() {
        val device = cameraDevice ?: return
        val session = captureSession ?: return
        val rawSurf = rawReader?.surface ?: return
        val jpegSurf = jpegReader?.surface ?: return
        val state = currentState

        synchronized(rawLock) {
            if (isBurstInProgress) return
            isBurstInProgress = true
            burstImages.forEach { it.close() }
            burstImages.clear()
            burstRefResult = null
        }

        onStatusMessage("Shooting $burstTargetCount-frame RAW+ burst...")

        val requests = (0 until burstTargetCount).map { index ->
            device.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE).apply {
                addTarget(rawSurf)
                if (index == 0) addTarget(jpegSurf)
                applyManualParams(this, state)
                set(CaptureRequest.JPEG_QUALITY, 96.toByte())
                set(CaptureRequest.JPEG_ORIENTATION, 90)
            }.build()
        }

        session.captureBurst(requests, object : CameraCaptureSession.CaptureCallback() {
            override fun onCaptureCompleted(
                session: CameraCaptureSession,
                request: CaptureRequest,
                result: TotalCaptureResult
            ) {
                synchronized(rawLock) {
                    if (burstRefResult == null) {
                        burstRefResult = result
                        tryFinalizeBurstLocked()
                    }
                }
            }
        }, bgHandler)
    }

    private fun handleBurstRawImage(image: Image) {
        synchronized(rawLock) {
            if (!isBurstInProgress) {
                image.close()
                return
            }
            burstImages.add(image)
            tryFinalizeBurstLocked()
        }
    }

    private fun tryFinalizeBurstLocked() {
        val refResult = burstRefResult ?: return
        if (burstImages.size < burstTargetCount) return

        val frames = burstImages.toList()
        burstImages.clear()
        burstRefResult = null
        isBurstInProgress = false

        onStatusMessage("Aligning & stacking $burstTargetCount RAW frames in C++...")

        cameraExecutor.execute {
            try {
                val first = frames.first()
                val width = first.width
                val height = first.height
                val rowStride = first.planes[0].rowStride

                val directBuffers = frames.map { it.planes[0].buffer }.toTypedArray()
                val stackedBuffer = ByteBuffer
                    .allocateDirect(width * height * 2)
                    .order(ByteOrder.LITTLE_ENDIAN)

                RawStackerNative.stackRawFrames(
                    frameBuffers = directBuffers,
                    width = width,
                    height = height,
                    rowStride = rowStride,
                    outputBuffer = stackedBuffer
                )
                stackedBuffer.rewind()

                saveStackedDngToMediaStore(stackedBuffer, Size(width, height), refResult)
                onStatusMessage("Saved Stacked RAW+ (6x DNG)")
            } catch (e: Exception) {
                onStatusMessage("RAW+ stack error: ${e.message}")
            } finally {
                frames.forEach { it.close() }
            }
        }
    }

    private fun applyManualParams(builder: CaptureRequest.Builder, state: CameraUiState) {
        builder.set(CaptureRequest.CONTROL_MODE, CameraMetadata.CONTROL_MODE_AUTO)

        val clampedZoom = state.zoomRatio.coerceIn(capabilities.minZoom, capabilities.maxZoom)
        builder.set(CaptureRequest.CONTROL_ZOOM_RATIO, clampedZoom)

        if (state.captureType == CaptureType.VIDEO) {
            val fps = state.videoFps.fps
            builder.set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, Range(fps, fps))
            builder.set(
                CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE,
                CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_PREVIEW_STABILIZATION
            )
        }

        val forceManualFor180Lock = state.captureType == CaptureType.VIDEO && state.shutterAngle180Lock

        if (state.mode == ShootMode.AUTO && !forceManualFor180Lock) {
            builder.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_ON)
            val clampedEv = state.evIndex.coerceIn(capabilities.minEv, capabilities.maxEv)
            builder.set(CaptureRequest.CONTROL_AE_EXPOSURE_COMPENSATION, clampedEv)
        } else {
            builder.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_OFF)
            val iso = state.iso.coerceIn(capabilities.minIso, capabilities.maxIso)
            val exp = state.effectiveShutterNs.coerceIn(
                capabilities.minExposureNs,
                capabilities.maxExposureNs
            )
            builder.set(CaptureRequest.SENSOR_SENSITIVITY, iso)
            builder.set(CaptureRequest.SENSOR_EXPOSURE_TIME, exp)
        }

        val focusDist = state.focusDistance
        if (focusDist == null || capabilities.minFocusDistance <= 0f || clampedZoom < 0.95f) {
            val afMode = if (state.captureType == CaptureType.VIDEO) {
                CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_VIDEO
            } else {
                CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_PICTURE
            }
            builder.set(CaptureRequest.CONTROL_AF_MODE, afMode)
        } else {
            builder.set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_OFF)
            builder.set(
                CaptureRequest.LENS_FOCUS_DISTANCE,
                focusDist.coerceIn(0f, capabilities.minFocusDistance)
            )
        }

        if (state.wbKelvin <= 0) {
            builder.set(CaptureRequest.CONTROL_AWB_MODE, CameraMetadata.CONTROL_AWB_MODE_AUTO)
        } else {
            builder.set(CaptureRequest.CONTROL_AWB_MODE, CameraMetadata.CONTROL_AWB_MODE_OFF)
            builder.set(
                CaptureRequest.COLOR_CORRECTION_MODE,
                CameraMetadata.COLOR_CORRECTION_MODE_TRANSFORM_MATRIX
            )
            builder.set(CaptureRequest.COLOR_CORRECTION_GAINS, kelvinToRggb(state.wbKelvin))
        }
    }

    private fun tryFlushDngLocked(timestamp: Long) {
        val img = pendingRawImages[timestamp] ?: return
        val res = pendingRawResults[timestamp] ?: return
        pendingRawImages.remove(timestamp)
        pendingRawResults.remove(timestamp)

        try {
            saveDngToMediaStore(img, res)
            onStatusMessage("Saved RAW (DNG) + JPG")
        } catch (e: Exception) {
            onStatusMessage("DNG save error: ${e.message}")
        } finally {
            img.close()
        }
    }

    private fun saveJpegToMediaStore(bytes: ByteArray) {
        val stamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
        val values = ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, "PPRO_$stamp.jpg")
            put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
            put(MediaStore.Images.Media.RELATIVE_PATH, "${Environment.DIRECTORY_DCIM}/PixelProCam")
        }
        val uri = context.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values) ?: return
        context.contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
        if (!currentState.captureRaw || activeExtensionMode != ExtensionMode.OFF) {
            onStatusMessage("Saved JPG")
        }
    }

    private fun saveDngToMediaStore(image: Image, result: TotalCaptureResult) {
        val stamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
        val values = ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, "PPRO_$stamp.dng")
            put(MediaStore.Images.Media.MIME_TYPE, "image/x-adobe-dng")
            put(MediaStore.Images.Media.RELATIVE_PATH, "${Environment.DIRECTORY_DCIM}/PixelProCam")
        }
        val uri = context.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values) ?: return
        context.contentResolver.openOutputStream(uri)?.use { out ->
            DngCreator(characteristics, result).use { creator ->
                creator.setOrientation(ExifInterface.ORIENTATION_ROTATE_90)
                creator.writeImage(out, image)
            }
        }
    }

    private fun saveStackedDngToMediaStore(
        rawBuffer: ByteBuffer,
        size: Size,
        result: TotalCaptureResult
    ) {
        val stamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
        val values = ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, "PPRO_STACK6_$stamp.dng")
            put(MediaStore.Images.Media.MIME_TYPE, "image/x-adobe-dng")
            put(MediaStore.Images.Media.RELATIVE_PATH, "${Environment.DIRECTORY_DCIM}/PixelProCam")
        }
        val uri = context.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values) ?: return
        context.contentResolver.openOutputStream(uri)?.use { out ->
            DngCreator(characteristics, result).use { creator ->
                creator.setOrientation(ExifInterface.ORIENTATION_ROTATE_90)
                creator.writeByteBuffer(out, size, rawBuffer, 0L)
            }
        }
    }

    private fun pickBestVideoSize(): Size {
        val map = characteristics.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
        val sizes = map?.getOutputSizes(MediaRecorder::class.java)?.toList().orEmpty()
        return sizes.firstOrNull { it.width == 3840 && it.height == 2160 }
            ?: sizes.firstOrNull { it.width == 1920 && it.height == 1080 }
            ?: Size(1920, 1080)
    }

    private fun findPrimaryBackCamera(): String {
        for (id in cameraManager.cameraIdList) {
            val c = cameraManager.getCameraCharacteristics(id)
            if (c.get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK) {
                return id
            }
        }
        return cameraManager.cameraIdList.first()
    }

    private fun extractCapabilities(c: CameraCharacteristics): CameraCapabilities {
        val isoRange = c.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE)
        val expRange = c.get(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE)
        val zoomRange = c.get(CameraCharacteristics.CONTROL_ZOOM_RATIO_RANGE)
        val evRange = c.get(CameraCharacteristics.CONTROL_AE_COMPENSATION_RANGE)
        val evStep = c.get(CameraCharacteristics.CONTROL_AE_COMPENSATION_STEP)?.toFloat() ?: 0.1667f
        val minFocus = c.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE) ?: 0f
        val caps = c.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES)?.toSet() ?: emptySet()
        val dynProfiles = c.get(CameraCharacteristics.REQUEST_AVAILABLE_DYNAMIC_RANGE_PROFILES)
            ?.supportedProfiles ?: emptySet()
        val extSupported = runCatching {
            cameraManager.getCameraExtensionCharacteristics(cameraId).supportedExtensions
        }.getOrDefault(emptyList())

        return CameraCapabilities(
            minIso = isoRange?.lower ?: 50,
            maxIso = isoRange?.upper ?: 6400,
            minExposureNs = expRange?.lower ?: 100_000L,
            maxExposureNs = expRange?.upper ?: 4_000_000_000L,
            minFocusDistance = minFocus,
            minZoom = zoomRange?.lower ?: 1f,
            maxZoom = zoomRange?.upper ?: 8f,
            minEv = evRange?.lower ?: -12,
            maxEv = evRange?.upper ?: 12,
            evStep = evStep,
            supportsRaw = CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_RAW in caps,
            supportsHlg10 = DynamicRangeProfiles.HLG10 in dynProfiles,
            supportsUnprocessedAudio = videoRecorder.supportsUnprocessedAudio,
            supportsNightExtension = CameraExtensionCharacteristics.EXTENSION_NIGHT in extSupported,
            supportsHdrExtension = CameraExtensionCharacteristics.EXTENSION_HDR in extSupported
        )
    }

    private fun kelvinToRggb(kelvin: Int): RggbChannelVector {
        val temp = kelvin / 100.0
        val r = if (temp <= 66.0) 255.0 else 329.698727446 * (temp - 60.0).pow(-0.1332047592)
        val g = if (temp <= 66.0) {
            99.4708025861 * ln(temp) - 161.1195681661
        } else {
            288.1221695283 * (temp - 60.0).pow(-0.0755148492)
        }
        val b = when {
            temp >= 66.0 -> 255.0
            temp <= 19.0 -> 0.0
            else -> 138.5177312231 * ln(temp - 10.0) - 305.0447927307
        }
        val rC = r.coerceIn(1.0, 255.0)
        val gC = g.coerceIn(1.0, 255.0)
        val bC = b.coerceIn(1.0, 255.0)
        val rGain = (gC / rC).toFloat().coerceIn(0.6f, 3.5f)
        val bGain = (gC / bC).toFloat().coerceIn(0.6f, 3.5f)
        return RggbChannelVector(rGain, 1.0f, 1.0f, bGain)
    }
}
''',

    "app/src/main/java/com/pixelprocam/app/ui/ProCameraHud.kt": r'''package com.pixelprocam.app.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import com.pixelprocam.app.camera.*
import com.pixelprocam.app.render.CubeLut
import com.pixelprocam.app.render.GlCameraSurfaceView
import kotlinx.coroutines.delay
import kotlin.math.abs

private val AccentAmber = Color(0xFFFFB300)
private val HudSurface = Color(0xCC121212)

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun ProCameraScreen(
    state: CameraUiState,
    capabilities: CameraCapabilities,
    activeLut: CubeLut?,
    onSurfaceReady: (android.view.Surface) -> Unit,
    onStateChange: (CameraUiState) -> Unit,
    onSavePreset: (ShootMode) -> Unit,
    onLoadPreset: (ShootMode) -> Unit,
    onShutterClick: () -> Unit,
    onToggleRecording: () -> Unit,
    onExtensionChange: (ExtensionMode) -> Unit,
    onCycleLut: () -> Unit,
    onImportCubeLut: () -> Unit
) {
    val isUltrawide = state.zoomRatio < 0.95f
    val isVideo = state.captureType == CaptureType.VIDEO
    val shutterLocked180 = isVideo && state.shutterAngle180Lock

    var recSeconds by remember { mutableIntStateOf(0) }
    LaunchedEffect(state.isRecording) {
        if (state.isRecording) {
            recSeconds = 0
            while (true) {
                delay(1000L)
                recSeconds++
            }
        } else {
            recSeconds = 0
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black)
            .statusBarsPadding()
            .navigationBarsPadding()
    ) {
        // TOP BAR
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 8.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                ShootMode.entries.forEach { mode ->
                    val selected = state.mode == mode
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(6.dp))
                            .background(if (selected) AccentAmber else Color(0xFF1F1F1F))
                            .combinedClickable(
                                onClick = {
                                    if (mode == ShootMode.C1 || mode == ShootMode.C2) {
                                        onLoadPreset(mode)
                                    } else {
                                        onStateChange(state.copy(mode = mode))
                                    }
                                },
                                onLongClick = {
                                    if (mode == ShootMode.C1 || mode == ShootMode.C2) {
                                        onSavePreset(mode)
                                    }
                                }
                            )
                            .padding(horizontal = 8.dp, vertical = 6.dp)
                    ) {
                        Text(
                            text = mode.name,
                            color = if (selected) Color.Black else Color.White,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Bold
                        )
                    }
                }
            }

            Spacer(Modifier.width(8.dp))

            Row(
                modifier = Modifier.horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(5.dp)
            ) {
                if (isVideo) {
                    ToggleChip("HLG10", state.hlg10Enabled && capabilities.supportsHlg10) {
                        if (!state.isRecording && capabilities.supportsHlg10) {
                            onStateChange(state.copy(hlg10Enabled = !state.hlg10Enabled))
                        }
                    }
                    ToggleChip("180", state.shutterAngle180Lock) {
                        onStateChange(
                            state.copy(
                                shutterAngle180Lock = !state.shutterAngle180Lock,
                                shutterNs = state.videoFps.shutter180Ns
                            )
                        )
                    }
                    ToggleChip("${state.videoFps.fps}p", true) {
                        if (!state.isRecording) {
                            val entries = VideoFps.entries
                            val next = entries[(entries.indexOf(state.videoFps) + 1) % entries.size]
                            onStateChange(
                                state.copy(
                                    videoFps = next,
                                    shutterNs = if (state.shutterAngle180Lock) next.shutter180Ns else state.shutterNs
                                )
                            )
                        }
                    }
                    ToggleChip("MIC", state.unprocessedAudio && capabilities.supportsUnprocessedAudio) {
                        if (!state.isRecording) {
                            onStateChange(state.copy(unprocessedAudio = !state.unprocessedAudio))
                        }
                    }
                } else {
                    ToggleChip(
                        text = if (state.rawBurstStack) "RAW+" else "RAW",
                        active = (state.captureRaw || state.rawBurstStack) && capabilities.supportsRaw && state.extensionMode == ExtensionMode.OFF
                    ) {
                        if (state.extensionMode == ExtensionMode.OFF) {
                            val next = when {
                                state.captureRaw && !state.rawBurstStack ->
                                    state.copy(captureRaw = true, rawBurstStack = true, statusBanner = "RAW+ 6-Frame Stack Ready")
                                state.rawBurstStack ->
                                    state.copy(captureRaw = false, rawBurstStack = false, statusBanner = "JPG Only")
                                else ->
                                    state.copy(captureRaw = true, rawBurstStack = false, statusBanner = "RAW (1x) + JPG Ready")
                            }
                            onStateChange(next)
                        }
                    }
                    ToggleChip(
                        text = state.extensionMode.label,
                        active = state.extensionMode != ExtensionMode.OFF
                    ) {
                        val available = buildList {
                            add(ExtensionMode.OFF)
                            if (capabilities.supportsNightExtension) add(ExtensionMode.NIGHT)
                            if (capabilities.supportsHdrExtension) add(ExtensionMode.HDR)
                        }
                        val next = available[(available.indexOf(state.extensionMode) + 1) % available.size]
                        onExtensionChange(next)
                    }
                }

                // Tap to cycle LUTs, long-press to import .cube file
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .background(if (state.lutEnabled) Color(0xFF3A2810) else Color(0xFF1F1F1F))
                        .border(
                            1.dp,
                            if (state.lutEnabled) AccentAmber else Color.Transparent,
                            RoundedCornerShape(6.dp)
                        )
                        .combinedClickable(
                            onClick = onCycleLut,
                            onLongClick = onImportCubeLut
                        )
                        .padding(horizontal = 8.dp, vertical = 6.dp)
                ) {
                    Text(
                        text = "LUT",
                        color = if (state.lutEnabled) AccentAmber else Color.LightGray,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.SemiBold
                    )
                }

                ToggleChip("PEAK", state.focusPeaking) {
                    onStateChange(state.copy(focusPeaking = !state.focusPeaking))
                }
                ToggleChip("ZEB", state.zebraStripes) {
                    onStateChange(state.copy(zebraStripes = !state.zebraStripes))
                }
                ToggleChip("3x3", state.showGrid) {
                    onStateChange(state.copy(showGrid = !state.showGrid))
                }
            }
        }

        // VIEWFINDER + ROTARY DIAL
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .weight(1f),
            contentAlignment = Alignment.Center
        ) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .aspectRatio(3f / 4f)
            ) {
                AndroidView(
                    modifier = Modifier.fillMaxSize(),
                    factory = { ctx -> GlCameraSurfaceView(ctx, onSurfaceReady) },
                    update = { view ->
                        view.setOverlays(
                            focusPeaking = state.focusPeaking,
                            zebraStripes = state.zebraStripes,
                            lut = activeLut,
                            lutEnabled = state.lutEnabled,
                            lutIntensity = state.lutIntensity
                        )
                    }
                )

                if (state.showGrid) {
                    RuleOfThirdsGrid(Modifier.fillMaxSize())
                }

                val shutterDisplay = CameraStops.formatShutter(state.effectiveShutterNs)
                Text(
                    text = "${state.statusBanner} | ISO ${state.iso} $shutterDisplay ${CameraStops.formatWb(state.wbKelvin)}",
                    color = Color.White,
                    fontFamily = FontFamily.Monospace,
                    fontSize = 10.sp,
                    modifier = Modifier
                        .align(Alignment.TopStart)
                        .padding(10.dp)
                        .clip(RoundedCornerShape(4.dp))
                        .background(HudSurface)
                        .padding(horizontal = 8.dp, vertical = 4.dp)
                )

                if (state.isRecording) {
                    val mm = recSeconds / 60
                    val ss = recSeconds % 60
                    Text(
                        text = "REC %02d:%02d".format(mm, ss),
                        color = Color.White,
                        fontFamily = FontFamily.Monospace,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier
                            .align(Alignment.TopEnd)
                            .padding(10.dp)
                            .clip(RoundedCornerShape(4.dp))
                            .background(Color(0xFFD32F2F))
                            .padding(horizontal = 8.dp, vertical = 4.dp)
                    )
                }

                if (state.lutEnabled && activeLut != null) {
                    val pct = (state.lutIntensity * 100).toInt()
                    Text(
                        text = "LUT: ${state.lutName} ($pct%)",
                        color = AccentAmber,
                        fontFamily = FontFamily.Monospace,
                        fontSize = 11.sp,
                        modifier = Modifier
                            .align(Alignment.BottomStart)
                            .padding(10.dp)
                            .clip(RoundedCornerShape(4.dp))
                            .background(HudSurface)
                            .clickable {
                                val next = when {
                                    state.lutIntensity > 0.8f -> 0.75f
                                    state.lutIntensity > 0.6f -> 0.50f
                                    state.lutIntensity > 0.3f -> 0.25f
                                    else -> 1.0f
                                }
                                onStateChange(state.copy(lutIntensity = next))
                            }
                            .padding(horizontal = 8.dp, vertical = 4.dp)
                    )
                }

                val dialBinding = rememberDialBinding(state, capabilities, onStateChange)
                RotaryThumbDial(
                    label = state.activeDial.shortLabel,
                    valueText = dialBinding.currentLabel,
                    currentIndex = dialBinding.currentIndex,
                    itemCount = dialBinding.count,
                    onIndexChange = dialBinding.onSelectIndex,
                    modifier = Modifier
                        .align(Alignment.CenterEnd)
                        .padding(end = 10.dp)
                )
            }
        }

        // PARAMETER PILLS
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 6.dp),
            horizontalArrangement = Arrangement.SpaceEvenly
        ) {
            ParamPill(
                title = "ISO",
                value = if (state.mode == ShootMode.AUTO && !shutterLocked180) "AUTO" else "${state.iso}",
                active = state.activeDial == DialParam.ISO,
                onClick = { onStateChange(state.copy(activeDial = DialParam.ISO)) }
            )
            ParamPill(
                title = if (shutterLocked180) "180" else "S",
                value = if (state.mode == ShootMode.AUTO && !shutterLocked180) "AUTO" else CameraStops.formatShutter(state.effectiveShutterNs),
                active = state.activeDial == DialParam.SHUTTER && !shutterLocked180,
                enabled = !shutterLocked180,
                onClick = { onStateChange(state.copy(activeDial = DialParam.SHUTTER)) }
            )
            ParamPill(
                title = "MF",
                value = if (isUltrawide) "FIXED" else CameraStops.formatFocus(state.focusDistance),
                active = state.activeDial == DialParam.FOCUS,
                enabled = !isUltrawide,
                onClick = { onStateChange(state.copy(activeDial = DialParam.FOCUS)) }
            )
            ParamPill(
                title = "WB",
                value = CameraStops.formatWb(state.wbKelvin),
                active = state.activeDial == DialParam.WB,
                onClick = { onStateChange(state.copy(activeDial = DialParam.WB)) }
            )
            ParamPill(
                title = "EV",
                value = "%+.1f".format(state.evIndex * capabilities.evStep),
                active = state.activeDial == DialParam.EV,
                onClick = { onStateChange(state.copy(activeDial = DialParam.EV)) }
            )
        }

        // BOTTOM DECK
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 12.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                val lenses = listOf(
                    "0.7x" to capabilities.minZoom.coerceAtLeast(0.67f),
                    "1x" to 1.0f,
                    "2x" to 2.0f
                )
                lenses.forEach { (label, ratio) ->
                    val selected = abs(state.zoomRatio - ratio) < 0.15f
                    Box(
                        modifier = Modifier
                            .size(38.dp)
                            .clip(CircleShape)
                            .background(if (selected) AccentAmber else Color(0xFF222222))
                            .clickable { onStateChange(state.copy(zoomRatio = ratio)) },
                        contentAlignment = Alignment.Center
                    ) {
                        Text(
                            text = label,
                            color = if (selected) Color.Black else Color.White,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Bold
                        )
                    }
                }
            }

            Box(
                modifier = Modifier
                    .size(72.dp)
                    .clip(CircleShape)
                    .border(3.dp, Color.White, CircleShape)
                    .padding(6.dp)
                    .clickable {
                        if (isVideo) onToggleRecording() else onShutterClick()
                    },
                contentAlignment = Alignment.Center
            ) {
                if (isVideo) {
                    Box(
                        modifier = Modifier
                            .size(if (state.isRecording) 26.dp else 56.dp)
                            .clip(if (state.isRecording) RoundedCornerShape(6.dp) else CircleShape)
                            .background(Color(0xFFE53935))
                    )
                } else {
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .clip(CircleShape)
                            .background(if (state.isCapturing) AccentAmber else Color.White)
                    )
                }
            }

            ToggleChip(
                text = if (isVideo) "VIDEO" else "PHOTO",
                active = isVideo
            ) {
                if (!state.isRecording) {
                    val nextType = if (isVideo) CaptureType.PHOTO else CaptureType.VIDEO
                    val nextDial = if (nextType == CaptureType.VIDEO && state.shutterAngle180Lock && state.activeDial == DialParam.SHUTTER) {
                        DialParam.ISO
                    } else {
                        state.activeDial
                    }
                    onStateChange(
                        state.copy(
                            captureType = nextType,
                            activeDial = nextDial,
                            statusBanner = if (nextType == CaptureType.VIDEO) "4K HLG10 Video Ready" else "RAW + JPG Ready"
                        )
                    )
                }
            }
        }
    }
}

private data class DialBinding(
    val currentLabel: String,
    val currentIndex: Int,
    val count: Int,
    val onSelectIndex: (Int) -> Unit
)

@Composable
private fun rememberDialBinding(
    state: CameraUiState,
    caps: CameraCapabilities,
    onStateChange: (CameraUiState) -> Unit
): DialBinding {
    return when (state.activeDial) {
        DialParam.ISO -> {
            val isos = CameraStops.standardIsos.filter { it in caps.minIso..caps.maxIso }
                .ifEmpty { listOf(caps.minIso, caps.maxIso) }
            val idx = isos.indexOfFirst { it >= state.iso }.coerceAtLeast(0)
            DialBinding("${isos[idx]}", idx, isos.size) { newIdx ->
                onStateChange(state.copy(iso = isos[newIdx], mode = if (state.mode == ShootMode.AUTO) ShootMode.M else state.mode))
            }
        }
        DialParam.SHUTTER -> {
            val shutters = CameraStops.standardShuttersNs.filter { it in caps.minExposureNs..caps.maxExposureNs }
                .ifEmpty { listOf(16_666_666L) }
            val idx = shutters.indexOfFirst { it >= state.shutterNs }.coerceAtLeast(0)
            DialBinding(CameraStops.formatShutter(shutters[idx]), idx, shutters.size) { newIdx ->
                onStateChange(state.copy(shutterNs = shutters[newIdx], mode = if (state.mode == ShootMode.AUTO) ShootMode.M else state.mode))
            }
        }
        DialParam.FOCUS -> {
            val steps = 21
            val idx = if (state.focusDistance == null) {
                0
            } else {
                val frac = (state.focusDistance / caps.minFocusDistance.coerceAtLeast(0.1f)).coerceIn(0f, 1f)
                (1 + (frac * 19f).toInt()).coerceIn(1, 20)
            }
            DialBinding(CameraStops.formatFocus(state.focusDistance), idx, steps) { newIdx ->
                val dist = if (newIdx == 0) null else ((newIdx - 1) / 19f) * caps.minFocusDistance
                onStateChange(state.copy(focusDistance = dist))
            }
        }
        DialParam.WB -> {
            val kelvins = CameraStops.standardKelvins
            val idx = kelvins.indexOfFirst { it >= state.wbKelvin }.coerceAtLeast(0)
            DialBinding(CameraStops.formatWb(kelvins[idx]), idx, kelvins.size) { newIdx ->
                onStateChange(state.copy(wbKelvin = kelvins[newIdx]))
            }
        }
        DialParam.EV -> {
            val evs = (caps.minEv..caps.maxEv).toList()
            val idx = (state.evIndex - caps.minEv).coerceIn(0, evs.lastIndex)
            DialBinding("%+.1f".format(evs[idx] * caps.evStep), idx, evs.size) { newIdx ->
                onStateChange(state.copy(evIndex = evs[newIdx], mode = ShootMode.AUTO))
            }
        }
    }
}

@Composable
private fun RotaryThumbDial(
    label: String,
    valueText: String,
    currentIndex: Int,
    itemCount: Int,
    onIndexChange: (Int) -> Unit,
    modifier: Modifier = Modifier
) {
    val haptic = LocalHapticFeedback.current
    val latestIdx by rememberUpdatedState(currentIndex)
    val latestCount by rememberUpdatedState(itemCount)
    val latestOnChange by rememberUpdatedState(onIndexChange)
    var dragAccum by remember { mutableFloatStateOf(0f) }

    Column(
        modifier = modifier
            .width(64.dp)
            .height(220.dp)
            .clip(RoundedCornerShape(14.dp))
            .background(HudSurface)
            .border(1.dp, Color(0x44FFFFFF), RoundedCornerShape(14.dp))
            .pointerInput(Unit) {
                detectVerticalDragGestures(
                    onDragEnd = { dragAccum = 0f },
                    onVerticalDrag = { _, dragAmount ->
                        dragAccum -= dragAmount
                        val stepPx = 28f
                        while (abs(dragAccum) >= stepPx) {
                            val delta = if (dragAccum > 0f) 1 else -1
                            dragAccum -= delta * stepPx
                            val next = (latestIdx + delta).coerceIn(0, (latestCount - 1).coerceAtLeast(0))
                            if (next != latestIdx) {
                                haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                latestOnChange(next)
                            }
                        }
                    }
                )
            }
            .padding(vertical = 8.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.SpaceBetween
    ) {
        Text(label, color = AccentAmber, fontSize = 11.sp, fontWeight = FontWeight.Bold)

        Canvas(modifier = Modifier.fillMaxWidth().weight(1f).padding(vertical = 6.dp)) {
            val midY = size.height / 2f
            val tickSpacing = 14.dp.toPx()
            for (offset in -5..5) {
                val y = midY + offset * tickSpacing
                val isCenter = offset == 0
                val lineW = if (isCenter) size.width * 0.7f else size.width * 0.35f
                drawLine(
                    color = if (isCenter) AccentAmber else Color(0x88FFFFFF),
                    start = Offset((size.width - lineW) / 2f, y),
                    end = Offset((size.width + lineW) / 2f, y),
                    strokeWidth = if (isCenter) 3.dp.toPx() else 1.5.dp.toPx()
                )
            }
        }

        Text(
            text = valueText,
            color = Color.White,
            fontFamily = FontFamily.Monospace,
            fontSize = 11.sp,
            fontWeight = FontWeight.Bold
        )
    }
}

@Composable
private fun ParamPill(
    title: String,
    value: String,
    active: Boolean,
    enabled: Boolean = true,
    onClick: () -> Unit
) {
    Column(
        modifier = Modifier
            .width(64.dp)
            .clip(RoundedCornerShape(8.dp))
            .background(if (active) Color(0xFF2B2410) else Color(0xFF181818))
            .border(
                width = 1.dp,
                color = if (active) AccentAmber else Color(0xFF2E2E2E),
                shape = RoundedCornerShape(8.dp)
            )
            .clickable(enabled = enabled, onClick = onClick)
            .padding(vertical = 6.dp),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Text(
            text = title,
            color = if (!enabled) Color.DarkGray else if (active) AccentAmber else Color.Gray,
            fontSize = 10.sp,
            fontWeight = FontWeight.Bold
        )
        Text(
            text = value,
            color = if (!enabled) Color.DarkGray else Color.White,
            fontFamily = FontFamily.Monospace,
            fontSize = 11.sp
        )
    }
}

@Composable
private fun ToggleChip(text: String, active: Boolean, onClick: () -> Unit) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(6.dp))
            .background(if (active) Color(0xFF1E3A2A) else Color(0xFF1F1F1F))
            .border(1.dp, if (active) Color(0xFF2CE67A) else Color.Transparent, RoundedCornerShape(6.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 8.dp, vertical = 6.dp)
    ) {
        Text(
            text = text,
            color = if (active) Color(0xFF2CE67A) else Color.LightGray,
            fontSize = 11.sp,
            fontWeight = FontWeight.SemiBold
        )
    }
}

@Composable
private fun RuleOfThirdsGrid(modifier: Modifier = Modifier) {
    Canvas(modifier = modifier) {
        val stroke = 1.dp.toPx()
        val gridColor = Color(0x44FFFFFF)
        val w = size.width
        val h = size.height
        drawLine(gridColor, Offset(w / 3f, 0f), Offset(w / 3f, h), stroke)
        drawLine(gridColor, Offset(2f * w / 3f, 0f), Offset(2f * w / 3f, h), stroke)
        drawLine(gridColor, Offset(0f, h / 3f), Offset(w, h / 3f), stroke)
        drawLine(gridColor, Offset(0f, 2f * h / 3f), Offset(w, 2f * h / 3f), stroke)
    }
}
''',

    "app/src/main/java/com/pixelprocam/app/MainActivity.kt": r'''package com.pixelprocam.app

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import android.view.Surface
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.core.content.ContextCompat
import com.pixelprocam.app.camera.*
import com.pixelprocam.app.render.CubeLut
import com.pixelprocam.app.render.CubeLutLoader
import com.pixelprocam.app.ui.ProCameraScreen

class MainActivity : ComponentActivity() {

    private lateinit var engine: PixelCameraEngine
    private lateinit var presetStore: PresetStore
    private var activeSurface: Surface? = null
    private var latestState: CameraUiState = CameraUiState()

    private val requiredPermissions = arrayOf(
        Manifest.permission.CAMERA,
        Manifest.permission.RECORD_AUDIO
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        presetStore = PresetStore(this)

        setContent {
            var hasPermissions by remember {
                mutableStateOf(allPermissionsGranted())
            }
            var uiState by remember { mutableStateOf(CameraUiState()) }
            var capabilities by remember { mutableStateOf(CameraCapabilities()) }

            val builtInLuts = remember {
                listOf(
                    CubeLutLoader.builtInWarmFilm(),
                    CubeLutLoader.builtInNoirBw()
                )
            }
            var customLuts by remember { mutableStateOf<List<CubeLut>>(emptyList()) }
            val allLuts = remember(builtInLuts, customLuts) { builtInLuts + customLuts }
            var lutIndex by remember { mutableIntStateOf(-1) }

            DisposableEffect(Unit) {
                engine = PixelCameraEngine(
                    context = this@MainActivity,
                    onCapabilitiesLoaded = { caps ->
                        runOnUiThread { capabilities = caps }
                    },
                    onStatusMessage = { msg ->
                        runOnUiThread {
                            uiState = uiState.copy(isCapturing = false, statusBanner = msg)
                            latestState = uiState
                        }
                    }
                )
                onDispose { engine.stop() }
            }

            val permLauncher = rememberLauncherForActivityResult(
                ActivityResultContracts.RequestMultiplePermissions()
            ) { results ->
                hasPermissions = results.values.all { it }
            }

            val lutPickerLauncher = rememberLauncherForActivityResult(
                ActivityResultContracts.OpenDocument()
            ) { uri ->
                if (uri == null) return@rememberLauncherForActivityResult
                CubeLutLoader.loadFromUri(this@MainActivity, uri)
                    .onSuccess { loaded ->
                        customLuts = customLuts + loaded
                        lutIndex = builtInLuts.size + customLuts.lastIndex
                        uiState = uiState.copy(
                            lutEnabled = true,
                            lutName = loaded.title,
                            statusBanner = "Loaded ${loaded.size}x3 LUT: ${loaded.title}"
                        )
                        latestState = uiState
                    }
                    .onFailure { err ->
                        Toast.makeText(
                            this@MainActivity,
                            err.message ?: "LUT load failed",
                            Toast.LENGTH_LONG
                        ).show()
                    }
            }

            LaunchedEffect(hasPermissions) {
                if (!hasPermissions) permLauncher.launch(requiredPermissions)
            }

            MaterialTheme(colorScheme = darkColorScheme()) {
                if (!hasPermissions) {
                    Box(
                        modifier = Modifier.fillMaxSize().background(Color.Black),
                        contentAlignment = Alignment.Center
                    ) {
                        Button(onClick = { permLauncher.launch(requiredPermissions) }) {
                            Text("Grant Camera & Mic Permissions")
                        }
                    }
                } else {
                    ProCameraScreen(
                        state = uiState,
                        capabilities = capabilities,
                        activeLut = allLuts.getOrNull(lutIndex),
                        onSurfaceReady = { surface ->
                            activeSurface = surface
                            latestState = uiState
                            engine.start(surface, uiState)
                        },
                        onStateChange = { newState ->
                            uiState = newState
                            latestState = newState
                            engine.updateSettings(newState)
                        },
                        onSavePreset = { slot ->
                            presetStore.savePreset(slot, uiState)
                            Toast.makeText(this, "Saved rig to ${slot.name}", Toast.LENGTH_SHORT).show()
                        },
                        onLoadPreset = { slot ->
                            val loaded = presetStore.loadPreset(slot, uiState)
                                .copy(statusBanner = "Loaded ${slot.name}")
                            uiState = loaded
                            latestState = loaded
                            engine.updateSettings(loaded)
                        },
                        onShutterClick = {
                            uiState = uiState.copy(isCapturing = true, statusBanner = "Capturing...")
                            latestState = uiState
                            engine.capturePhoto()
                        },
                        onToggleRecording = {
                            if (uiState.isRecording) {
                                uiState = uiState.copy(isRecording = false, statusBanner = "Saving MP4...")
                                latestState = uiState
                                engine.stopVideoRecording()
                            } else {
                                uiState = uiState.copy(isRecording = true, statusBanner = "Starting HLG10...")
                                latestState = uiState
                                engine.startVideoRecording()
                            }
                        },
                        onExtensionChange = { ext ->
                            uiState = uiState.copy(
                                extensionMode = ext,
                                statusBanner = if (ext == ExtensionMode.OFF) "Switching to Pro..." else "Loading Pixel ${ext.label}..."
                            )
                            latestState = uiState
                            engine.switchExtensionMode(ext)
                        },
                        onCycleLut = {
                            lutIndex = if (lutIndex >= allLuts.lastIndex) -1 else lutIndex + 1
                            val selected = allLuts.getOrNull(lutIndex)
                            uiState = uiState.copy(
                                lutEnabled = selected != null,
                                lutName = selected?.title ?: "OFF",
                                statusBanner = if (selected != null) "LUT: ${selected.title} (RAW untouched)" else "LUT Off"
                            )
                            latestState = uiState
                        },
                        onImportCubeLut = {
                            lutPickerLauncher.launch(arrayOf("*/*"))
                        }
                    )
                }
            }
        }
    }

    private fun allPermissionsGranted(): Boolean = requiredPermissions.all { perm ->
        ContextCompat.checkSelfPermission(this, perm) == PackageManager.PERMISSION_GRANTED
    }

    override fun onPause() {
        super.onPause()
        if (::engine.isInitialized) engine.stop()
    }

    override fun onResume() {
        super.onResume()
        val surf = activeSurface
        if (::engine.isInitialized && surf != null && surf.isValid && allPermissionsGranted()) {
            engine.start(surf, latestState)
        }
    }
}
'''
}

def main():
    os.makedirs(PROJECT_DIR, exist_ok=True)
    with zipfile.ZipFile(ZIP_NAME, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel_path, content in FILES.items():
            full_path = os.path.join(PROJECT_DIR, rel_path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(content)
            zf.write(full_path, arcname=rel_path)

    print(f"Created folder '{PROJECT_DIR}/' and archive '{ZIP_NAME}' with {len(FILES)} files.")

if __name__ == "__main__":
    main()
