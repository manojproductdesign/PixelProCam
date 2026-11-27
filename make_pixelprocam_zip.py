import os
import zipfile

PROJECT_DIR = "PixelProCam"
ZIP_NAME = "MJCam.zip"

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
rootProject.name = "MJCam"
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

    "app/build.gradle.kts": r'''plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "com.pixelprocam.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.mjcam.app"
        minSdk = 34
        targetSdk = 35
        versionCode = 5
        versionName = "2.1.1"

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
        android:label="MJ Cam"
        android:supportsRtl="true"
        android:theme="@android:style/Theme.Material.NoActionBar">
        <activity
            android:name="com.pixelprocam.app.MainActivity"
            android:exported="true"
            android:screenOrientation="fullUser"
            android:configChanges="orientation|screenSize|screenLayout|smallestScreenSize|keyboardHidden">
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
import android.net.Uri
import kotlin.math.roundToInt

enum class AppTab(val label: String) {
    CAMERA("CAM"),
    MEDIA("MEDIA"),
    SLATE("SLATE"),
    SETTINGS("SET")
}

enum class CaptureType { VIDEO, PHOTO }
enum class ShootMode { M, AUTO, C1, C2 }

enum class ActivePalette {
    NONE, LENS, FPS, SHUTTER, ISO, WB, MONITOR, RACK_FOCUS, ZOOM, AUDIO, FORMAT
}

enum class LensChoice(val label: String, val mmLabel: String, val defaultZoom: Float) {
    ULTRAWIDE("0.7x", "13mm", 0.67f),
    WIDE("1x", "24mm", 1.0f),
    TELE_CROP("2x", "48mm", 2.0f),
    FRONT("SELFIE", "20mm", 1.0f)
}

enum class VideoFps(val fps: Int) {
    FPS_24(24),
    FPS_30(30),
    FPS_60(60),
    FPS_120(120)
}

enum class VideoResolution(val label: String, val shortLabel: String) {
    HD_1080("1080p HD (16:9)", "1080p"),
    UHD_4K("4K UHD (16:9)", "4K"),
    OPEN_GATE("Open Gate (4:3)", "OPEN GATE")
}

enum class ShutterAngle(val label: String, val degrees: Double) {
    A45("45°", 45.0),
    A90("90°", 90.0),
    A144("144°", 144.0),
    A172_8("172.8°", 172.8),
    A180("180°", 180.0),
    A270("270°", 270.0),
    A360("360°", 360.0);

    fun shutterNs(fps: Int): Long =
        (1_000_000_000.0 * (degrees / 360.0) / fps.toDouble()).toLong()
}

enum class VideoProfile(val label: String) {
    RAW_LOG("RAW LOG"),
    LOG("LOG"),
    FLAT("FLAT"),
    HLG10("HLG10"),
    REC709("709")
}

enum class VideoBitrate(val label: String, val bps: Int) {
    B12("12M", 12_000_000),
    B27("27M", 27_000_000),
    B36("36M", 36_000_000),
    B80("80M", 80_000_000),
    B120("120M", 120_000_000),
    B160("160M", 160_000_000)
}

enum class StabilizationMode(val label: String) {
    OFF("OFF"),
    STANDARD("STD"),
    CINEMA("CINE")
}

enum class FrameGuide(val label: String, val widthOverHeight: Float?) {
    OFF("OFF", null),
    SCOPE("2.39:1", 2.39f),
    FLAT185("1.85:1", 1.85f),
    CINE169("16:9", 16f / 9f),
    VERT916("9:16", 9f / 16f),
    SOCIAL45("4:5", 4f / 5f),
    SQUARE("1:1", 1f)
}

enum class ExtensionMode(val label: String) {
    OFF("PRO"),
    NIGHT("NIGHT"),
    HDR("HDR")
}

data class AudioInputOption(
    val id: Int,
    val name: String,
    val typeLabel: String
)

data class SlateInfo(
    val projectName: String = "MJ_FILM",
    val cameraId: String = "A",
    val scene: String = "01",
    val take: Int = 1
) {
    fun filePrefix(): String {
        val cleanProj = projectName.replace(Regex("[^A-Za-z0-9_-]"), "").ifEmpty { "MJCAM" }.take(14)
        val cleanScene = scene.replace(Regex("[^A-Za-z0-9]"), "").ifEmpty { "01" }.take(6)
        return "${cleanProj}_${cameraId}001_S${cleanScene}_T%02d".format(take)
    }
}

data class MediaClipItem(
    val id: Long,
    val uri: Uri,
    val displayName: String,
    val mimeType: String,
    val sizeBytes: Long,
    val durationMs: Long,
    val isVideo: Boolean
)

data class CameraCapabilities(
    val minIso: Int = 50,
    val maxIso: Int = 6400,
    val minExposureNs: Long = 100_000L,
    val maxExposureNs: Long = 4_000_000_000L,
    val minFocusDistance: Float = 10f,
    val aperture: Float = 1.9f,
    val minZoom: Float = 0.67f,
    val maxZoom: Float = 8.0f,
    val minEv: Int = -12,
    val maxEv: Int = 12,
    val evStep: Float = 0.1667f,
    val supportsRaw: Boolean = true,
    val supportsHlg10: Boolean = false,
    val supportsTonemapCurve: Boolean = false,
    val supportsEdgeOff: Boolean = false,
    val supportsNrOff: Boolean = false,
    val supportsMinimalNr: Boolean = false,
    val supportsAberrationOff: Boolean = false,
    val supportsHighSpeed120: Boolean = false,
    val highSpeed120Label: String = "1080p",
    val supportsUnprocessedAudio: Boolean = false,
    val supportsNightExtension: Boolean = false,
    val supportsHdrExtension: Boolean = false,
    val hasFrontCamera: Boolean = true
)

data class CameraUiState(
    val activeTab: AppTab = AppTab.CAMERA,
    val activePalette: ActivePalette = ActivePalette.NONE,
    val hudVisible: Boolean = true,
    val captureType: CaptureType = CaptureType.VIDEO,
    val mode: ShootMode = ShootMode.M,
    val lens: LensChoice = LensChoice.WIDE,
    val lockLensDuringRec: Boolean = true,
    val iso: Int = 200,
    val shutterNs: Long = 16_666_666L,
    val focusDistance: Float? = null,
    val aeAfLocked: Boolean = false,
    val focusPointNorm: Pair<Float, Float>? = null,
    val rackPoint1: Float? = null,
    val rackPoint2: Float? = null,
    val rackPoint3: Float? = null,
    val wbKelvin: Int = 5600,
    val wbTint: Int = 0,
    val evIndex: Int = 0,
    val zoomRatio: Float = 1.0f,
    val captureRaw: Boolean = true,
    val rawBurstStack: Boolean = false,
    val extensionMode: ExtensionMode = ExtensionMode.OFF,
    val focusPeaking: Boolean = false,
    val zebraStripes: Boolean = false,
    val falseColor: Boolean = false,
    val showGrid: Boolean = true,
    val showSafeArea: Boolean = false,
    val showHistogram: Boolean = true,
    val frameGuide: FrameGuide = FrameGuide.OFF,
    val lutEnabled: Boolean = false,
    val lutName: String = "OFF",
    val lutIntensity: Float = 1.0f,
    val videoResolution: VideoResolution = VideoResolution.UHD_4K,
    val videoFps: VideoFps = VideoFps.FPS_30,
    val videoProfile: VideoProfile = VideoProfile.RAW_LOG,
    val shutterAngle: ShutterAngle = ShutterAngle.A180,
    val shutterAngleLock: Boolean = true,
    val videoBitrate: VideoBitrate = VideoBitrate.B80,
    val stabilization: StabilizationMode = StabilizationMode.STANDARD,
    val lockLandscape169: Boolean = false,
    val deSharpen: Boolean = true,
    val torchOn: Boolean = false,
    val unprocessedAudio: Boolean = true,
    val selectedAudioDeviceId: Int = -1,
    val routedAudioLabel: String = "Auto Mic",
    val slate: SlateInfo = SlateInfo(),
    val thermalLabel: String = "OK",
    val isRecording: Boolean = false,
    val isCapturing: Boolean = false,
    val statusBanner: String = "MJ Cam Ready"
) {
    val effectiveShutterNs: Long
        get() = if (captureType == CaptureType.VIDEO && shutterAngleLock) {
            shutterAngle.shutterNs(videoFps.fps)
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
        250_000L, 500_000L, 1_000_000L, 2_000_000L, 4_000_000L, 4_166_666L,
        8_333_333L, 16_666_666L, 20_000_000L, 20_833_333L, 33_333_333L, 66_666_666L,
        125_000_000L, 250_000_000L, 500_000_000L, 1_000_000_000L, 2_000_000_000L
    )

    val wbPresets = listOf(
        "AWB" to 0,
        "Tungsten" to 3200,
        "Fluorescent" to 4000,
        "Daylight" to 5600,
        "Cloudy" to 6500,
        "Shade" to 7500
    )

    fun formatShutter(ns: Long): String {
        val sec = ns / 1_000_000_000.0
        return if (sec >= 0.5) {
            if (sec >= 1.0) "${sec.roundToInt()}s" else "1/2s"
        } else {
            "1/${(1.0 / sec).roundToInt()}"
        }
    }

    fun formatFocus(diopter: Float?): String = when {
        diopter == null -> "AF"
        diopter <= 0.05f -> "INF"
        else -> "%.1fd".format(diopter)
    }

    fun formatWb(kelvin: Int): String = if (kelvin == 0) "AWB" else "${kelvin}K"

    fun formatStorageTime(totalSeconds: Long): String {
        val s = totalSeconds.coerceAtLeast(0L)
        val hrs = s / 3600
        val mins = (s % 3600) / 60
        val secs = s % 60
        return "%02d:%02d:%02d".format(hrs, mins, secs)
    }
}

class PresetStore(context: Context) {
    private val prefs = context.getSharedPreferences("mj_cam_presets_v2", Context.MODE_PRIVATE)

    fun savePreset(slot: ShootMode, state: CameraUiState) {
        val k = slot.name
        prefs.edit()
            .putInt("${k}_iso", state.iso)
            .putLong("${k}_shutter", state.shutterNs)
            .putFloat("${k}_focus", state.focusDistance ?: -1f)
            .putInt("${k}_wb", state.wbKelvin)
            .putInt("${k}_tint", state.wbTint)
            .putString("${k}_vprof", state.videoProfile.name)
            .putString("${k}_vres", state.videoResolution.name)
            .putString("${k}_vbr", state.videoBitrate.name)
            .putString("${k}_fps", state.videoFps.name)
            .putString("${k}_ang", state.shutterAngle.name)
            .apply()
    }

    fun loadPreset(slot: ShootMode, fallback: CameraUiState): CameraUiState {
        val k = slot.name
        if (!prefs.contains("${k}_iso")) return fallback.copy(mode = slot)
        val focusRaw = prefs.getFloat("${k}_focus", -1f)
        val prof = VideoProfile.entries.firstOrNull { it.name == prefs.getString("${k}_vprof", "") } ?: fallback.videoProfile
        val res = VideoResolution.entries.firstOrNull { it.name == prefs.getString("${k}_vres", "") } ?: fallback.videoResolution
        val br = VideoBitrate.entries.firstOrNull { it.name == prefs.getString("${k}_vbr", "") } ?: fallback.videoBitrate
        val fps = VideoFps.entries.firstOrNull { it.name == prefs.getString("${k}_fps", "") } ?: fallback.videoFps
        val ang = ShutterAngle.entries.firstOrNull { it.name == prefs.getString("${k}_ang", "") } ?: fallback.shutterAngle
        return fallback.copy(
            mode = slot,
            iso = prefs.getInt("${k}_iso", fallback.iso),
            shutterNs = prefs.getLong("${k}_shutter", fallback.shutterNs),
            focusDistance = if (focusRaw < 0f) null else focusRaw,
            wbKelvin = prefs.getInt("${k}_wb", fallback.wbKelvin),
            wbTint = prefs.getInt("${k}_tint", fallback.wbTint),
            videoProfile = prof,
            videoResolution = res,
            videoBitrate = br,
            videoFps = fps,
            shutterAngle = ang
        )
    }
}
''',

    "app/src/main/java/com/pixelprocam/app/camera/PixelVideoRecorder.kt": r'''package com.pixelprocam.app.camera

import android.content.ContentValues
import android.content.Context
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.media.MediaCodecInfo
import android.media.MediaRecorder
import android.net.Uri
import android.os.Environment
import android.os.ParcelFileDescriptor
import android.os.StatFs
import android.provider.MediaStore
import android.util.Size
import android.view.Surface
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.log10

class PixelVideoRecorder(private val context: Context) {

    private var recorder: MediaRecorder? = null
    private var outputPfd: ParcelFileDescriptor? = null
    private var outputUri: Uri? = null
    private var hasAudioTrack: Boolean = true

    private val audioManager: AudioManager by lazy {
        context.getSystemService(AudioManager::class.java)
    }

    val supportsUnprocessedAudio: Boolean by lazy {
        runCatching {
            audioManager.getProperty(AudioManager.PROPERTY_SUPPORT_AUDIO_SOURCE_UNPROCESSED) == "true"
        }.getOrDefault(false)
    }

    fun listAudioInputs(): List<AudioInputOption> {
        val list = mutableListOf(AudioInputOption(-1, "System Auto", "AUTO"))
        runCatching {
            val inputs = audioManager.getDevices(AudioManager.GET_DEVICES_INPUTS)
            inputs.forEach { dev ->
                val typeStr = when (dev.type) {
                    AudioDeviceInfo.TYPE_BUILTIN_MIC -> "INTERNAL"
                    AudioDeviceInfo.TYPE_USB_DEVICE,
                    AudioDeviceInfo.TYPE_USB_HEADSET,
                    AudioDeviceInfo.TYPE_USB_ACCESSORY -> "USB-C"
                    AudioDeviceInfo.TYPE_WIRED_HEADSET -> "3.5mm"
                    AudioDeviceInfo.TYPE_BLUETOOTH_SCO,
                    AudioDeviceInfo.TYPE_BLE_HEADSET -> "BT"
                    else -> "EXT"
                }
                val label = dev.productName?.toString()?.takeIf { it.isNotBlank() } ?: "Mic #${dev.id}"
                list.add(AudioInputOption(dev.id, "$label ($typeStr)", typeStr))
            }
        }
        return list.distinctBy { it.id }
    }

    fun prepare(
        videoSize: Size,
        fps: Int,
        slatePrefix: String,
        profileTag: String,
        resTag: String,
        enableHlg10: Boolean,
        bitrateBps: Int,
        orientationHint: Int,
        recordAudio: Boolean,
        useUnprocessedMic: Boolean,
        preferredAudioDeviceId: Int
    ): Pair<Surface, String> {
        release()
        hasAudioTrack = recordAudio

        val stamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
        val cleanProfile = profileTag.replace(" ", "")
        val fileName = "${slatePrefix}_${cleanProfile}_${resTag}_${fps}p_$stamp.mp4"
        val values = ContentValues().apply {
            put(MediaStore.Video.Media.DISPLAY_NAME, fileName)
            put(MediaStore.Video.Media.MIME_TYPE, "video/mp4")
            put(MediaStore.Video.Media.RELATIVE_PATH, "${Environment.DIRECTORY_DCIM}/MJCam")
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

        val preferredDevice: AudioDeviceInfo? = if (!recordAudio) {
            null
        } else {
            runCatching {
                val devs = audioManager.getDevices(AudioManager.GET_DEVICES_INPUTS)
                if (preferredAudioDeviceId >= 0) {
                    devs.firstOrNull { it.id == preferredAudioDeviceId }
                } else {
                    devs.firstOrNull {
                        it.type == AudioDeviceInfo.TYPE_USB_DEVICE ||
                            it.type == AudioDeviceInfo.TYPE_USB_HEADSET ||
                            it.type == AudioDeviceInfo.TYPE_WIRED_HEADSET
                    }
                }
            }.getOrNull()
        }

        val mr = MediaRecorder(context).apply {
            if (recordAudio) {
                setAudioSource(audioSource)
            }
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
            setVideoEncodingBitRate(bitrateBps)

            if (recordAudio) {
                setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
                setAudioSamplingRate(48_000)
                setAudioEncodingBitRate(256_000)
                setAudioChannels(2)
            }

            setOrientationHint(orientationHint)
            if (recordAudio && preferredDevice != null) {
                setPreferredDevice(preferredDevice)
            }
            prepare()
        }

        recorder = mr
        val routedName = if (!recordAudio) {
            "Silent (120p HS)"
        } else {
            preferredDevice?.productName?.toString()?.takeIf { it.isNotBlank() }
                ?: if (useUnprocessedMic && supportsUnprocessedAudio) "Internal RAW" else "Internal Cam"
        }
        return mr.surface to routedName
    }

    fun start() {
        recorder?.start()
    }

    fun getAudioLevelNormalized(): Float {
        if (!hasAudioTrack) return 0f
        val amp = runCatching { recorder?.maxAmplitude ?: 0 }.getOrDefault(0)
        if (amp <= 0) return 0f
        val db = 20.0 * log10(amp / 32767.0)
        return ((db + 52.0) / 52.0).toFloat().coerceIn(0f, 1f)
    }

    fun estimateRemainingSeconds(bitrateBps: Int): Long {
        return runCatching {
            val stat = StatFs(Environment.getExternalStorageDirectory().path)
            val bytesPerSec = ((bitrateBps + 256_000L) / 8L).coerceAtLeast(1L)
            (stat.availableBytes / bytesPerSec).coerceAtMost(359_999L)
        }.getOrDefault(0L)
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

    "app/src/main/java/com/pixelprocam/app/camera/MediaRepository.kt": r'''package com.pixelprocam.app.camera

import android.content.ContentUris
import android.content.Context
import android.net.Uri
import android.provider.MediaStore

object MediaRepository {

    fun loadMjCamMedia(context: Context): List<MediaClipItem> {
        val items = mutableListOf<MediaClipItem>()

        runCatching {
            val proj = arrayOf(
                MediaStore.Video.Media._ID,
                MediaStore.Video.Media.DISPLAY_NAME,
                MediaStore.Video.Media.MIME_TYPE,
                MediaStore.Video.Media.SIZE,
                MediaStore.Video.Media.DURATION
            )
            context.contentResolver.query(
                MediaStore.Video.Media.EXTERNAL_CONTENT_URI,
                proj,
                "${MediaStore.Video.Media.RELATIVE_PATH} LIKE ?",
                arrayOf("%MJCam%"),
                "${MediaStore.Video.Media.DATE_ADDED} DESC"
            )?.use { c ->
                val idIdx = c.getColumnIndexOrThrow(MediaStore.Video.Media._ID)
                val nameIdx = c.getColumnIndexOrThrow(MediaStore.Video.Media.DISPLAY_NAME)
                val mimeIdx = c.getColumnIndexOrThrow(MediaStore.Video.Media.MIME_TYPE)
                val sizeIdx = c.getColumnIndexOrThrow(MediaStore.Video.Media.SIZE)
                val durIdx = c.getColumnIndexOrThrow(MediaStore.Video.Media.DURATION)
                while (c.moveToNext()) {
                    val id = c.getLong(idIdx)
                    items.add(
                        MediaClipItem(
                            id = id,
                            uri = ContentUris.withAppendedId(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, id),
                            displayName = c.getString(nameIdx) ?: "clip.mp4",
                            mimeType = c.getString(mimeIdx) ?: "video/mp4",
                            sizeBytes = c.getLong(sizeIdx),
                            durationMs = c.getLong(durIdx),
                            isVideo = true
                        )
                    )
                }
            }
        }

        runCatching {
            val proj = arrayOf(
                MediaStore.Images.Media._ID,
                MediaStore.Images.Media.DISPLAY_NAME,
                MediaStore.Images.Media.MIME_TYPE,
                MediaStore.Images.Media.SIZE
            )
            context.contentResolver.query(
                MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                proj,
                "${MediaStore.Images.Media.RELATIVE_PATH} LIKE ?",
                arrayOf("%MJCam%"),
                "${MediaStore.Images.Media.DATE_ADDED} DESC"
            )?.use { c ->
                val idIdx = c.getColumnIndexOrThrow(MediaStore.Images.Media._ID)
                val nameIdx = c.getColumnIndexOrThrow(MediaStore.Images.Media.DISPLAY_NAME)
                val mimeIdx = c.getColumnIndexOrThrow(MediaStore.Images.Media.MIME_TYPE)
                val sizeIdx = c.getColumnIndexOrThrow(MediaStore.Images.Media.SIZE)
                while (c.moveToNext()) {
                    val id = c.getLong(idIdx)
                    items.add(
                        MediaClipItem(
                            id = id,
                            uri = ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id),
                            displayName = c.getString(nameIdx) ?: "photo.jpg",
                            mimeType = c.getString(mimeIdx) ?: "image/jpeg",
                            sizeBytes = c.getLong(sizeIdx),
                            durationMs = 0L,
                            isVideo = false
                        )
                    )
                }
            }
        }

        return items
    }

    fun deleteItem(context: Context, uri: Uri): Boolean =
        runCatching { context.contentResolver.delete(uri, null, null) > 0 }.getOrDefault(false)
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
                                domainMin = floatArrayOf(parts[1].toFloat(), parts[2].toFloat(), parts[3].toFloat())
                            }
                        }
                        line.startsWith("DOMAIN_MAX", ignoreCase = true) -> {
                            val parts = line.split(Regex("\\s+"))
                            if (parts.size >= 4) {
                                domainMax = floatArrayOf(parts[1].toFloat(), parts[2].toFloat(), parts[3].toFloat())
                            }
                        }
                        else -> {
                            val parts = line.split(Regex("\\s+"))
                            if (parts.size >= 3) {
                                val r = parts[0].toFloatOrNull()
                                val g = parts[1].toFloatOrNull()
                                val b = parts[2].toFloatOrNull()
                                if (r != null && g != null && b != null) {
                                    triplets.add(r); triplets.add(g); triplets.add(b)
                                }
                            }
                        }
                    }
                }

                if (size !in 2..65) error("Unsupported 3D LUT size: $size")
                val expectedFloats = size * size * size * 3
                if (triplets.size < expectedFloats) error("Incomplete .cube file")

                val buffer = ByteBuffer.allocateDirect(size * size * size * 4).order(ByteOrder.nativeOrder())
                var i = 0
                while (i < expectedFloats) {
                    buffer.put(toUByte(triplets[i]))
                    buffer.put(toUByte(triplets[i + 1]))
                    buffer.put(toUByte(triplets[i + 2]))
                    buffer.put(255.toByte())
                    i += 3
                }
                buffer.position(0)
                CubeLut(title = title.take(18), size = size, domainMin = domainMin, domainMax = domainMax, rgbaBuffer = buffer)
            }
        }

    fun builtInRawLogToRec709(): CubeLut = buildProceduralLut("RawLog->709", 17) { r, g, b ->
        fun invRawLog(v: Float): Float {
            val unlifted = ((v - 0.03f) / 0.97f).coerceIn(0f, 1f)
            val lin = ((100f.pow(unlifted) - 1f) / 99f).coerceIn(0f, 1f)
            return lin.pow(1f / 2.2f).coerceIn(0f, 1f)
        }
        Triple(invRawLog(r), invRawLog(g), invRawLog(b))
    }

    fun builtInLogToRec709(): CubeLut = buildProceduralLut("Log->Rec709", 17) { r, g, b ->
        fun invLogTo709(v: Float): Float {
            val unlifted = ((v - 0.02f) / 0.98f).coerceIn(0f, 1f)
            val lin = ((64f.pow(unlifted) - 1f) / 63f).coerceIn(0f, 1f)
            return lin.pow(1f / 2.2f).coerceIn(0f, 1f)
        }
        Triple(invLogTo709(r), invLogTo709(g), invLogTo709(b))
    }

    fun builtInWarmFilm(): CubeLut = buildProceduralLut("Kodak 2383", 17) { r, g, b ->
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
                    buf.put(toUByte(ro)); buf.put(toUByte(go)); buf.put(toUByte(bo)); buf.put(255.toByte())
                }
            }
        }
        buf.position(0)
        return CubeLut(title = title, size = size, rgbaBuffer = buf)
    }

    private fun sCurve(x: Float): Float = x * x * (3f - 2f * x)
    private fun toUByte(v: Float): Byte = (v.coerceIn(0f, 1f) * 255f).roundToInt().toByte()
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
    private val onSurfaceReady: (Surface) -> Unit,
    private val onHistogramUpdate: (FloatArray) -> Unit
) : GLSurfaceView(context) {

    private val renderer: CameraGlRenderer
    private var lastUploadedLut: CubeLut? = null

    init {
        setEGLContextClientVersion(3)
        renderer = CameraGlRenderer(
            onFrameAvailable = { requestRender() },
            onSurfaceReady = onSurfaceReady,
            onHistogramUpdate = onHistogramUpdate
        )
        setRenderer(renderer)
        renderMode = RENDERMODE_WHEN_DIRTY
    }

    fun setDisplayRotation(degrees: Int) {
        renderer.displayRotationDeg = degrees
        requestRender()
    }

    fun setOverlays(
        focusPeaking: Boolean,
        zebraStripes: Boolean,
        falseColor: Boolean = false,
        histogramEnabled: Boolean = true,
        lut: CubeLut? = null,
        lutEnabled: Boolean = false,
        lutIntensity: Float = 1.0f
    ) {
        renderer.focusPeakingEnabled = focusPeaking
        renderer.zebraEnabled = zebraStripes
        renderer.falseColorEnabled = falseColor
        renderer.histogramEnabled = histogramEnabled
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
    private val onSurfaceReady: (Surface) -> Unit,
    private val onHistogramUpdate: (FloatArray) -> Unit
) : GLSurfaceView.Renderer {

    @Volatile var focusPeakingEnabled = false
    @Volatile var zebraEnabled = false
    @Volatile var falseColorEnabled = false
    @Volatile var histogramEnabled = true
    @Volatile var lutEnabled = false
    @Volatile var lutIntensity = 1.0f
    @Volatile var displayRotationDeg = 0

    private var program = 0
    private var cameraTextureId = 0
    private var lutTextureId = 0
    private var histFbo = 0
    private var histTex = 0
    private val histW = 48
    private val histH = 27
    private val histReadBuf: ByteBuffer = ByteBuffer.allocateDirect(48 * 27 * 4).order(ByteOrder.nativeOrder())
    private var histFrameTick = 0

    private var viewWidth = 1080
    private var viewHeight = 1440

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
    private var uDisplayRotLoc = 0
    private var uPeakingLoc = 0
    private var uZebraLoc = 0
    private var uFalseColorLoc = 0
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
        runCatching {
            program = createProgram(VERTEX_SHADER, FRAGMENT_SHADER)
            uTextureLoc = GLES30.glGetUniformLocation(program, "uTexture")
            uLutTexLoc = GLES30.glGetUniformLocation(program, "uLutTex")
            uTexMatrixLoc = GLES30.glGetUniformLocation(program, "uTexMatrix")
            uDisplayRotLoc = GLES30.glGetUniformLocation(program, "uDisplayRot")
            uPeakingLoc = GLES30.glGetUniformLocation(program, "uPeaking")
            uZebraLoc = GLES30.glGetUniformLocation(program, "uZebra")
            uFalseColorLoc = GLES30.glGetUniformLocation(program, "uFalseColor")
            uTimeLoc = GLES30.glGetUniformLocation(program, "uTime")
            uTexelSizeLoc = GLES30.glGetUniformLocation(program, "uTexelSize")
            uLutEnabledLoc = GLES30.glGetUniformLocation(program, "uLutEnabled")
            uLutSizeLoc = GLES30.glGetUniformLocation(program, "uLutSize")
            uLutIntensityLoc = GLES30.glGetUniformLocation(program, "uLutIntensity")
            uDomainMinLoc = GLES30.glGetUniformLocation(program, "uDomainMin")
            uDomainMaxLoc = GLES30.glGetUniformLocation(program, "uDomainMax")

            val textures = IntArray(3)
            GLES30.glGenTextures(3, textures, 0)
            cameraTextureId = textures[0]
            lutTextureId = textures[1]
            histTex = textures[2]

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

            GLES30.glBindTexture(GLES30.GL_TEXTURE_2D, histTex)
            GLES30.glTexImage2D(GLES30.GL_TEXTURE_2D, 0, GLES30.GL_RGBA, histW, histH, 0, GLES30.GL_RGBA, GLES30.GL_UNSIGNED_BYTE, null)
            GLES30.glTexParameteri(GLES30.GL_TEXTURE_2D, GLES30.GL_TEXTURE_MIN_FILTER, GLES30.GL_NEAREST)
            GLES30.glTexParameteri(GLES30.GL_TEXTURE_2D, GLES30.GL_TEXTURE_MAG_FILTER, GLES30.GL_NEAREST)

            val fbos = IntArray(1)
            GLES30.glGenFramebuffers(1, fbos, 0)
            histFbo = fbos[0]
            GLES30.glBindFramebuffer(GLES30.GL_FRAMEBUFFER, histFbo)
            GLES30.glFramebufferTexture2D(GLES30.GL_FRAMEBUFFER, GLES30.GL_COLOR_ATTACHMENT0, GLES30.GL_TEXTURE_2D, histTex, 0)
            GLES30.glBindFramebuffer(GLES30.GL_FRAMEBUFFER, 0)

            pendingLut?.let {
                uploadLutInternal(it)
                pendingLut = null
            }

            val st = SurfaceTexture(cameraTextureId).apply {
                setDefaultBufferSize(1920, 1080)
                setOnFrameAvailableListener { onFrameAvailable() }
            }
            surfaceTexture = st
            val surf = Surface(st)
            outputSurface = surf
            onSurfaceReady(surf)
        }
    }

    fun uploadLut(lut: CubeLut) {
        if (lutTextureId == 0) {
            pendingLut = lut
            return
        }
        uploadLutInternal(lut)
    }

    private fun uploadLutInternal(lut: CubeLut) {
        runCatching {
            lut.rgbaBuffer.position(0)
            GLES30.glBindTexture(GLES30.GL_TEXTURE_3D, lutTextureId)
            GLES30.glPixelStorei(GLES30.GL_UNPACK_ALIGNMENT, 4)
            GLES30.glTexImage3D(
                GLES30.GL_TEXTURE_3D, 0, GLES30.GL_RGBA8,
                lut.size, lut.size, lut.size, 0,
                GLES30.GL_RGBA, GLES30.GL_UNSIGNED_BYTE, lut.rgbaBuffer
            )
            lutSize = lut.size
            lutDomainMin = lut.domainMin
            lutDomainMax = lut.domainMax
        }
    }

    override fun onSurfaceChanged(gl: GL10?, width: Int, height: Int) {
        viewWidth = width.coerceAtLeast(1)
        viewHeight = height.coerceAtLeast(1)
        GLES30.glViewport(0, 0, viewWidth, viewHeight)
    }

    override fun onDrawFrame(gl: GL10?) {
        val st = surfaceTexture ?: return
        if (program == 0) return
        runCatching {
            st.updateTexImage()
            st.getTransformMatrix(stMatrix)
            frameCounter += 0.15f

            GLES30.glUseProgram(program)
            GLES30.glActiveTexture(GLES30.GL_TEXTURE0)
            GLES30.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, cameraTextureId)
            GLES30.glUniform1i(uTextureLoc, 0)

            GLES30.glActiveTexture(GLES30.GL_TEXTURE1)
            GLES30.glBindTexture(GLES30.GL_TEXTURE_3D, lutTextureId)
            GLES30.glUniform1i(uLutTexLoc, 1)

            GLES30.glUniformMatrix4fv(uTexMatrixLoc, 1, false, stMatrix, 0)
            GLES30.glUniform1i(uDisplayRotLoc, displayRotationDeg)
            GLES30.glUniform1f(uTimeLoc, frameCounter)
            GLES30.glUniform2f(uTexelSizeLoc, 1f / viewWidth.toFloat(), 1f / viewHeight.toFloat())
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

            histFrameTick++
            if (histogramEnabled && histFbo != 0 && histFrameTick % 6 == 0) {
                GLES30.glBindFramebuffer(GLES30.GL_FRAMEBUFFER, histFbo)
                GLES30.glViewport(0, 0, histW, histH)
                GLES30.glUniform1i(uPeakingLoc, 0)
                GLES30.glUniform1i(uZebraLoc, 0)
                GLES30.glUniform1i(uFalseColorLoc, 0)
                GLES30.glUniform1i(uLutEnabledLoc, 0)
                GLES30.glDrawArrays(GLES30.GL_TRIANGLE_STRIP, 0, 4)

                histReadBuf.position(0)
                GLES30.glReadPixels(0, 0, histW, histH, GLES30.GL_RGBA, GLES30.GL_UNSIGNED_BYTE, histReadBuf)
                computeHistogramAndNotify()

                GLES30.glBindFramebuffer(GLES30.GL_FRAMEBUFFER, 0)
                GLES30.glViewport(0, 0, viewWidth, viewHeight)
            }

            val applyLut = lutEnabled && lutSize >= 2
            GLES30.glClear(GLES30.GL_COLOR_BUFFER_BIT)
            GLES30.glUniform1i(uPeakingLoc, if (focusPeakingEnabled) 1 else 0)
            GLES30.glUniform1i(uZebraLoc, if (zebraEnabled) 1 else 0)
            GLES30.glUniform1i(uFalseColorLoc, if (falseColorEnabled) 1 else 0)
            GLES30.glUniform1i(uLutEnabledLoc, if (applyLut) 1 else 0)
            GLES30.glDrawArrays(GLES30.GL_TRIANGLE_STRIP, 0, 4)
        }
    }

    private fun computeHistogramAndNotify() {
        val bins = IntArray(32)
        val totalPixels = histW * histH
        var maxCount = 1
        for (i in 0 until totalPixels) {
            val base = i * 4
            val r = histReadBuf.get(base).toInt() and 0xFF
            val g = histReadBuf.get(base + 1).toInt() and 0xFF
            val b = histReadBuf.get(base + 2).toInt() and 0xFF
            val luma = (77 * r + 150 * g + 29 * b) shr 8
            val bin = (luma * 31) / 255
            val next = bins[bin] + 1
            bins[bin] = next
            if (next > maxCount) maxCount = next
        }
        val norm = FloatArray(32) { idx -> (bins[idx].toFloat() / maxCount.toFloat()).coerceIn(0f, 1f) }
        onHistogramUpdate(norm)
    }

    fun release() {
        val textures = intArrayOf(cameraTextureId, lutTextureId, histTex).filter { it != 0 }.toIntArray()
        if (textures.isNotEmpty()) GLES30.glDeleteTextures(textures.size, textures, 0)
        if (histFbo != 0) GLES30.glDeleteFramebuffers(1, intArrayOf(histFbo), 0)
        cameraTextureId = 0; lutTextureId = 0; histTex = 0; histFbo = 0
        outputSurface?.release(); surfaceTexture?.release()
        outputSurface = null; surfaceTexture = null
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

    private fun compileShader(type: Int, src: String): Int =
        GLES30.glCreateShader(type).also { shader ->
            GLES30.glShaderSource(shader, src)
            GLES30.glCompileShader(shader)
        }

    companion object {
        private const val VERTEX_SHADER = """#version 300 es
            layout(location = 0) in vec2 aPos;
            layout(location = 1) in vec2 aTexCoord;
            uniform mat4 uTexMatrix;
            uniform int uDisplayRot;
            out vec2 vTexCoord;
            void main() {
                gl_Position = vec4(aPos, 0.0, 1.0);
                vec2 tc = aTexCoord - vec2(0.5);
                vec2 rot;
                if (uDisplayRot == 90) {
                    rot = vec2(tc.y, -tc.x);
                } else if (uDisplayRot == 180) {
                    rot = vec2(-tc.x, -tc.y);
                } else if (uDisplayRot == 270) {
                    rot = vec2(-tc.y, tc.x);
                } else {
                    rot = tc;
                }
                vTexCoord = (uTexMatrix * vec4(rot + vec2(0.5), 0.0, 1.0)).xy;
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
            uniform int uFalseColor;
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

            vec3 falseColorMap(float l) {
                if (l < 0.05) return vec3(0.55, 0.12, 0.85);
                if (l < 0.15) return vec3(0.15, 0.35, 0.95);
                if (l > 0.38 && l < 0.46) return vec3(0.15, 0.85, 0.25);
                if (l > 0.52 && l < 0.60) return vec3(0.95, 0.55, 0.72);
                if (l > 0.85 && l <= 0.95) return vec3(0.98, 0.90, 0.15);
                if (l > 0.95) return vec3(0.95, 0.15, 0.15);
                return vec3(l);
            }

            void main() {
                vec3 rawColor = texture(uTexture, vTexCoord).rgb;
                vec3 color = rawColor;

                if (uFalseColor == 1) {
                    color = falseColorMap(luma(rawColor));
                } else if (uLutEnabled == 1) {
                    vec3 range = max(uDomainMax - uDomainMin, vec3(0.0001));
                    vec3 norm = clamp((rawColor - uDomainMin) / range, 0.0, 1.0);
                    vec3 lutCoord = (norm * (uLutSize - 1.0) + 0.5) / uLutSize;
                    vec3 graded = texture(uLutTex, lutCoord).rgb;
                    color = mix(rawColor, graded, uLutIntensity);
                }

                if (uFalseColor == 0 && uZebra == 1 && luma(rawColor) > 0.95) {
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

import android.Manifest
import android.annotation.SuppressLint
import android.content.ContentValues
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.ImageFormat
import android.hardware.camera2.*
import android.hardware.camera2.params.DynamicRangeProfiles
import android.hardware.camera2.params.ExtensionSessionConfiguration
import android.hardware.camera2.params.MeteringRectangle
import android.hardware.camera2.params.OutputConfiguration
import android.hardware.camera2.params.RggbChannelVector
import android.hardware.camera2.params.SessionConfiguration
import android.hardware.camera2.params.TonemapCurve
import android.media.ExifInterface
import android.media.Image
import android.media.ImageReader
import android.media.MediaRecorder
import android.os.Environment
import android.os.Handler
import android.os.HandlerThread
import android.os.PowerManager
import android.provider.MediaStore
import android.util.Range
import android.util.Size
import android.view.Surface
import androidx.core.content.ContextCompat
import com.pixelprocam.app.processing.RawStackerNative
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
import kotlin.math.abs
import kotlin.math.ln
import kotlin.math.pow

class PixelCameraEngine(
    private val context: Context,
    private val onCapabilitiesLoaded: (CameraCapabilities) -> Unit,
    private val onStatusMessage: (String) -> Unit,
    private val onAudioRouted: (String) -> Unit
) {
    private val cameraManager = context.getSystemService(CameraManager::class.java)
    private val powerManager = context.getSystemService(PowerManager::class.java)
    private val cameraExecutor = Executors.newSingleThreadExecutor()
    private val videoRecorder = PixelVideoRecorder(context)

    private var bgThread: HandlerThread? = null
    private var bgHandler: Handler? = null

    private var logicalBackId: String = "0"
    private var frontCameraId: String? = null
    private var activeCameraId: String = "0"
    private var activeIsFront: Boolean = false
    private var characteristics: CameraCharacteristics? = null
    private var capabilities = CameraCapabilities()
    private var availableFpsRanges: List<Range<Int>> = emptyList()
    private var availableStabModes: Set<Int> = emptySet()

    private var cameraDevice: CameraDevice? = null
    private var captureSession: CameraCaptureSession? = null
    private var extensionSession: CameraExtensionSession? = null
    private var activeExtensionMode: ExtensionMode = ExtensionMode.OFF

    private var previewSurface: Surface? = null
    private var videoRecordSurface: Surface? = null
    private var isRecordingSession = false
    private var isHighSpeedSession = false
    private var activeHighSpeedRange: Range<Int>? = null
    private var displayRotationDeg = 0

    private var jpegReader: ImageReader? = null
    private var rawReader: ImageReader? = null

    private val rawLogCurve100: TonemapCurve by lazy { buildLogTonemapCurve(100.0, 0.03) }
    private val logCurve64: TonemapCurve by lazy { buildLogTonemapCurve(64.0, 0.02) }
    private val flatCurve14: TonemapCurve by lazy { buildLogTonemapCurve(14.0, 0.015) }

    @Volatile private var currentState = CameraUiState()
    @Volatile private var activeMeteringRect: MeteringRectangle? = null

    private val rawLock = Any()
    private val pendingRawImages = LinkedHashMap<Long, Image>()
    private val pendingRawResults = LinkedHashMap<Long, TotalCaptureResult>()

    private val burstTargetCount = 6
    @Volatile private var isBurstInProgress = false
    private val burstImages = mutableListOf<Image>()
    private var burstRefResult: TotalCaptureResult? = null

    fun setDisplayRotationDegrees(deg: Int) {
        displayRotationDeg = deg
    }

    fun listAudioInputs(): List<AudioInputOption> = videoRecorder.listAudioInputs()

    fun pollAudioLevel(): Float =
        if (isRecordingSession && !isHighSpeedSession) videoRecorder.getAudioLevelNormalized() else 0f

    fun estimateRemainingSeconds(bitrateBps: Int): Long =
        videoRecorder.estimateRemainingSeconds(bitrateBps)

    fun readThermalStatusLabel(): String = runCatching {
        when (powerManager.currentThermalStatus) {
            PowerManager.THERMAL_STATUS_NONE -> "COOL"
            PowerManager.THERMAL_STATUS_LIGHT -> "WARM"
            PowerManager.THERMAL_STATUS_MODERATE -> "HOT"
            PowerManager.THERMAL_STATUS_SEVERE -> "THROTTLE"
            PowerManager.THERMAL_STATUS_CRITICAL,
            PowerManager.THERMAL_STATUS_EMERGENCY,
            PowerManager.THERMAL_STATUS_SHUTDOWN -> "OVERHEAT"
            else -> "OK"
        }
    }.getOrDefault("OK")

    fun start(surface: Surface, initialState: CameraUiState) {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            onStatusMessage("Camera permission required")
            return
        }
        stop()
        previewSurface = surface
        currentState = initialState
        activeExtensionMode = initialState.extensionMode

        val thread = HandlerThread("MjCamBg").also { it.start() }
        val handler = Handler(thread.looper)
        bgThread = thread
        bgHandler = handler

        handler.post {
            runCatching {
                discoverCameras()
                openSelectedCamera(initialState)
            }.onFailure { err ->
                onStatusMessage("Camera init failed: ${err.message}")
            }
        }
    }

    private fun discoverCameras() {
        val ids = cameraManager.cameraIdList
        if (ids.isEmpty()) error("No cameras found")
        var backId: String? = null
        var frontId: String? = null
        for (id in ids) {
            val c = cameraManager.getCameraCharacteristics(id)
            val facing = c.get(CameraCharacteristics.LENS_FACING)
            if (facing == CameraCharacteristics.LENS_FACING_BACK && backId == null) {
                backId = id
            } else if (facing == CameraCharacteristics.LENS_FACING_FRONT && frontId == null) {
                frontId = id
            }
        }
        logicalBackId = backId ?: ids.first()
        frontCameraId = frontId
    }

    @SuppressLint("MissingPermission")
    private fun openSelectedCamera(state: CameraUiState) {
        // Strictly open only verified IDs present in cameraManager.cameraIdList
        val targetId = if (state.lens == LensChoice.FRONT && frontCameraId != null) {
            frontCameraId!!
        } else {
            logicalBackId
        }
        activeCameraId = targetId
        activeIsFront = (targetId == frontCameraId)

        val chars = cameraManager.getCameraCharacteristics(activeCameraId)
        characteristics = chars
        availableFpsRanges = chars.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES)?.toList().orEmpty()
        availableStabModes = chars.get(CameraCharacteristics.CONTROL_AVAILABLE_VIDEO_STABILIZATION_MODES)?.toSet().orEmpty()
        capabilities = extractCapabilities(chars)
        onCapabilitiesLoaded(capabilities)

        setupImageReaders(chars)

        runCatching {
            cameraManager.openCamera(activeCameraId, object : CameraDevice.StateCallback() {
                override fun onOpened(device: CameraDevice) {
                    cameraDevice = device
                    if (activeExtensionMode != ExtensionMode.OFF && !activeIsFront) {
                        createExtensionSession(activeExtensionMode)
                    } else {
                        createSession(includeRaw = capabilities.supportsRaw)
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
        }.onFailure { err ->
            onStatusMessage("Open camera failed: ${err.message}")
        }
    }

    fun switchLens(newState: CameraUiState) {
        if (isRecordingSession) {
            onStatusMessage("Lens locked during recording")
            return
        }
        currentState = newState
        val neededId = if (newState.lens == LensChoice.FRONT && frontCameraId != null) {
            frontCameraId!!
        } else {
            logicalBackId
        }
        if (neededId != activeCameraId) {
            val surf = previewSurface ?: return
            bgHandler?.post {
                runCatching {
                    closeActiveSessions()
                    runCatching { cameraDevice?.close() }
                    cameraDevice = null
                    runCatching { jpegReader?.close() }
                    runCatching { rawReader?.close() }
                    jpegReader = null; rawReader = null
                    previewSurface = surf
                    openSelectedCamera(newState)
                }.onFailure { onStatusMessage("Switch lens failed: ${it.message}") }
            }
        } else {
            updateSettings(newState)
        }
    }

    fun updateSettings(state: CameraUiState) {
        currentState = state
        bgHandler?.post {
            if (activeExtensionMode != ExtensionMode.OFF) {
                applyExtensionPreview()
            } else {
                applyRepeatingPreview()
            }
        }
    }

    fun triggerTouchFocus(normX: Float, normY: Float, lockAeAf: Boolean) {
        if (isHighSpeedSession) return
        val chars = characteristics ?: return
        val activeRect = chars.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE) ?: return
        val w = activeRect.width()
        val h = activeRect.height()
        val (sx, sy) = when (displayRotationDeg) {
            90 -> normX to normY
            270 -> (1f - normX) to (1f - normY)
            180 -> (1f - normY) to normX
            else -> normY to (1f - normX)
        }
        val cx = (sx.coerceIn(0.05f, 0.95f) * w).toInt()
        val cy = (sy.coerceIn(0.05f, 0.95f) * h).toInt()
        val half = (minOf(w, h) * 0.08f).toInt().coerceAtLeast(32)
        val left = (cx - half).coerceIn(0, w - 2)
        val top = (cy - half).coerceIn(0, h - 2)
        val rectW = (half * 2).coerceAtMost(w - left)
        val rectH = (half * 2).coerceAtMost(h - top)

        activeMeteringRect = MeteringRectangle(left, top, rectW, rectH, MeteringRectangle.METERING_WEIGHT_MAX - 1)
        currentState = currentState.copy(focusDistance = null, aeAfLocked = lockAeAf)

        bgHandler?.post {
            val device = cameraDevice ?: return@post
            val session = captureSession ?: return@post
            val preview = previewSurface ?: return@post
            runCatching {
                val builder = device.createCaptureRequest(
                    if (isRecordingSession) CameraDevice.TEMPLATE_RECORD else CameraDevice.TEMPLATE_PREVIEW
                ).apply {
                    addTarget(preview)
                    if (isRecordingSession) videoRecordSurface?.let { addTarget(it) }
                    applyManualParams(this, currentState)
                    set(CaptureRequest.CONTROL_AF_TRIGGER, CameraMetadata.CONTROL_AF_TRIGGER_START)
                }
                session.capture(builder.build(), null, bgHandler)
                applyRepeatingPreview()
            }
        }
    }

    fun switchExtensionMode(mode: ExtensionMode) {
        if (mode == activeExtensionMode || isRecordingSession) return
        activeExtensionMode = mode

        bgHandler?.post {
            closeActiveSessions()
            if (mode == ExtensionMode.OFF) {
                createSession(includeRaw = capabilities.supportsRaw)
                onStatusMessage("MJ Cam Pro Ready")
            } else {
                createExtensionSession(mode)
            }
        }
    }

    fun capturePhoto() {
        bgHandler?.post {
            when {
                activeExtensionMode != ExtensionMode.OFF -> captureExtensionPhoto()
                currentState.rawBurstStack && capabilities.supportsRaw && rawReader != null -> captureRawBurstStack()
                else -> captureSinglePhoto()
            }
        }
    }

    fun startVideoRecording() {
        val device = cameraDevice ?: return
        val preview = previewSurface ?: return
        if (isRecordingSession) return

        val state = currentState
        if (state.videoFps == VideoFps.FPS_120) {
            startHighSpeed120Recording(device, preview, state)
        } else {
            startStandardVideoRecording(device, preview, state)
        }
    }

    private fun startHighSpeed120Recording(device: CameraDevice, preview: Surface, state: CameraUiState) {
        val chars = characteristics ?: return
        val hsConfig = pickHighSpeed120Config(chars)
        if (hsConfig == null) {
            onStatusMessage("120fps HS not supported on this lens")
            return
        }
        val (hsSize, hsRange) = hsConfig
        val orientHint = computeRecordingOrientationHint(state.lockLandscape169)

        bgHandler?.post {
            try {
                closeActiveSessions()
                activeExtensionMode = ExtensionMode.OFF

                val (recSurface, routedMic) = videoRecorder.prepare(
                    videoSize = hsSize,
                    fps = 120,
                    slatePrefix = state.slate.filePrefix(),
                    profileTag = state.videoProfile.label,
                    resTag = "${hsSize.height}pHS",
                    enableHlg10 = false,
                    bitrateBps = state.videoBitrate.bps,
                    orientationHint = orientHint,
                    recordAudio = false,
                    useUnprocessedMic = false,
                    preferredAudioDeviceId = -1
                )
                videoRecordSurface = recSurface
                activeHighSpeedRange = hsRange
                onAudioRouted(routedMic)

                val config = SessionConfiguration(
                    SessionConfiguration.SESSION_HIGH_SPEED,
                    listOf(OutputConfiguration(preview), OutputConfiguration(recSurface)),
                    cameraExecutor,
                    object : CameraCaptureSession.StateCallback() {
                        override fun onConfigured(session: CameraCaptureSession) {
                            captureSession = session
                            isRecordingSession = true
                            isHighSpeedSession = true
                            applyRepeatingPreview()
                            try {
                                videoRecorder.start()
                                onStatusMessage("REC 120fps HS ${hsSize.width}x${hsSize.height} ${state.videoProfile.label}")
                            } catch (e: Exception) {
                                isRecordingSession = false
                                isHighSpeedSession = false
                                activeHighSpeedRange = null
                                videoRecorder.release()
                                onStatusMessage("120fps start failed: ${e.message}")
                                createSession(includeRaw = capabilities.supportsRaw)
                            }
                        }

                        override fun onConfigureFailed(session: CameraCaptureSession) {
                            isRecordingSession = false
                            isHighSpeedSession = false
                            activeHighSpeedRange = null
                            videoRecorder.release()
                            onStatusMessage("120fps HS session rejected")
                            createSession(includeRaw = capabilities.supportsRaw)
                        }
                    }
                )
                device.createCaptureSession(config)
            } catch (e: Exception) {
                isRecordingSession = false
                isHighSpeedSession = false
                activeHighSpeedRange = null
                videoRecorder.release()
                onStatusMessage("120fps error: ${e.message}")
                createSession(includeRaw = capabilities.supportsRaw)
            }
        }
    }

    private fun startStandardVideoRecording(device: CameraDevice, preview: Surface, state: CameraUiState) {
        val chars = characteristics ?: return
        val (videoSize, actualFps) = pickVideoSizeAndFps(chars, state.videoResolution, state.videoFps.fps)
        val useHlg10 = state.videoProfile == VideoProfile.HLG10 && capabilities.supportsHlg10
        val profileTag = if (useHlg10) "HLG10" else state.videoProfile.label
        val orientHint = computeRecordingOrientationHint(state.lockLandscape169)

        bgHandler?.post {
            try {
                closeActiveSessions()
                activeExtensionMode = ExtensionMode.OFF
                isHighSpeedSession = false
                activeHighSpeedRange = null

                val (recSurface, routedMic) = videoRecorder.prepare(
                    videoSize = videoSize,
                    fps = actualFps,
                    slatePrefix = state.slate.filePrefix(),
                    profileTag = profileTag,
                    resTag = state.videoResolution.shortLabel.replace(" ", ""),
                    enableHlg10 = useHlg10,
                    bitrateBps = state.videoBitrate.bps,
                    orientationHint = orientHint,
                    recordAudio = true,
                    useUnprocessedMic = state.unprocessedAudio,
                    preferredAudioDeviceId = state.selectedAudioDeviceId
                )
                videoRecordSurface = recSurface
                onAudioRouted(routedMic)

                val previewOut = OutputConfiguration(preview)
                val recordOut = OutputConfiguration(recSurface)

                if (useHlg10) {
                    recordOut.dynamicRangeProfile = DynamicRangeProfiles.HLG10
                    val profiles = chars.get(CameraCharacteristics.REQUEST_AVAILABLE_DYNAMIC_RANGE_PROFILES)
                    val constraints = profiles?.getProfileCaptureRequestConstraints(DynamicRangeProfiles.HLG10) ?: emptySet()
                    previewOut.dynamicRangeProfile =
                        if (DynamicRangeProfiles.STANDARD in constraints) DynamicRangeProfiles.STANDARD
                        else DynamicRangeProfiles.HLG10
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
                                onStatusMessage("REC ${videoSize.width}x${videoSize.height} ${actualFps}p $profileTag | $routedMic")
                            } catch (e: Exception) {
                                isRecordingSession = false
                                videoRecorder.release()
                                onStatusMessage("Record start failed: ${e.message}")
                                createSession(includeRaw = capabilities.supportsRaw)
                            }
                        }

                        override fun onConfigureFailed(session: CameraCaptureSession) {
                            isRecordingSession = false
                            videoRecorder.release()
                            onStatusMessage("Session rejected ${videoSize.width}x${videoSize.height} ${actualFps}p")
                            createSession(includeRaw = capabilities.supportsRaw)
                        }
                    }
                )
                device.createCaptureSession(config)
            } catch (e: Exception) {
                isRecordingSession = false
                videoRecorder.release()
                onStatusMessage("Video setup error: ${e.message}")
                createSession(includeRaw = capabilities.supportsRaw)
            }
        }
    }

    fun stopVideoRecording() {
        if (!isRecordingSession) return
        bgHandler?.post {
            isRecordingSession = false
            isHighSpeedSession = false
            activeHighSpeedRange = null
            runCatching { captureSession?.stopRepeating() }
            runCatching { captureSession?.abortCaptures() }

            val saved = videoRecorder.stopAndFinalize()
            videoRecordSurface = null

            onStatusMessage(if (saved) "Saved Take ${currentState.slate.take} to DCIM/MJCam" else "Clip too short (discarded)")
            createSession(includeRaw = capabilities.supportsRaw)
        }
    }

    fun stop() {
        if (isRecordingSession) {
            isRecordingSession = false
            isHighSpeedSession = false
            activeHighSpeedRange = null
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

    private fun computeRecordingOrientationHint(lockLandscape169: Boolean): Int {
        if (lockLandscape169) return 0
        val sensorOrient = characteristics?.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 90
        return if (activeIsFront) {
            (sensorOrient + displayRotationDeg) % 360
        } else {
            (sensorOrient - displayRotationDeg + 360) % 360
        }
    }

    private fun computeJpegOrientation(): Int {
        val sensorOrient = characteristics?.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 90
        return if (activeIsFront) {
            (sensorOrient + displayRotationDeg) % 360
        } else {
            (sensorOrient - displayRotationDeg + 360) % 360
        }
    }

    private fun exifOrientationFromDegrees(deg: Int): Int = when (deg) {
        90 -> ExifInterface.ORIENTATION_ROTATE_90
        180 -> ExifInterface.ORIENTATION_ROTATE_180
        270 -> ExifInterface.ORIENTATION_ROTATE_270
        else -> ExifInterface.ORIENTATION_NORMAL
    }

    private fun setupImageReaders(chars: CameraCharacteristics) {
        val map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP) ?: return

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
                    rawSize.width, rawSize.height, ImageFormat.RAW_SENSOR, 10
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

    private fun createSession(includeRaw: Boolean) {
        val device = cameraDevice ?: return
        val preview = previewSurface ?: return
        if (!preview.isValid) return

        val outputs = mutableListOf(OutputConfiguration(preview))
        jpegReader?.surface?.let { outputs.add(OutputConfiguration(it)) }
        if (includeRaw) {
            rawReader?.surface?.let { outputs.add(OutputConfiguration(it)) }
        }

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
                    if (includeRaw) {
                        // Fallback cleanly to preview + JPEG if 3-stream RAW combo rejected
                        createSession(includeRaw = false)
                    } else {
                        onStatusMessage("Camera session failed")
                    }
                }
            }
        )
        runCatching {
            device.createCaptureSession(config)
        }.onFailure { err ->
            if (includeRaw) {
                createSession(includeRaw = false)
            } else {
                onStatusMessage("Session error: ${err.message}")
            }
        }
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

        val config = ExtensionSessionConfiguration(
            extType,
            listOf(OutputConfiguration(preview), OutputConfiguration(jpegSurf)),
            cameraExecutor,
            object : CameraExtensionSession.StateCallback() {
                override fun onConfigured(session: CameraExtensionSession) {
                    extensionSession = session
                    applyExtensionPreview()
                    onStatusMessage("Pixel ${mode.label} Active")
                }
                override fun onConfigureFailed(session: CameraExtensionSession) {
                    activeExtensionMode = ExtensionMode.OFF
                    onStatusMessage("${mode.label} unsupported, back to Pro")
                    createSession(includeRaw = capabilities.supportsRaw)
                }
            }
        )
        runCatching { device.createExtensionSession(config) }.onFailure {
            activeExtensionMode = ExtensionMode.OFF
            createSession(includeRaw = capabilities.supportsRaw)
        }
    }

    private fun applyRepeatingPreview() {
        val device = cameraDevice ?: return
        val session = captureSession ?: return
        val preview = previewSurface ?: return
        if (!preview.isValid) return
        val state = currentState

        runCatching {
            val template = if (isRecordingSession) CameraDevice.TEMPLATE_RECORD else CameraDevice.TEMPLATE_PREVIEW
            val builder = device.createCaptureRequest(template).apply {
                addTarget(preview)
                if (isRecordingSession) videoRecordSurface?.let { addTarget(it) }
                applyManualParams(this, state)
            }

            if (isHighSpeedSession && session is CameraConstrainedHighSpeedCaptureSession) {
                val burstList = session.createHighSpeedRequestList(builder.build())
                session.setRepeatingBurst(burstList, null, bgHandler)
            } else {
                session.setRepeatingRequest(builder.build(), null, bgHandler)
            }
        }
    }

    private fun applyExtensionPreview() {
        val device = cameraDevice ?: return
        val extSession = extensionSession ?: return
        val preview = previewSurface ?: return
        runCatching {
            val builder = device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                addTarget(preview)
                set(CaptureRequest.CONTROL_ZOOM_RATIO, currentState.zoomRatio.coerceIn(capabilities.minZoom, capabilities.maxZoom))
            }
            extSession.setRepeatingRequest(builder.build(), cameraExecutor, object : CameraExtensionSession.ExtensionCaptureCallback() {})
        }
    }

    private fun captureSinglePhoto() {
        val device = cameraDevice ?: return
        val session = captureSession ?: return
        val jpegSurf = jpegReader?.surface ?: return
        val state = currentState

        runCatching {
            val captureBuilder = device.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE).apply {
                addTarget(jpegSurf)
                if (state.captureRaw && capabilities.supportsRaw) {
                    rawReader?.surface?.let { addTarget(it) }
                }
                applyManualParams(this, state)
                set(CaptureRequest.JPEG_QUALITY, 98.toByte())
                set(CaptureRequest.JPEG_ORIENTATION, computeJpegOrientation())
            }

            session.capture(captureBuilder.build(), object : CameraCaptureSession.CaptureCallback() {
                override fun onCaptureCompleted(session: CameraCaptureSession, request: CaptureRequest, result: TotalCaptureResult) {
                    if (state.captureRaw && capabilities.supportsRaw) {
                        val ts = result.get(CaptureResult.SENSOR_TIMESTAMP) ?: return
                        synchronized(rawLock) {
                            pendingRawResults[ts] = result
                            tryFlushDngLocked(ts)
                        }
                    }
                }
            }, bgHandler)
        }.onFailure { onStatusMessage("Capture failed: ${it.message}") }
    }

    private fun captureExtensionPhoto() {
        val device = cameraDevice ?: return
        val extSession = extensionSession ?: return
        val jpegSurf = jpegReader?.surface ?: return
        runCatching {
            val builder = device.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE).apply {
                addTarget(jpegSurf)
                set(CaptureRequest.CONTROL_ZOOM_RATIO, currentState.zoomRatio.coerceIn(capabilities.minZoom, capabilities.maxZoom))
                set(CaptureRequest.JPEG_QUALITY, 98.toByte())
                set(CaptureRequest.JPEG_ORIENTATION, computeJpegOrientation())
            }
            extSession.capture(builder.build(), cameraExecutor, object : CameraExtensionSession.ExtensionCaptureCallback() {
                override fun onCaptureProcessProgressed(session: CameraExtensionSession, request: CaptureRequest, progress: Int) {
                    onStatusMessage("${activeExtensionMode.label}: $progress%")
                }
                override fun onCaptureFailed(session: CameraExtensionSession, request: CaptureRequest) {
                    onStatusMessage("${activeExtensionMode.label} failed")
                }
            })
        }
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
        val orient = computeJpegOrientation()
        runCatching {
            val requests = (0 until burstTargetCount).map { index ->
                device.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE).apply {
                    addTarget(rawSurf)
                    if (index == 0) addTarget(jpegSurf)
                    applyManualParams(this, state)
                    set(CaptureRequest.JPEG_QUALITY, 96.toByte())
                    set(CaptureRequest.JPEG_ORIENTATION, orient)
                }.build()
            }

            session.captureBurst(requests, object : CameraCaptureSession.CaptureCallback() {
                override fun onCaptureCompleted(session: CameraCaptureSession, request: CaptureRequest, result: TotalCaptureResult) {
                    synchronized(rawLock) {
                        if (burstRefResult == null) {
                            burstRefResult = result
                            tryFinalizeBurstLocked()
                        }
                    }
                }
            }, bgHandler)
        }.onFailure {
            isBurstInProgress = false
            onStatusMessage("RAW+ burst failed: ${it.message}")
        }
    }

    private fun handleBurstRawImage(image: Image) {
        synchronized(rawLock) {
            if (!isBurstInProgress) { image.close(); return }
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

        onStatusMessage("Stacking $burstTargetCount RAW frames in C++...")
        cameraExecutor.execute {
            try {
                val first = frames.first()
                val w = first.width; val h = first.height
                val rowStride = first.planes[0].rowStride
                val directBuffers = frames.map { it.planes[0].buffer }.toTypedArray()
                val stackedBuffer = ByteBuffer.allocateDirect(w * h * 2).order(ByteOrder.LITTLE_ENDIAN)

                RawStackerNative.stackRawFrames(directBuffers, w, h, rowStride, stackedBuffer)
                stackedBuffer.rewind()
                saveStackedDngToMediaStore(stackedBuffer, Size(w, h), refResult)
                onStatusMessage("Saved RAW+ 6x DNG")
            } catch (e: Exception) {
                onStatusMessage("RAW+ stack error: ${e.message}")
            } finally {
                frames.forEach { it.close() }
            }
        }
    }

    private fun chooseSafeFpsRange(requestedFps: Int): Range<Int>? {
        if (availableFpsRanges.isEmpty()) return null
        val target = requestedFps.coerceAtMost(60)
        return availableFpsRanges.firstOrNull { it.lower == target && it.upper == target }
            ?: availableFpsRanges.firstOrNull { it.upper == target }
            ?: availableFpsRanges.firstOrNull { it.lower == 30 && it.upper == 30 }
            ?: availableFpsRanges.maxByOrNull { it.upper }
    }

    private fun applyManualParams(builder: CaptureRequest.Builder, state: CameraUiState) {
        builder.set(CaptureRequest.CONTROL_MODE, CameraMetadata.CONTROL_MODE_AUTO)

        val clampedZoom = state.zoomRatio.coerceIn(capabilities.minZoom, capabilities.maxZoom)
        builder.set(CaptureRequest.CONTROL_ZOOM_RATIO, clampedZoom)

        builder.set(
            CaptureRequest.FLASH_MODE,
            if (state.torchOn && !activeIsFront) CameraMetadata.FLASH_MODE_TORCH else CameraMetadata.FLASH_MODE_OFF
        )

        if (state.captureType == CaptureType.VIDEO) {
            if (isHighSpeedSession && activeHighSpeedRange != null) {
                builder.set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, activeHighSpeedRange!!)
                if (CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_OFF in availableStabModes) {
                    builder.set(CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE, CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_OFF)
                }
            } else {
                chooseSafeFpsRange(state.videoFps.fps)?.let {
                    builder.set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, it)
                }

                val desiredStab = when (state.stabilization) {
                    StabilizationMode.OFF -> CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_OFF
                    StabilizationMode.STANDARD -> CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_ON
                    StabilizationMode.CINEMA -> CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_PREVIEW_STABILIZATION
                }
                val safeStab = when {
                    desiredStab in availableStabModes -> desiredStab
                    CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_ON in availableStabModes && state.stabilization != StabilizationMode.OFF ->
                        CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_ON
                    CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_OFF in availableStabModes ->
                        CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_OFF
                    else -> null
                }
                safeStab?.let { builder.set(CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE, it) }
            }

            if (capabilities.supportsTonemapCurve && state.videoProfile != VideoProfile.HLG10) {
                when (state.videoProfile) {
                    VideoProfile.RAW_LOG -> {
                        builder.set(CaptureRequest.TONEMAP_MODE, CameraMetadata.TONEMAP_MODE_CONTRAST_CURVE)
                        builder.set(CaptureRequest.TONEMAP_CURVE, rawLogCurve100)
                    }
                    VideoProfile.LOG -> {
                        builder.set(CaptureRequest.TONEMAP_MODE, CameraMetadata.TONEMAP_MODE_CONTRAST_CURVE)
                        builder.set(CaptureRequest.TONEMAP_CURVE, logCurve64)
                    }
                    VideoProfile.FLAT -> {
                        builder.set(CaptureRequest.TONEMAP_MODE, CameraMetadata.TONEMAP_MODE_CONTRAST_CURVE)
                        builder.set(CaptureRequest.TONEMAP_CURVE, flatCurve14)
                    }
                    else -> builder.set(CaptureRequest.TONEMAP_MODE, CameraMetadata.TONEMAP_MODE_HIGH_QUALITY)
                }
            }

            val rawBypass = state.videoProfile == VideoProfile.RAW_LOG || state.deSharpen
            if (rawBypass) {
                if (capabilities.supportsEdgeOff) {
                    builder.set(CaptureRequest.EDGE_MODE, CameraMetadata.EDGE_MODE_OFF)
                }
                if (state.videoProfile == VideoProfile.RAW_LOG && capabilities.supportsNrOff) {
                    builder.set(CaptureRequest.NOISE_REDUCTION_MODE, CameraMetadata.NOISE_REDUCTION_MODE_OFF)
                } else if (capabilities.supportsMinimalNr) {
                    builder.set(CaptureRequest.NOISE_REDUCTION_MODE, CameraMetadata.NOISE_REDUCTION_MODE_MINIMAL)
                }
                if (state.videoProfile == VideoProfile.RAW_LOG && capabilities.supportsAberrationOff) {
                    builder.set(
                        CaptureRequest.COLOR_CORRECTION_ABERRATION_MODE,
                        CameraMetadata.COLOR_CORRECTION_ABERRATION_MODE_OFF
                    )
                }
            }
        }

        val forceManualForAngle = state.captureType == CaptureType.VIDEO && state.shutterAngleLock
        if (state.mode == ShootMode.AUTO && !forceManualForAngle) {
            builder.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_ON)
            builder.set(CaptureRequest.CONTROL_AE_LOCK, state.aeAfLocked)
            builder.set(CaptureRequest.CONTROL_AE_EXPOSURE_COMPENSATION, state.evIndex.coerceIn(capabilities.minEv, capabilities.maxEv))
            activeMeteringRect?.let { builder.set(CaptureRequest.CONTROL_AE_REGIONS, arrayOf(it)) }
        } else {
            builder.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_OFF)
            builder.set(CaptureRequest.SENSOR_SENSITIVITY, state.iso.coerceIn(capabilities.minIso, capabilities.maxIso))
            val maxFrameExpNs = if (state.captureType == CaptureType.VIDEO) {
                (1_000_000_000L / state.videoFps.fps.toLong()).coerceAtLeast(capabilities.minExposureNs)
            } else {
                capabilities.maxExposureNs
            }
            val exp = state.effectiveShutterNs.coerceIn(
                capabilities.minExposureNs,
                minOf(capabilities.maxExposureNs, maxFrameExpNs)
            )
            builder.set(CaptureRequest.SENSOR_EXPOSURE_TIME, exp)
        }

        val focusDist = state.focusDistance
        if (focusDist == null || capabilities.minFocusDistance <= 0f || clampedZoom < 0.95f) {
            val afMode = if (state.aeAfLocked) {
                CameraMetadata.CONTROL_AF_MODE_AUTO
            } else if (state.captureType == CaptureType.VIDEO) {
                CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_VIDEO
            } else {
                CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_PICTURE
            }
            builder.set(CaptureRequest.CONTROL_AF_MODE, afMode)
            activeMeteringRect?.let { builder.set(CaptureRequest.CONTROL_AF_REGIONS, arrayOf(it)) }
        } else {
            builder.set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_OFF)
            builder.set(CaptureRequest.LENS_FOCUS_DISTANCE, focusDist.coerceIn(0f, capabilities.minFocusDistance))
        }

        if (state.wbKelvin <= 0) {
            builder.set(CaptureRequest.CONTROL_AWB_MODE, CameraMetadata.CONTROL_AWB_MODE_AUTO)
        } else {
            builder.set(CaptureRequest.CONTROL_AWB_MODE, CameraMetadata.CONTROL_AWB_MODE_OFF)
            builder.set(CaptureRequest.COLOR_CORRECTION_MODE, CameraMetadata.COLOR_CORRECTION_MODE_TRANSFORM_MATRIX)
            builder.set(CaptureRequest.COLOR_CORRECTION_GAINS, kelvinToRggb(state.wbKelvin, state.wbTint))
        }
    }

    private fun buildLogTonemapCurve(strength: Double, toeLift: Double): TonemapCurve {
        val count = 32
        val pts = FloatArray(count * 2)
        val denom = ln(strength)
        for (i in 0 until count) {
            val x = i.toDouble() / (count - 1).toDouble()
            val logVal = ln(1.0 + (strength - 1.0) * x) / denom
            val y = (toeLift + (1.0 - toeLift) * logVal).coerceIn(0.0, 1.0)
            pts[i * 2] = x.toFloat()
            pts[i * 2 + 1] = y.toFloat()
        }
        return TonemapCurve(pts, pts, pts)
    }

    private fun pickHighSpeed120Config(chars: CameraCharacteristics): Pair<Size, Range<Int>>? {
        val map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP) ?: return null
        val hsSizes = runCatching { map.highSpeedVideoSizes?.toList().orEmpty() }.getOrDefault(emptyList())
        if (hsSizes.isEmpty()) return null

        val candidates = hsSizes.mapNotNull { sz ->
            val ranges = runCatching { map.getHighSpeedVideoFpsRangesFor(sz)?.toList().orEmpty() }
                .getOrDefault(emptyList())
            val bestRange = ranges.firstOrNull { it.lower == 120 && it.upper == 120 }
                ?: ranges.firstOrNull { it.upper == 120 }
                ?: ranges.firstOrNull { it.upper > 120 }
            if (bestRange != null) sz to bestRange else null
        }
        if (candidates.isEmpty()) return null

        return candidates.firstOrNull { it.first.width == 1920 && it.first.height == 1080 }
            ?: candidates.filter { it.first.width <= 1920 }.maxByOrNull { it.first.width * it.first.height }
            ?: candidates.maxByOrNull { it.first.width * it.first.height }
    }

    private fun pickVideoSizeAndFps(chars: CameraCharacteristics, res: VideoResolution, requestedFps: Int): Pair<Size, Int> {
        val map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
            ?: return Size(1920, 1080) to requestedFps.coerceAtMost(60)
        val sizes = map.getOutputSizes(MediaRecorder::class.java)?.toList().orEmpty()
        val maxDurationForFps = (1_050_000_000L / requestedFps.coerceAtLeast(1))

        fun supportsFps(sz: Size): Boolean {
            val minDur = runCatching { map.getOutputMinFrameDuration(MediaRecorder::class.java, sz) }.getOrDefault(0L)
            return minDur <= 0L || minDur <= maxDurationForFps
        }

        return when (res) {
            VideoResolution.HD_1080 -> {
                val sz = sizes.firstOrNull { it.width == 1920 && it.height == 1080 } ?: Size(1920, 1080)
                sz to requestedFps
            }
            VideoResolution.UHD_4K -> {
                val uhd = sizes.firstOrNull { it.width == 3840 && it.height == 2160 }
                if (uhd != null && supportsFps(uhd)) {
                    uhd to requestedFps
                } else if (uhd != null) {
                    uhd to requestedFps.coerceAtMost(30)
                } else {
                    Size(1920, 1080) to requestedFps
                }
            }
            VideoResolution.OPEN_GATE -> {
                val fourByThree = sizes.filter {
                    it.width > it.height &&
                        abs((it.width.toFloat() / it.height) - (4f / 3f)) < 0.08f &&
                        it.width <= 4096
                }
                val matchAtFps = fourByThree.filter { supportsFps(it) }
                    .maxByOrNull { it.width * it.height }
                if (matchAtFps != null) {
                    matchAtFps to requestedFps
                } else {
                    val largestOpenGate = fourByThree.maxByOrNull { it.width * it.height }
                        ?: sizes.firstOrNull { it.width == 3840 && it.height == 2160 }
                        ?: Size(1920, 1080)
                    largestOpenGate to requestedFps.coerceAtMost(30)
                }
            }
        }
    }

    private fun tryFlushDngLocked(timestamp: Long) {
        val img = pendingRawImages[timestamp] ?: return
        val res = pendingRawResults[timestamp] ?: return
        pendingRawImages.remove(timestamp); pendingRawResults.remove(timestamp)
        try {
            saveDngToMediaStore(img, res)
            onStatusMessage("Saved DNG + JPG")
        } catch (e: Exception) {
            onStatusMessage("DNG save error: ${e.message}")
        } finally {
            img.close()
        }
    }

    private fun saveJpegToMediaStore(bytes: ByteArray) {
        val stamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
        val values = ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, "${currentState.slate.filePrefix()}_$stamp.jpg")
            put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
            put(MediaStore.Images.Media.RELATIVE_PATH, "${Environment.DIRECTORY_DCIM}/MJCam")
        }
        val uri = context.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values) ?: return
        context.contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
        if (!currentState.captureRaw || activeExtensionMode != ExtensionMode.OFF) onStatusMessage("Saved JPG")
    }

    private fun saveDngToMediaStore(image: Image, result: TotalCaptureResult) {
        val chars = characteristics ?: return
        val stamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
        val values = ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, "${currentState.slate.filePrefix()}_$stamp.dng")
            put(MediaStore.Images.Media.MIME_TYPE, "image/x-adobe-dng")
            put(MediaStore.Images.Media.RELATIVE_PATH, "${Environment.DIRECTORY_DCIM}/MJCam")
        }
        val uri = context.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values) ?: return
        context.contentResolver.openOutputStream(uri)?.use { out ->
            DngCreator(chars, result).use { creator ->
                creator.setOrientation(exifOrientationFromDegrees(computeJpegOrientation()))
                creator.writeImage(out, image)
            }
        }
    }

    private fun saveStackedDngToMediaStore(rawBuffer: ByteBuffer, size: Size, result: TotalCaptureResult) {
        val chars = characteristics ?: return
        val stamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
        val values = ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, "${currentState.slate.filePrefix()}_STACK6_$stamp.dng")
            put(MediaStore.Images.Media.MIME_TYPE, "image/x-adobe-dng")
            put(MediaStore.Images.Media.RELATIVE_PATH, "${Environment.DIRECTORY_DCIM}/MJCam")
        }
        val uri = context.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values) ?: return
        context.contentResolver.openOutputStream(uri)?.use { out ->
            DngCreator(chars, result).use { creator ->
                creator.setOrientation(exifOrientationFromDegrees(computeJpegOrientation()))
                creator.writeByteBuffer(out, size, rawBuffer, 0L)
            }
        }
    }

    private fun extractCapabilities(c: CameraCharacteristics): CameraCapabilities {
        val isoRange = c.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE)
        val expRange = c.get(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE)
        val zoomRange = c.get(CameraCharacteristics.CONTROL_ZOOM_RATIO_RANGE)
        val evRange = c.get(CameraCharacteristics.CONTROL_AE_COMPENSATION_RANGE)
        val evStep = c.get(CameraCharacteristics.CONTROL_AE_COMPENSATION_STEP)?.toFloat() ?: 0.1667f
        val minFocus = c.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE) ?: 0f
        val aperture = c.get(CameraCharacteristics.LENS_INFO_AVAILABLE_APERTURES)?.firstOrNull() ?: 1.9f
        val caps = c.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES)?.toSet() ?: emptySet()
        val dynProfiles = c.get(CameraCharacteristics.REQUEST_AVAILABLE_DYNAMIC_RANGE_PROFILES)?.supportedProfiles ?: emptySet()
        val tonemapModes = c.get(CameraCharacteristics.TONEMAP_AVAILABLE_TONE_MAP_MODES)?.toSet() ?: emptySet()
        val edgeModes = c.get(CameraCharacteristics.EDGE_AVAILABLE_EDGE_MODES)?.toSet() ?: emptySet()
        val nrModes = c.get(CameraCharacteristics.NOISE_REDUCTION_AVAILABLE_NOISE_REDUCTION_MODES)?.toSet() ?: emptySet()
        val abModes = c.get(CameraCharacteristics.COLOR_CORRECTION_AVAILABLE_ABERRATION_MODES)?.toSet() ?: emptySet()
        val hs120 = pickHighSpeed120Config(c)
        val extSupported = runCatching {
            cameraManager.getCameraExtensionCharacteristics(logicalBackId).supportedExtensions
        }.getOrDefault(emptyList())

        return CameraCapabilities(
            minIso = isoRange?.lower ?: 50,
            maxIso = isoRange?.upper ?: 6400,
            minExposureNs = expRange?.lower ?: 100_000L,
            maxExposureNs = expRange?.upper ?: 4_000_000_000L,
            minFocusDistance = minFocus,
            aperture = aperture,
            minZoom = zoomRange?.lower ?: 1f,
            maxZoom = zoomRange?.upper ?: 8f,
            minEv = evRange?.lower ?: -12,
            maxEv = evRange?.upper ?: 12,
            evStep = evStep,
            supportsRaw = CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_RAW in caps,
            supportsHlg10 = DynamicRangeProfiles.HLG10 in dynProfiles,
            supportsTonemapCurve = CameraMetadata.TONEMAP_MODE_CONTRAST_CURVE in tonemapModes,
            supportsEdgeOff = CameraMetadata.EDGE_MODE_OFF in edgeModes,
            supportsNrOff = CameraMetadata.NOISE_REDUCTION_MODE_OFF in nrModes,
            supportsMinimalNr = CameraMetadata.NOISE_REDUCTION_MODE_MINIMAL in nrModes,
            supportsAberrationOff = CameraMetadata.COLOR_CORRECTION_ABERRATION_MODE_OFF in abModes,
            supportsHighSpeed120 = (CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_CONSTRAINED_HIGH_SPEED_VIDEO in caps) && hs120 != null,
            highSpeed120Label = hs120?.first?.let { "${it.height}p" } ?: "1080p",
            supportsUnprocessedAudio = videoRecorder.supportsUnprocessedAudio,
            supportsNightExtension = CameraExtensionCharacteristics.EXTENSION_NIGHT in extSupported,
            supportsHdrExtension = CameraExtensionCharacteristics.EXTENSION_HDR in extSupported,
            hasFrontCamera = frontCameraId != null
        )
    }

    private fun kelvinToRggb(kelvin: Int, tint: Int): RggbChannelVector {
        val temp = kelvin / 100.0
        val r = if (temp <= 66.0) 255.0 else 329.698727446 * (temp - 60.0).pow(-0.1332047592)
        val g = if (temp <= 66.0) 99.4708025861 * ln(temp) - 161.1195681661 else 288.1221695283 * (temp - 60.0).pow(-0.0755148492)
        val b = when {
            temp >= 66.0 -> 255.0
            temp <= 19.0 -> 0.0
            else -> 138.5177312231 * ln(temp - 10.0) - 305.0447927307
        }
        val rC = r.coerceIn(1.0, 255.0); val gC = g.coerceIn(1.0, 255.0); val bC = b.coerceIn(1.0, 255.0)
        val rGain = (gC / rC).toFloat().coerceIn(0.6f, 3.5f)
        val bGain = (gC / bC).toFloat().coerceIn(0.6f, 3.5f)
        val gScale = (1.0f - (tint / 150.0f)).coerceIn(0.65f, 1.40f)
        return RggbChannelVector(rGain, gScale, gScale, bGain)
    }
}
''',

    "app/src/main/java/com/pixelprocam/app/ui/BlackmagicCameraUi.kt": r'''package com.pixelprocam.app.ui

import android.content.res.Configuration
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalConfiguration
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
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.abs

private val BmdBg = Color(0xFF0A0A0C)
private val BmdPanel = Color(0xE6141518)
private val BmdTile = Color(0xCC1C1E22)
private val BmdBorder = Color(0xFF2E3138)
private val BmdAccent = Color(0xFFE5A93C)
private val BmdRecRed = Color(0xFFE52E2E)
private val BmdGreen = Color(0xFF2ED573)

@Composable
fun BlackmagicCameraApp(
    state: CameraUiState,
    capabilities: CameraCapabilities,
    displayRotationDeg: Int,
    activeLut: CubeLut?,
    histogramBins: FloatArray,
    audioLevelNorm: Float,
    remainingSeconds: Long,
    audioInputs: List<AudioInputOption>,
    mediaItems: List<MediaClipItem>,
    lastCrashLog: String?,
    onCopyCrash: (String) -> Unit,
    onDismissCrash: () -> Unit,
    onSurfaceReady: (android.view.Surface) -> Unit,
    onHistogramUpdate: (FloatArray) -> Unit,
    onStateChange: (CameraUiState) -> Unit,
    onSwitchLens: (LensChoice) -> Unit,
    onTouchFocus: (Float, Float, Boolean) -> Unit,
    onSavePreset: (ShootMode) -> Unit,
    onLoadPreset: (ShootMode) -> Unit,
    onShutterClick: () -> Unit,
    onToggleRecording: () -> Unit,
    onExtensionChange: (ExtensionMode) -> Unit,
    onCycleLut: () -> Unit,
    onImportCubeLut: () -> Unit,
    onRefreshMedia: () -> Unit,
    onOpenMedia: (MediaClipItem) -> Unit,
    onDeleteMedia: (MediaClipItem) -> Unit
) {
    val isLandscape = LocalConfiguration.current.orientation == Configuration.ORIENTATION_LANDSCAPE

    var rackTarget by remember { mutableStateOf<Float?>(null) }
    val animatedFocus by animateFloatAsState(
        targetValue = rackTarget ?: (state.focusDistance ?: 0f),
        animationSpec = tween(durationMillis = 700),
        label = "rackFocus"
    )
    LaunchedEffect(animatedFocus, rackTarget) {
        if (rackTarget != null) {
            onStateChange(state.copy(focusDistance = animatedFocus))
            if (abs(animatedFocus - rackTarget!!) < 0.02f) {
                rackTarget = null
            }
        }
    }

    var recTicks by remember { mutableIntStateOf(0) }
    var timeOfDay by remember { mutableStateOf("00:00:00:00") }
    LaunchedEffect(state.isRecording, state.videoFps) {
        if (state.isRecording) {
            recTicks = 0
            while (true) {
                delay(100L)
                recTicks++
            }
        } else {
            val fmt = SimpleDateFormat("HH:mm:ss", Locale.US)
            while (true) {
                timeOfDay = "${fmt.format(Date())}:00"
                delay(500L)
            }
        }
    }
    val timecodeText = if (state.isRecording) {
        val totalSec = recTicks / 10
        val frames = ((recTicks % 10) * state.videoFps.fps.coerceAtMost(60)) / 10
        "%02d:%02d:%02d:%02d".format(totalSec / 3600, (totalSec % 3600) / 60, totalSec % 60, frames)
    } else {
        timeOfDay
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(BmdBg)
            .statusBarsPadding()
            .navigationBarsPadding()
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .pointerInput(state.activeTab) {
                    if (state.activeTab != AppTab.CAMERA) return@pointerInput
                    detectTapGestures(
                        onTap = { offset ->
                            if (state.activePalette != ActivePalette.NONE) {
                                onStateChange(state.copy(activePalette = ActivePalette.NONE))
                            } else {
                                val nx = (offset.x / size.width.coerceAtLeast(1)).coerceIn(0f, 1f)
                                val ny = (offset.y / size.height.coerceAtLeast(1)).coerceIn(0f, 1f)
                                onTouchFocus(nx, ny, false)
                            }
                        },
                        onLongPress = { offset ->
                            val nx = (offset.x / size.width.coerceAtLeast(1)).coerceIn(0f, 1f)
                            val ny = (offset.y / size.height.coerceAtLeast(1)).coerceIn(0f, 1f)
                            onTouchFocus(nx, ny, true)
                        }
                    )
                }
                .pointerInput(state.activeTab, state.hudVisible) {
                    if (state.activeTab != AppTab.CAMERA) return@pointerInput
                    var accumY = 0f
                    detectVerticalDragGestures(
                        onDragEnd = { accumY = 0f },
                        onVerticalDrag = { _, dragAmount ->
                            accumY += dragAmount
                            if (accumY > 90f && state.hudVisible) {
                                accumY = 0f
                                onStateChange(state.copy(hudVisible = false, activePalette = ActivePalette.NONE))
                            } else if (accumY < -90f && !state.hudVisible) {
                                accumY = 0f
                                onStateChange(state.copy(hudVisible = true))
                            }
                        }
                    )
                }
        ) {
            AndroidView(
                modifier = Modifier.fillMaxSize(),
                factory = { ctx -> GlCameraSurfaceView(ctx, onSurfaceReady, onHistogramUpdate) },
                update = { view ->
                    view.setDisplayRotation(displayRotationDeg)
                    view.setOverlays(
                        focusPeaking = state.focusPeaking,
                        zebraStripes = state.zebraStripes,
                        falseColor = state.falseColor,
                        histogramEnabled = state.showHistogram && state.hudVisible && state.activeTab == AppTab.CAMERA,
                        lut = activeLut,
                        lutEnabled = state.lutEnabled,
                        lutIntensity = state.lutIntensity
                    )
                }
            )

            if (state.activeTab == AppTab.CAMERA) {
                if (state.frameGuide != FrameGuide.OFF) {
                    FrameGuideOverlay(state.frameGuide, Modifier.fillMaxSize())
                }
                if (state.showSafeArea) {
                    SafeAreaOverlay(Modifier.fillMaxSize())
                }
                if (state.showGrid) {
                    RuleOfThirdsGrid(Modifier.fillMaxSize())
                }
                state.focusPointNorm?.let { (fx, fy) ->
                    TouchFocusReticle(fx, fy, state.aeAfLocked, Modifier.fillMaxSize())
                }
            }
        }

        if (state.activeTab == AppTab.CAMERA) {
            if (!state.hudVisible) {
                Box(
                    modifier = Modifier
                        .align(Alignment.TopCenter)
                        .padding(top = 10.dp)
                        .clip(RoundedCornerShape(16.dp))
                        .background(BmdPanel)
                        .clickable { onStateChange(state.copy(hudVisible = true)) }
                        .padding(horizontal = 12.dp, vertical = 5.dp)
                ) {
                    Text(
                        text = if (state.isRecording) "MJ CAM REC $timecodeText • Tap for HUD" else "MJ Cam Clean Feed • Swipe Up for HUD",
                        color = if (state.isRecording) BmdRecRed else Color.LightGray,
                        fontFamily = FontFamily.Monospace,
                        fontSize = 11.sp
                    )
                }
            } else {
                BlackmagicTopBar(
                    state = state,
                    capabilities = capabilities,
                    timecodeText = timecodeText,
                    isLandscape = isLandscape,
                    onTogglePalette = { p ->
                        val next = if (state.activePalette == p) ActivePalette.NONE else p
                        onStateChange(state.copy(activePalette = next))
                    },
                    modifier = Modifier.align(Alignment.TopCenter)
                )

                Column(
                    modifier = Modifier
                        .align(Alignment.TopStart)
                        .padding(start = 10.dp, top = if (isLandscape) 62.dp else 72.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp)
                ) {
                    val resDisp = if (state.videoFps == VideoFps.FPS_120) {
                        "${capabilities.highSpeed120Label} HS"
                    } else {
                        state.videoResolution.shortLabel
                    }
                    val formatTag = if (state.captureType == CaptureType.VIDEO) {
                        "MJ CAM • $resDisp ${state.videoProfile.label} ${state.videoBitrate.label}"
                    } else {
                        val rawTag = when {
                            state.extensionMode != ExtensionMode.OFF -> "PIXEL ${state.extensionMode.label}"
                            state.rawBurstStack -> "RAW+ 6x DNG"
                            state.captureRaw -> "DNG + JPG"
                            else -> "JPG"
                        }
                        "MJ CAM • $rawTag"
                    }
                    BadgePill(
                        text = formatTag,
                        color = if (state.videoProfile == VideoProfile.RAW_LOG && state.captureType == CaptureType.VIDEO) BmdAccent else Color.White,
                        onClick = {
                            if (state.captureType == CaptureType.VIDEO) {
                                val next = if (state.activePalette == ActivePalette.FORMAT) ActivePalette.NONE else ActivePalette.FORMAT
                                onStateChange(state.copy(activePalette = next))
                            }
                        }
                    )
                    if (state.statusBanner.isNotBlank()) {
                        BadgePill(text = state.statusBanner, color = Color.LightGray)
                    }
                    if (state.lutEnabled && activeLut != null) {
                        BadgePill(
                            text = "LUT: ${state.lutName} ${(state.lutIntensity * 100).toInt()}%",
                            color = BmdGreen,
                            onClick = onCycleLut
                        )
                    }
                    if (state.falseColor) {
                        FalseColorLegend()
                    }
                }

                if (state.activePalette != ActivePalette.NONE) {
                    BlackmagicPaletteDrawer(
                        state = state,
                        capabilities = capabilities,
                        audioInputs = audioInputs,
                        onStateChange = onStateChange,
                        onSwitchLens = onSwitchLens,
                        onRackTrigger = { target -> rackTarget = target },
                        onCycleLut = onCycleLut,
                        onImportCubeLut = onImportCubeLut,
                        onClose = { onStateChange(state.copy(activePalette = ActivePalette.NONE)) },
                        modifier = Modifier
                            .align(Alignment.TopCenter)
                            .padding(top = if (isLandscape) 64.dp else 74.dp, start = 12.dp, end = if (isLandscape) 96.dp else 12.dp)
                    )
                }

                BlackmagicRightRail(
                    state = state,
                    capabilities = capabilities,
                    isLandscape = isLandscape,
                    onStateChange = onStateChange,
                    onTogglePalette = { p ->
                        val next = if (state.activePalette == p) ActivePalette.NONE else p
                        onStateChange(state.copy(activePalette = next))
                    },
                    onSavePreset = onSavePreset,
                    onLoadPreset = onLoadPreset,
                    onShutterClick = onShutterClick,
                    onToggleRecording = onToggleRecording,
                    onExtensionChange = onExtensionChange,
                    modifier = Modifier.align(Alignment.CenterEnd)
                )

                BlackmagicBottomBar(
                    state = state,
                    histogramBins = histogramBins,
                    audioLevelNorm = audioLevelNorm,
                    remainingSeconds = remainingSeconds,
                    isLandscape = isLandscape,
                    onTapAudio = {
                        val next = if (state.activePalette == ActivePalette.AUDIO) ActivePalette.NONE else ActivePalette.AUDIO
                        onStateChange(state.copy(activePalette = next))
                    },
                    onSelectTab = { tab ->
                        if (tab == AppTab.MEDIA) onRefreshMedia()
                        onStateChange(state.copy(activeTab = tab, activePalette = ActivePalette.NONE))
                    },
                    modifier = Modifier.align(Alignment.BottomCenter)
                )
            }
        } else {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color(0xF20D0E11))
            ) {
                Box(modifier = Modifier.weight(1f).fillMaxWidth()) {
                    when (state.activeTab) {
                        AppTab.MEDIA -> MediaTabView(
                            items = mediaItems,
                            onRefresh = onRefreshMedia,
                            onOpen = onOpenMedia,
                            onDelete = onDeleteMedia
                        )
                        AppTab.SLATE -> SlateTabView(
                            slate = state.slate,
                            onUpdate = { newSlate -> onStateChange(state.copy(slate = newSlate)) }
                        )
                        AppTab.SETTINGS -> SettingsTabView(
                            state = state,
                            capabilities = capabilities,
                            audioInputs = audioInputs,
                            onStateChange = onStateChange,
                            onCycleLut = onCycleLut,
                            onImportCubeLut = onImportCubeLut
                        )
                        AppTab.CAMERA -> Unit
                    }
                }
                BlackmagicTabBar(
                    activeTab = state.activeTab,
                    onSelectTab = { tab ->
                        if (tab == AppTab.MEDIA) onRefreshMedia()
                        onStateChange(state.copy(activeTab = tab))
                    }
                )
            }
        }

        // Diagnostic Crash Guard overlay (only appears if a previous run crashed)
        if (!lastCrashLog.isNullOrBlank()) {
            Column(
                modifier = Modifier
                    .align(Alignment.Center)
                    .padding(16.dp)
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .background(Color(0xF51A1214))
                    .border(1.dp, BmdRecRed, RoundedCornerShape(10.dp))
                    .padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Text("Previous Crash Report", color = BmdRecRed, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                Text(
                    text = lastCrashLog.take(600),
                    color = Color.White,
                    fontFamily = FontFamily.Monospace,
                    fontSize = 10.sp,
                    modifier = Modifier.heightIn(max = 180.dp).verticalScroll(rememberScrollState())
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { onCopyCrash(lastCrashLog) }) { Text("Copy Error") }
                    Button(onClick = onDismissCrash) { Text("Dismiss") }
                }
            }
        }
    }
}

@Composable
private fun BlackmagicTopBar(
    state: CameraUiState,
    capabilities: CameraCapabilities,
    timecodeText: String,
    isLandscape: Boolean,
    onTogglePalette: (ActivePalette) -> Unit,
    modifier: Modifier = Modifier
) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            .background(BmdPanel)
            .padding(horizontal = 8.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween
    ) {
        Row(
            modifier = Modifier.weight(1f).horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(5.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            BmdStatusTile("LENS", state.lens.mmLabel, state.activePalette == ActivePalette.LENS) { onTogglePalette(ActivePalette.LENS) }
            BmdStatusTile("FPS", "${state.videoFps.fps}", state.activePalette == ActivePalette.FPS) { onTogglePalette(ActivePalette.FPS) }
            BmdStatusTile(
                label = if (state.captureType == CaptureType.VIDEO && state.shutterAngleLock) "ANGLE" else "SHUTTER",
                value = if (state.captureType == CaptureType.VIDEO && state.shutterAngleLock) state.shutterAngle.label else CameraStops.formatShutter(state.effectiveShutterNs),
                active = state.activePalette == ActivePalette.SHUTTER,
                onClick = { onTogglePalette(ActivePalette.SHUTTER) }
            )
            if (isLandscape) {
                BmdStatusTile("IRIS", "f/%.1f".format(capabilities.aperture), false) {}
            }
        }

        Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.padding(horizontal = 8.dp)) {
            Text(
                text = "MJ CAM • ${state.slate.projectName} S${state.slate.scene} T${state.slate.take}",
                color = if (state.isRecording) BmdRecRed else Color.Gray,
                fontFamily = FontFamily.Monospace,
                fontSize = 9.sp,
                maxLines = 1
            )
            Text(
                text = timecodeText,
                color = if (state.isRecording) BmdRecRed else Color.White,
                fontFamily = FontFamily.Monospace,
                fontSize = if (isLandscape) 16.sp else 13.sp,
                fontWeight = FontWeight.Bold
            )
        }

        Row(
            modifier = Modifier.weight(1f).horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(5.dp, Alignment.End),
            verticalAlignment = Alignment.CenterVertically
        ) {
            BmdStatusTile(
                label = "ISO",
                value = if (state.mode == ShootMode.AUTO && !(state.captureType == CaptureType.VIDEO && state.shutterAngleLock)) "AUTO" else "${state.iso}",
                active = state.activePalette == ActivePalette.ISO,
                onClick = { onTogglePalette(ActivePalette.ISO) }
            )
            BmdStatusTile("WB", CameraStops.formatWb(state.wbKelvin), state.activePalette == ActivePalette.WB) { onTogglePalette(ActivePalette.WB) }
            if (isLandscape) {
                BmdStatusTile("TINT", "%+d".format(state.wbTint), state.activePalette == ActivePalette.WB) { onTogglePalette(ActivePalette.WB) }
            }
        }
    }
}

@Composable
private fun BmdStatusTile(label: String, value: String, active: Boolean, onClick: () -> Unit) {
    Column(
        modifier = Modifier
            .clip(RoundedCornerShape(6.dp))
            .background(if (active) Color(0xFF2B2312) else BmdTile)
            .border(1.dp, if (active) BmdAccent else BmdBorder, RoundedCornerShape(6.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 8.dp, vertical = 4.dp),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Text(label, color = if (active) BmdAccent else Color(0xFF8C929E), fontSize = 8.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.6.sp)
        Text(value, color = Color.White, fontFamily = FontFamily.Monospace, fontSize = 12.sp, fontWeight = FontWeight.Bold)
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun BlackmagicRightRail(
    state: CameraUiState,
    capabilities: CameraCapabilities,
    isLandscape: Boolean,
    onStateChange: (CameraUiState) -> Unit,
    onTogglePalette: (ActivePalette) -> Unit,
    onSavePreset: (ShootMode) -> Unit,
    onLoadPreset: (ShootMode) -> Unit,
    onShutterClick: () -> Unit,
    onToggleRecording: () -> Unit,
    onExtensionChange: (ExtensionMode) -> Unit,
    modifier: Modifier = Modifier
) {
    val isVideo = state.captureType == CaptureType.VIDEO
    Column(
        modifier = modifier
            .padding(end = 10.dp, top = if (isLandscape) 60.dp else 80.dp, bottom = 68.dp)
            .clip(RoundedCornerShape(14.dp))
            .background(BmdPanel)
            .border(1.dp, BmdBorder, RoundedCornerShape(14.dp))
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 8.dp, vertical = 10.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        RailButton(if (isVideo) "VID" else "PIC", !isVideo) {
            if (!state.isRecording) {
                val next = if (isVideo) CaptureType.PHOTO else CaptureType.VIDEO
                onStateChange(state.copy(captureType = next, activePalette = ActivePalette.NONE))
            }
        }
        RailButton("MON", state.activePalette == ActivePalette.MONITOR || state.focusPeaking || state.zebraStripes || state.falseColor) {
            onTogglePalette(ActivePalette.MONITOR)
        }
        RailButton(if (state.focusDistance == null) "AF" else "MF", state.activePalette == ActivePalette.RACK_FOCUS || state.focusDistance != null) {
            onTogglePalette(ActivePalette.RACK_FOCUS)
        }
        RailButton("%.1fx".format(state.zoomRatio), state.activePalette == ActivePalette.ZOOM) {
            onTogglePalette(ActivePalette.ZOOM)
        }

        Box(
            modifier = Modifier
                .size(58.dp)
                .clip(CircleShape)
                .border(3.dp, Color.White, CircleShape)
                .padding(5.dp)
                .clickable { if (isVideo) onToggleRecording() else onShutterClick() },
            contentAlignment = Alignment.Center
        ) {
            if (isVideo) {
                Box(
                    modifier = Modifier
                        .size(if (state.isRecording) 22.dp else 46.dp)
                        .clip(if (state.isRecording) RoundedCornerShape(5.dp) else CircleShape)
                        .background(BmdRecRed)
                )
            } else {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .clip(CircleShape)
                        .background(if (state.isCapturing) BmdAccent else Color.White)
                )
            }
        }

        if (!isVideo) {
            RailButton(
                text = if (state.extensionMode != ExtensionMode.OFF) state.extensionMode.label else if (state.rawBurstStack) "RAW+" else if (state.captureRaw) "RAW" else "JPG",
                active = state.captureRaw || state.extensionMode != ExtensionMode.OFF,
                onClick = {
                    if (state.extensionMode != ExtensionMode.OFF) {
                        onExtensionChange(ExtensionMode.OFF)
                    } else {
                        val next = when {
                            state.captureRaw && !state.rawBurstStack -> state.copy(rawBurstStack = true, statusBanner = "RAW+ 6x Stack")
                            state.rawBurstStack -> state.copy(captureRaw = false, rawBurstStack = false, statusBanner = "JPG Only")
                            else -> state.copy(captureRaw = true, rawBurstStack = false, statusBanner = "RAW + JPG")
                        }
                        onStateChange(next)
                    }
                }
            )
            if (capabilities.supportsNightExtension) {
                RailButton("NGT", state.extensionMode == ExtensionMode.NIGHT) {
                    val next = if (state.extensionMode == ExtensionMode.NIGHT) ExtensionMode.OFF else ExtensionMode.NIGHT
                    onExtensionChange(next)
                }
            }
        } else {
            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                PresetMiniBtn("C1", state.mode == ShootMode.C1, { onLoadPreset(ShootMode.C1) }, { onSavePreset(ShootMode.C1) })
                PresetMiniBtn("C2", state.mode == ShootMode.C2, { onLoadPreset(ShootMode.C2) }, { onSavePreset(ShootMode.C2) })
            }
            RailButton(if (state.torchOn) "LED*" else "LED", state.torchOn) {
                onStateChange(state.copy(torchOn = !state.torchOn))
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun PresetMiniBtn(label: String, active: Boolean, onClick: () -> Unit, onLongClick: () -> Unit) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(5.dp))
            .background(if (active) BmdAccent else BmdTile)
            .combinedClickable(onClick = onClick, onLongClick = onLongClick)
            .padding(horizontal = 6.dp, vertical = 4.dp)
    ) {
        Text(label, color = if (active) Color.Black else Color.White, fontSize = 9.sp, fontWeight = FontWeight.Bold)
    }
}

@Composable
private fun RailButton(text: String, active: Boolean, onClick: () -> Unit) {
    Box(
        modifier = Modifier
            .width(48.dp)
            .clip(RoundedCornerShape(8.dp))
            .background(if (active) Color(0xFF2B2312) else BmdTile)
            .border(1.dp, if (active) BmdAccent else BmdBorder, RoundedCornerShape(8.dp))
            .clickable(onClick = onClick)
            .padding(vertical = 6.dp),
        contentAlignment = Alignment.Center
    ) {
        Text(text, color = if (active) BmdAccent else Color.White, fontFamily = FontFamily.Monospace, fontSize = 10.sp, fontWeight = FontWeight.Bold)
    }
}

@Composable
private fun BlackmagicBottomBar(
    state: CameraUiState,
    histogramBins: FloatArray,
    audioLevelNorm: Float,
    remainingSeconds: Long,
    isLandscape: Boolean,
    onTapAudio: () -> Unit,
    onSelectTab: (AppTab) -> Unit,
    modifier: Modifier = Modifier
) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            .background(BmdPanel)
            .padding(horizontal = 10.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween
    ) {
        if (state.showHistogram) {
            LiveHistogramWidget(
                bins = histogramBins,
                modifier = Modifier.width(if (isLandscape) 128.dp else 88.dp).height(36.dp)
            )
        }

        Column(modifier = Modifier.padding(horizontal = 8.dp), horizontalAlignment = Alignment.Start) {
            Text("STORAGE", color = Color(0xFF8C929E), fontSize = 8.sp, fontWeight = FontWeight.SemiBold)
            Text(CameraStops.formatStorageTime(remainingSeconds), color = Color.White, fontFamily = FontFamily.Monospace, fontSize = 11.sp, fontWeight = FontWeight.Bold)
            Text(
                text = "TEMP: ${state.thermalLabel}",
                color = if (state.thermalLabel == "COOL" || state.thermalLabel == "OK") BmdGreen else BmdAccent,
                fontFamily = FontFamily.Monospace,
                fontSize = 8.sp
            )
        }

        Column(
            modifier = Modifier
                .clip(RoundedCornerShape(6.dp))
                .background(BmdTile)
                .border(1.dp, if (state.activePalette == ActivePalette.AUDIO) BmdAccent else BmdBorder, RoundedCornerShape(6.dp))
                .clickable(onClick = onTapAudio)
                .padding(horizontal = 8.dp, vertical = 4.dp)
        ) {
            Text(state.routedAudioLabel.take(12), color = Color.LightGray, fontFamily = FontFamily.Monospace, fontSize = 8.sp)
            Spacer(Modifier.height(2.dp))
            StereoMeterStrip(audioLevelNorm)
            Spacer(Modifier.height(2.dp))
            StereoMeterStrip((audioLevelNorm * 0.94f).coerceIn(0f, 1f))
        }

        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            AppTab.entries.forEach { tab ->
                val selected = state.activeTab == tab
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .background(if (selected) BmdAccent else BmdTile)
                        .clickable { onSelectTab(tab) }
                        .padding(horizontal = if (isLandscape) 10.dp else 7.dp, vertical = 7.dp)
                ) {
                    Text(tab.label, color = if (selected) Color.Black else Color.White, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}

@Composable
private fun BlackmagicTabBar(activeTab: AppTab, onSelectTab: (AppTab) -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth().background(Color(0xFF121316)).padding(vertical = 8.dp),
        horizontalArrangement = Arrangement.SpaceEvenly
    ) {
        AppTab.entries.forEach { tab ->
            val selected = activeTab == tab
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(8.dp))
                    .background(if (selected) BmdAccent else BmdTile)
                    .clickable { onSelectTab(tab) }
                    .padding(horizontal = 18.dp, vertical = 8.dp)
            ) {
                Text(tab.label, color = if (selected) Color.Black else Color.White, fontWeight = FontWeight.Bold, fontSize = 12.sp)
            }
        }
    }
}

@Composable
private fun BlackmagicPaletteDrawer(
    state: CameraUiState,
    capabilities: CameraCapabilities,
    audioInputs: List<AudioInputOption>,
    onStateChange: (CameraUiState) -> Unit,
    onSwitchLens: (LensChoice) -> Unit,
    onRackTrigger: (Float) -> Unit,
    onCycleLut: () -> Unit,
    onImportCubeLut: () -> Unit,
    onClose: () -> Unit,
    modifier: Modifier = Modifier
) {
    val haptic = LocalHapticFeedback.current
    Column(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(Color(0xF015171B))
            .border(1.dp, BmdAccent, RoundedCornerShape(10.dp))
            .padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            Text(state.activePalette.name.replace("_", " "), color = BmdAccent, fontSize = 11.sp, fontWeight = FontWeight.Bold)
            Text("CLOSE", color = Color.Gray, fontSize = 10.sp, modifier = Modifier.clickable(onClick = onClose))
        }

        when (state.activePalette) {
            ActivePalette.FORMAT -> {
                Text("Resolution & Sensor Mode", color = Color.Gray, fontSize = 10.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                    VideoResolution.entries.forEach { res ->
                        PaletteChip(res.shortLabel, state.videoResolution == res) {
                            if (!state.isRecording) onStateChange(state.copy(videoResolution = res))
                        }
                    }
                }
                Text("Color Profile", color = Color.Gray, fontSize = 10.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                    VideoProfile.entries.forEach { p ->
                        if (p != VideoProfile.HLG10 || capabilities.supportsHlg10) {
                            PaletteChip(p.label, state.videoProfile == p) {
                                if (!state.isRecording) onStateChange(state.copy(videoProfile = p))
                            }
                        }
                    }
                }
                Text("H.265 Bitrate", color = Color.Gray, fontSize = 10.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                    VideoBitrate.entries.forEach { br ->
                        PaletteChip(br.label, state.videoBitrate == br) {
                            if (!state.isRecording) onStateChange(state.copy(videoBitrate = br))
                        }
                    }
                }
            }

            ActivePalette.LENS -> {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                    LensChoice.entries.forEach { lens ->
                        PaletteChip("${lens.mmLabel} (${lens.label})", state.lens == lens) {
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            onSwitchLens(lens)
                        }
                    }
                }
                Text("Zoom & lens selection locks automatically during recording", color = BmdGreen, fontSize = 10.sp)
            }

            ActivePalette.FPS -> {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                    VideoFps.entries.forEach { f ->
                        val enabled = f != VideoFps.FPS_120 || capabilities.supportsHighSpeed120
                        val lbl = if (f == VideoFps.FPS_120) {
                            if (capabilities.supportsHighSpeed120) "120 HS (${capabilities.highSpeed120Label})" else "120 (N/A)"
                        } else {
                            "${f.fps} FPS"
                        }
                        PaletteChip(lbl, state.videoFps == f) {
                            if (!state.isRecording && enabled) {
                                onStateChange(
                                    state.copy(
                                        videoFps = f,
                                        shutterNs = if (state.shutterAngleLock) state.shutterAngle.shutterNs(f.fps) else state.shutterNs,
                                        statusBanner = if (f == VideoFps.FPS_120) "120fps High-Speed Ready (${capabilities.highSpeed120Label})" else "${f.fps} FPS Ready"
                                    )
                                )
                            }
                        }
                    }
                }
                Text("120fps uses Camera2 High-Speed session (${capabilities.highSpeed120Label}, silent slow-mo)", color = Color.Gray, fontSize = 9.sp)
            }

            ActivePalette.SHUTTER -> {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                    PaletteChip("ANGLE LOCK", state.shutterAngleLock) {
                        onStateChange(state.copy(shutterAngleLock = !state.shutterAngleLock))
                    }
                    if (state.shutterAngleLock && state.captureType == CaptureType.VIDEO) {
                        ShutterAngle.entries.forEach { ang ->
                            PaletteChip(ang.label, state.shutterAngle == ang) {
                                haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                onStateChange(state.copy(shutterAngle = ang, shutterNs = ang.shutterNs(state.videoFps.fps), mode = ShootMode.M))
                            }
                        }
                    } else {
                        CameraStops.standardShuttersNs.filter { it in capabilities.minExposureNs..capabilities.maxExposureNs }.forEach { ns ->
                            PaletteChip(CameraStops.formatShutter(ns), state.shutterNs == ns) {
                                haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                onStateChange(state.copy(shutterNs = ns, shutterAngleLock = false, mode = ShootMode.M))
                            }
                        }
                    }
                }
            }

            ActivePalette.ISO -> {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                    PaletteChip("AUTO", state.mode == ShootMode.AUTO) {
                        onStateChange(state.copy(mode = ShootMode.AUTO, shutterAngleLock = false))
                    }
                    CameraStops.standardIsos.filter { it in capabilities.minIso..capabilities.maxIso }.forEach { iso ->
                        PaletteChip("$iso", state.iso == iso && state.mode != ShootMode.AUTO) {
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            onStateChange(state.copy(iso = iso, mode = ShootMode.M))
                        }
                    }
                }
            }

            ActivePalette.WB -> {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                    CameraStops.wbPresets.forEach { (name, k) ->
                        PaletteChip(name, state.wbKelvin == k) { onStateChange(state.copy(wbKelvin = k)) }
                    }
                }
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("K: ${CameraStops.formatWb(state.wbKelvin)}", color = Color.White, fontFamily = FontFamily.Monospace, fontSize = 11.sp, modifier = Modifier.width(68.dp))
                    Slider(
                        value = (if (state.wbKelvin == 0) 5600 else state.wbKelvin).toFloat(),
                        onValueChange = { onStateChange(state.copy(wbKelvin = (it.toInt() / 100) * 100)) },
                        valueRange = 2500f..8000f,
                        modifier = Modifier.weight(1f),
                        colors = SliderDefaults.colors(thumbColor = BmdAccent, activeTrackColor = BmdAccent)
                    )
                }
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("TINT: %+d".format(state.wbTint), color = Color.White, fontFamily = FontFamily.Monospace, fontSize = 11.sp, modifier = Modifier.width(68.dp))
                    Slider(
                        value = state.wbTint.toFloat(),
                        onValueChange = {
                            val k = if (state.wbKelvin == 0) 5600 else state.wbKelvin
                            onStateChange(state.copy(wbKelvin = k, wbTint = it.toInt()))
                        },
                        valueRange = -50f..50f,
                        modifier = Modifier.weight(1f),
                        colors = SliderDefaults.colors(thumbColor = BmdGreen, activeTrackColor = BmdGreen)
                    )
                }
            }

            ActivePalette.MONITOR -> {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                    PaletteChip("PEAKING", state.focusPeaking) { onStateChange(state.copy(focusPeaking = !state.focusPeaking)) }
                    PaletteChip("ZEBRA", state.zebraStripes) { onStateChange(state.copy(zebraStripes = !state.zebraStripes)) }
                    PaletteChip("FALSE COLOR", state.falseColor) { onStateChange(state.copy(falseColor = !state.falseColor)) }
                    PaletteChip("GRID", state.showGrid) { onStateChange(state.copy(showGrid = !state.showGrid)) }
                    PaletteChip("SAFE 90%", state.showSafeArea) { onStateChange(state.copy(showSafeArea = !state.showSafeArea)) }
                    PaletteChip("HIST", state.showHistogram) { onStateChange(state.copy(showHistogram = !state.showHistogram)) }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                    PaletteChip("LUT: ${state.lutName}", state.lutEnabled) { onCycleLut() }
                    PaletteChip("+ IMPORT .CUBE", false) { onImportCubeLut() }
                    FrameGuide.entries.forEach { fg ->
                        PaletteChip(if (fg == FrameGuide.OFF) "NO GUIDE" else fg.label, state.frameGuide == fg) {
                            onStateChange(state.copy(frameGuide = fg))
                        }
                    }
                }
            }

            ActivePalette.RACK_FOCUS -> {
                val maxD = capabilities.minFocusDistance.coerceAtLeast(0.1f)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                    PaletteChip("AUTO FOCUS", state.focusDistance == null) {
                        onStateChange(state.copy(focusDistance = null, aeAfLocked = false))
                    }
                    RackPointChip("1", state.rackPoint1, onPull = { state.rackPoint1?.let(onRackTrigger) }, onSet = {
                        val d = state.focusDistance ?: (maxD * 0.2f)
                        onStateChange(state.copy(rackPoint1 = d, statusBanner = "Rack 1 set"))
                    })
                    RackPointChip("2", state.rackPoint2, onPull = { state.rackPoint2?.let(onRackTrigger) }, onSet = {
                        val d = state.focusDistance ?: (maxD * 0.5f)
                        onStateChange(state.copy(rackPoint2 = d, statusBanner = "Rack 2 set"))
                    })
                    RackPointChip("3", state.rackPoint3, onPull = { state.rackPoint3?.let(onRackTrigger) }, onSet = {
                        val d = state.focusDistance ?: (maxD * 0.85f)
                        onStateChange(state.copy(rackPoint3 = d, statusBanner = "Rack 3 set"))
                    })
                }
                if (capabilities.minFocusDistance > 0f && state.zoomRatio >= 0.95f) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(CameraStops.formatFocus(state.focusDistance), color = Color.White, fontFamily = FontFamily.Monospace, fontSize = 11.sp, modifier = Modifier.width(42.dp))
                        Slider(
                            value = state.focusDistance ?: 0f,
                            onValueChange = { onStateChange(state.copy(focusDistance = it)) },
                            valueRange = 0f..maxD,
                            modifier = Modifier.weight(1f),
                            colors = SliderDefaults.colors(thumbColor = BmdAccent, activeTrackColor = BmdAccent)
                        )
                    }
                    Text("Hold 1 / 2 / 3 to mark focus point, tap to rack smoothly", color = Color.Gray, fontSize = 9.sp)
                } else {
                    Text("Fixed-focus lens active", color = Color.Gray, fontSize = 10.sp)
                }
            }

            ActivePalette.ZOOM -> {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("%.1fx".format(state.zoomRatio), color = Color.White, fontFamily = FontFamily.Monospace, fontSize = 12.sp)
                    Slider(
                        value = state.zoomRatio.coerceIn(capabilities.minZoom, capabilities.maxZoom.coerceAtMost(8f)),
                        onValueChange = {
                            if (!state.isRecording || !state.lockLensDuringRec) {
                                onStateChange(state.copy(zoomRatio = it))
                            }
                        },
                        valueRange = capabilities.minZoom..capabilities.maxZoom.coerceAtMost(8f),
                        modifier = Modifier.weight(1f),
                        colors = SliderDefaults.colors(thumbColor = BmdAccent, activeTrackColor = BmdAccent)
                    )
                }
            }

            ActivePalette.AUDIO -> {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                    PaletteChip("UNPROCESSED RAW MIC", state.unprocessedAudio && capabilities.supportsUnprocessedAudio) {
                        if (!state.isRecording) onStateChange(state.copy(unprocessedAudio = !state.unprocessedAudio))
                    }
                    audioInputs.forEach { dev ->
                        PaletteChip(dev.name, state.selectedAudioDeviceId == dev.id) {
                            if (!state.isRecording) {
                                onStateChange(state.copy(selectedAudioDeviceId = dev.id, routedAudioLabel = dev.name))
                            }
                        }
                    }
                }
                Text("Routes USB-C audio interfaces directly and bypasses Android OS filtering", color = Color.Gray, fontSize = 9.sp)
            }

            ActivePalette.NONE -> Unit
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun RackPointChip(label: String, value: Float?, onPull: () -> Unit, onSet: () -> Unit) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(6.dp))
            .background(if (value != null) Color(0xFF1E3A2A) else BmdTile)
            .border(1.dp, if (value != null) BmdGreen else BmdBorder, RoundedCornerShape(6.dp))
            .combinedClickable(onClick = onPull, onLongClick = onSet)
            .padding(horizontal = 12.dp, vertical = 6.dp)
    ) {
        Text(
            text = if (value != null) "P$label ${CameraStops.formatFocus(value)}" else "SET $label",
            color = if (value != null) BmdGreen else Color.LightGray,
            fontFamily = FontFamily.Monospace,
            fontSize = 10.sp,
            fontWeight = FontWeight.Bold
        )
    }
}

@Composable
private fun PaletteChip(text: String, active: Boolean, onClick: () -> Unit) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(6.dp))
            .background(if (active) BmdAccent else BmdTile)
            .border(1.dp, if (active) BmdAccent else BmdBorder, RoundedCornerShape(6.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 6.dp)
    ) {
        Text(text, color = if (active) Color.Black else Color.White, fontFamily = FontFamily.Monospace, fontSize = 11.sp, fontWeight = FontWeight.Bold)
    }
}

@Composable
private fun MediaTabView(
    items: List<MediaClipItem>,
    onRefresh: () -> Unit,
    onOpen: (MediaClipItem) -> Unit,
    onDelete: (MediaClipItem) -> Unit
) {
    Column(modifier = Modifier.fillMaxSize().padding(14.dp)) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            Text("MJ CAM MEDIA • DCIM/MJCam (${items.size})", color = BmdAccent, fontWeight = FontWeight.Bold, fontSize = 14.sp)
            PaletteChip("REFRESH", false, onRefresh)
        }
        Spacer(Modifier.height(10.dp))
        if (items.isEmpty()) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                Text("No MJ Cam clips or RAW files recorded yet.", color = Color.Gray, fontSize = 13.sp)
            }
        } else {
            LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(items, key = { it.uri.toString() }) { clip ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(8.dp))
                            .background(BmdTile)
                            .border(1.dp, BmdBorder, RoundedCornerShape(8.dp))
                            .clickable { onOpen(clip) }
                            .padding(12.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(clip.displayName, color = Color.White, fontFamily = FontFamily.Monospace, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                            val mb = clip.sizeBytes / (1024f * 1024f)
                            val dur = if (clip.isVideo) " • ${clip.durationMs / 1000}s" else ""
                            Text("${if (clip.isVideo) "VIDEO" else "PHOTO"} • %.1f MB$dur".format(mb), color = Color.Gray, fontSize = 11.sp)
                        }
                        PaletteChip("DEL", false) { onDelete(clip) }
                    }
                }
            }
        }
    }
}

@Composable
private fun SlateTabView(slate: SlateInfo, onUpdate: (SlateInfo) -> Unit) {
    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Text("MJ CAM SLATE & METADATA", color = BmdAccent, fontWeight = FontWeight.Bold, fontSize = 14.sp)
        Text("Next Filename Prefix: ${slate.filePrefix()}_...", color = BmdGreen, fontFamily = FontFamily.Monospace, fontSize = 12.sp)

        OutlinedTextField(
            value = slate.projectName,
            onValueChange = { onUpdate(slate.copy(projectName = it)) },
            label = { Text("Project Name") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
            OutlinedTextField(
                value = slate.cameraId,
                onValueChange = { onUpdate(slate.copy(cameraId = it.take(2).uppercase())) },
                label = { Text("Cam ID (A/B)") },
                singleLine = true,
                modifier = Modifier.weight(1f)
            )
            OutlinedTextField(
                value = slate.scene,
                onValueChange = { onUpdate(slate.copy(scene = it.take(6))) },
                label = { Text("Scene") },
                singleLine = true,
                modifier = Modifier.weight(1f)
            )
            OutlinedTextField(
                value = slate.take.toString(),
                onValueChange = { v -> onUpdate(slate.copy(take = v.toIntOrNull()?.coerceAtLeast(1) ?: 1)) },
                label = { Text("Take (Auto +1)") },
                singleLine = true,
                modifier = Modifier.weight(1f)
            )
        }
    }
}

@Composable
private fun SettingsTabView(
    state: CameraUiState,
    capabilities: CameraCapabilities,
    audioInputs: List<AudioInputOption>,
    onStateChange: (CameraUiState) -> Unit,
    onCycleLut: () -> Unit,
    onImportCubeLut: () -> Unit
) {
    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        Text("MJ CAM RECORD SETTINGS", color = BmdAccent, fontWeight = FontWeight.Bold, fontSize = 13.sp)
        Text("Resolution (4K, Open Gate 4:3, 1080p)", color = Color.LightGray, fontSize = 11.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
            VideoResolution.entries.forEach { res ->
                PaletteChip(res.label, state.videoResolution == res) { onStateChange(state.copy(videoResolution = res)) }
            }
        }

        Text("Color Profile (RAW LOG bypasses ISP sharpening & NR)", color = Color.LightGray, fontSize = 11.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
            VideoProfile.entries.forEach { p ->
                if (p != VideoProfile.HLG10 || capabilities.supportsHlg10) {
                    PaletteChip(p.label, state.videoProfile == p) { onStateChange(state.copy(videoProfile = p)) }
                }
            }
        }

        Text("Frame Rate (120fps runs High-Speed ${capabilities.highSpeed120Label})", color = Color.LightGray, fontSize = 11.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
            VideoFps.entries.forEach { f ->
                val ok = f != VideoFps.FPS_120 || capabilities.supportsHighSpeed120
                PaletteChip(if (f == VideoFps.FPS_120 && !ok) "120 (N/A)" else "${f.fps} FPS", state.videoFps == f) {
                    if (ok) {
                        onStateChange(
                            state.copy(
                                videoFps = f,
                                shutterNs = if (state.shutterAngleLock) state.shutterAngle.shutterNs(f.fps) else state.shutterNs
                            )
                        )
                    }
                }
            }
        }

        Text("H.265 Bitrate (12M–36M long clips | 80M–160M RAW LOG master)", color = Color.LightGray, fontSize = 11.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
            VideoBitrate.entries.forEach { br ->
                PaletteChip(br.label, state.videoBitrate == br) { onStateChange(state.copy(videoBitrate = br)) }
            }
        }

        HorizontalDivider(color = BmdBorder)
        Text("CAMERA & ANTI-STUTTER", color = BmdAccent, fontWeight = FontWeight.Bold, fontSize = 13.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            StabilizationMode.entries.forEach { st ->
                PaletteChip("STAB: ${st.label}", state.stabilization == st) { onStateChange(state.copy(stabilization = st)) }
            }
        }

        SettingSwitchRow("Lock Lens & Zoom During Recording", state.lockLensDuringRec) {
            onStateChange(state.copy(lockLensDuringRec = it))
        }
        SettingSwitchRow("De-Sharpen ISP (Natural cinematic detail)", state.deSharpen) {
            onStateChange(state.copy(deSharpen = it))
        }
        SettingSwitchRow("Record Horizontal 16:9 While Holding Vertically", state.lockLandscape169) {
            onStateChange(state.copy(lockLandscape169 = it))
        }

        HorizontalDivider(color = BmdBorder)
        Text("AUDIO (USB-C & RAW BYPASS)", color = BmdAccent, fontWeight = FontWeight.Bold, fontSize = 13.sp)
        SettingSwitchRow("Unprocessed Mic (Bypass Android AGC/Filtering)", state.unprocessedAudio) {
            onStateChange(state.copy(unprocessedAudio = it))
        }
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
            audioInputs.forEach { dev ->
                PaletteChip(dev.name, state.selectedAudioDeviceId == dev.id) {
                    onStateChange(state.copy(selectedAudioDeviceId = dev.id, routedAudioLabel = dev.name))
                }
            }
        }

        HorizontalDivider(color = BmdBorder)
        Text("3D DISPLAY LUT", color = BmdAccent, fontWeight = FontWeight.Bold, fontSize = 13.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            PaletteChip("ACTIVE: ${state.lutName}", state.lutEnabled, onCycleLut)
            PaletteChip("IMPORT .CUBE FILE", false, onImportCubeLut)
        }
    }
}

@Composable
private fun SettingSwitchRow(label: String, checked: Boolean, onCheckedChange: (Boolean) -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(label, color = Color.White, fontSize = 12.sp, modifier = Modifier.weight(1f))
        Switch(checked = checked, onCheckedChange = onCheckedChange)
    }
}

@Composable
private fun LiveHistogramWidget(bins: FloatArray, modifier: Modifier = Modifier) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(6.dp))
            .background(Color(0xBB0D0E10))
            .border(1.dp, BmdBorder, RoundedCornerShape(6.dp))
            .padding(3.dp)
    ) {
        Canvas(modifier = Modifier.fillMaxSize()) {
            val count = bins.size.coerceAtLeast(1)
            val barW = size.width / count
            for (i in 0 until count) {
                val h = (bins[i] * size.height).coerceIn(1f, size.height)
                val barColor = when {
                    i >= 30 && bins[i] > 0.25f -> BmdRecRed
                    i <= 1 && bins[i] > 0.25f -> Color(0xFF4C8DFF)
                    else -> Color(0xDDFFFFFF)
                }
                drawRect(
                    color = barColor,
                    topLeft = Offset(i * barW, size.height - h),
                    size = Size((barW - 1f).coerceAtLeast(1f), h)
                )
            }
        }
    }
}

@Composable
private fun StereoMeterStrip(level: Float) {
    Row(horizontalArrangement = Arrangement.spacedBy(1.5.dp)) {
        val segments = 14
        val lit = (level * segments).toInt().coerceIn(0, segments)
        for (i in 0 until segments) {
            val c = when {
                i >= 12 -> BmdRecRed
                i >= 9 -> BmdAccent
                else -> BmdGreen
            }
            Box(modifier = Modifier.width(4.dp).height(5.dp).background(if (i < lit) c else Color(0xFF282B30)))
        }
    }
}

@Composable
private fun BadgePill(text: String, color: Color, onClick: (() -> Unit)? = null) {
    Text(
        text = text,
        color = color,
        fontFamily = FontFamily.Monospace,
        fontSize = 10.sp,
        fontWeight = FontWeight.SemiBold,
        modifier = Modifier
            .clip(RoundedCornerShape(4.dp))
            .background(BmdPanel)
            .let { mod -> if (onClick != null) mod.clickable(onClick = onClick) else mod }
            .padding(horizontal = 7.dp, vertical = 3.dp)
    )
}

@Composable
private fun TouchFocusReticle(normX: Float, normY: Float, locked: Boolean, modifier: Modifier = Modifier) {
    Canvas(modifier = modifier) {
        val cx = normX * size.width
        val cy = normY * size.height
        val box = 56.dp.toPx()
        val color = if (locked) BmdAccent else Color.White
        drawRect(color = color, topLeft = Offset(cx - box / 2f, cy - box / 2f), size = Size(box, box), style = Stroke(width = 2.dp.toPx()))
    }
}

@Composable
private fun SafeAreaOverlay(modifier: Modifier = Modifier) {
    Canvas(modifier = modifier) {
        val mx = size.width * 0.05f
        val my = size.height * 0.05f
        drawRect(color = Color(0x88FFB300), topLeft = Offset(mx, my), size = Size(size.width - mx * 2f, size.height - my * 2f), style = Stroke(width = 1.dp.toPx()))
    }
}

@Composable
private fun FalseColorLegend() {
    val swatches = listOf("0" to Color(0xFF8C1FD9), "15" to Color(0xFF2659F2), "42" to Color(0xFF26D940), "56" to Color(0xFFF28CB8), "90" to Color(0xFFFAE626), "98" to Color(0xFFF22626))
    Row(
        modifier = Modifier.clip(RoundedCornerShape(4.dp)).background(BmdPanel).padding(horizontal = 6.dp, vertical = 3.dp),
        horizontalArrangement = Arrangement.spacedBy(5.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        swatches.forEach { (lbl, col) ->
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                Box(Modifier.size(7.dp).background(col, CircleShape))
                Text(lbl, color = Color.White, fontFamily = FontFamily.Monospace, fontSize = 8.sp)
            }
        }
    }
}

@Composable
private fun FrameGuideOverlay(guide: FrameGuide, modifier: Modifier = Modifier) {
    val targetRatio = guide.widthOverHeight ?: return
    Canvas(modifier = modifier) {
        val w = size.width; val h = size.height
        val viewRatio = w / h
        val cropW: Float; val cropH: Float
        if (targetRatio > viewRatio) {
            cropW = w; cropH = w / targetRatio
        } else {
            cropH = h; cropW = h * targetRatio
        }
        val left = (w - cropW) / 2f; val top = (h - cropH) / 2f
        val matte = Color(0x99000000)
        if (top > 0f) {
            drawRect(matte, Offset.Zero, Size(w, top))
            drawRect(matte, Offset(0f, top + cropH), Size(w, top))
        }
        if (left > 0f) {
            drawRect(matte, Offset.Zero, Size(left, h))
            drawRect(matte, Offset(left + cropW, 0f), Size(left, h))
        }
        drawRect(Color(0xBBFFFFFF), Offset(left, top), Size(cropW, cropH), style = Stroke(width = 1.dp.toPx()))
    }
}

@Composable
private fun RuleOfThirdsGrid(modifier: Modifier = Modifier) {
    Canvas(modifier = modifier) {
        val stroke = 1.dp.toPx()
        val c = Color(0x3DFFFFFF)
        drawLine(c, Offset(size.width / 3f, 0f), Offset(size.width / 3f, size.height), stroke)
        drawLine(c, Offset(2f * size.width / 3f, 0f), Offset(2f * size.width / 3f, size.height), stroke)
        drawLine(c, Offset(0f, size.height / 3f), Offset(size.width, size.height / 3f), stroke)
        drawLine(c, Offset(0f, 2f * size.height / 3f), Offset(size.width, 2f * size.height / 3f), stroke)
    }
}
''',

    "app/src/main/java/com/pixelprocam/app/MainActivity.kt": r'''package com.pixelprocam.app

import android.Manifest
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.os.Bundle
import android.view.Surface
import android.view.WindowManager
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.core.content.ContextCompat
import com.pixelprocam.app.camera.*
import com.pixelprocam.app.render.CubeLut
import com.pixelprocam.app.render.CubeLutLoader
import com.pixelprocam.app.ui.BlackmagicCameraApp
import kotlinx.coroutines.delay
import java.io.PrintWriter
import java.io.StringWriter

class MainActivity : ComponentActivity() {

    private lateinit var engine: PixelCameraEngine
    private lateinit var presetStore: PresetStore
    private var activeSurface: Surface? = null

    private val uiStateHolder = mutableStateOf(CameraUiState())
    private val capabilitiesHolder = mutableStateOf(CameraCapabilities())
    private val histogramHolder = mutableStateOf(FloatArray(32))
    private val audioInputsHolder = mutableStateOf<List<AudioInputOption>>(emptyList())
    private val displayRotState = mutableIntStateOf(0)
    private val crashLogHolder = mutableStateOf<String?>(null)

    private val requiredPermissions = arrayOf(
        Manifest.permission.CAMERA,
        Manifest.permission.RECORD_AUDIO
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        installCrashGuard()
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        presetStore = PresetStore(this)
        updateDisplayRotation()

        // Initialize engine BEFORE setContent so GLThread can never hit an uninitialized engine
        engine = PixelCameraEngine(
            context = this,
            onCapabilitiesLoaded = { caps ->
                runOnUiThread {
                    capabilitiesHolder.value = caps
                    audioInputsHolder.value = engine.listAudioInputs()
                }
            },
            onStatusMessage = { msg ->
                runOnUiThread {
                    uiStateHolder.value = uiStateHolder.value.copy(isCapturing = false, statusBanner = msg)
                }
            },
            onAudioRouted = { micLabel ->
                runOnUiThread {
                    uiStateHolder.value = uiStateHolder.value.copy(routedAudioLabel = micLabel)
                }
            }
        )
        engine.setDisplayRotationDegrees(displayRotState.intValue)
        audioInputsHolder.value = engine.listAudioInputs()

        setContent {
            var hasPermissions by remember { mutableStateOf(allPermissionsGranted()) }
            val uiState by uiStateHolder
            val capabilities by capabilitiesHolder
            val histogramBins by histogramHolder
            val audioInputs by audioInputsHolder
            val lastCrashLog by crashLogHolder

            var audioLevelNorm by remember { mutableFloatStateOf(0f) }
            var remainingSeconds by remember {
                mutableLongStateOf(engine.estimateRemainingSeconds(uiState.videoBitrate.bps))
            }
            var mediaItems by remember { mutableStateOf<List<MediaClipItem>>(emptyList()) }

            val builtInLuts = remember {
                listOf(
                    CubeLutLoader.builtInRawLogToRec709(),
                    CubeLutLoader.builtInLogToRec709(),
                    CubeLutLoader.builtInWarmFilm(),
                    CubeLutLoader.builtInNoirBw()
                )
            }
            var customLuts by remember { mutableStateOf<List<CubeLut>>(emptyList()) }
            val allLuts = remember(builtInLuts, customLuts) { builtInLuts + customLuts }
            var lutIndex by remember { mutableIntStateOf(-1) }

            LaunchedEffect(uiState.videoBitrate, uiState.isRecording) {
                while (true) {
                    remainingSeconds = engine.estimateRemainingSeconds(uiStateHolder.value.videoBitrate.bps)
                    val thermal = engine.readThermalStatusLabel()
                    if (thermal != uiStateHolder.value.thermalLabel) {
                        uiStateHolder.value = uiStateHolder.value.copy(thermalLabel = thermal)
                    }
                    delay(2000L)
                }
            }

            LaunchedEffect(uiState.isRecording) {
                if (uiState.isRecording) {
                    while (true) {
                        audioLevelNorm = engine.pollAudioLevel()
                        delay(60L)
                    }
                } else {
                    audioLevelNorm = 0f
                }
            }

            LaunchedEffect(uiState.focusPointNorm, uiState.aeAfLocked) {
                if (uiState.focusPointNorm != null && !uiState.aeAfLocked) {
                    delay(2500L)
                    uiStateHolder.value = uiStateHolder.value.copy(focusPointNorm = null)
                }
            }

            val permLauncher = rememberLauncherForActivityResult(
                ActivityResultContracts.RequestMultiplePermissions()
            ) { results -> hasPermissions = results.values.all { it } }

            val lutPickerLauncher = rememberLauncherForActivityResult(
                ActivityResultContracts.OpenDocument()
            ) { uri ->
                if (uri == null) return@rememberLauncherForActivityResult
                CubeLutLoader.loadFromUri(this@MainActivity, uri)
                    .onSuccess { loaded ->
                        customLuts = customLuts + loaded
                        lutIndex = builtInLuts.size + customLuts.lastIndex
                        uiStateHolder.value = uiStateHolder.value.copy(
                            lutEnabled = true,
                            lutName = loaded.title,
                            statusBanner = "Loaded ${loaded.size}x3 LUT: ${loaded.title}"
                        )
                    }
                    .onFailure { err ->
                        Toast.makeText(this@MainActivity, err.message ?: "LUT load failed", Toast.LENGTH_LONG).show()
                    }
            }

            LaunchedEffect(hasPermissions) {
                if (!hasPermissions) permLauncher.launch(requiredPermissions)
            }

            MaterialTheme(colorScheme = darkColorScheme()) {
                if (!hasPermissions) {
                    Box(Modifier.fillMaxSize().background(Color.Black), contentAlignment = Alignment.Center) {
                        Button(onClick = { permLauncher.launch(requiredPermissions) }) {
                            Text("Grant Camera & Mic Permissions")
                        }
                    }
                } else {
                    BlackmagicCameraApp(
                        state = uiState,
                        capabilities = capabilities,
                        displayRotationDeg = displayRotState.intValue,
                        activeLut = allLuts.getOrNull(lutIndex),
                        histogramBins = histogramBins,
                        audioLevelNorm = audioLevelNorm,
                        remainingSeconds = remainingSeconds,
                        audioInputs = audioInputs,
                        mediaItems = mediaItems,
                        lastCrashLog = lastCrashLog,
                        onCopyCrash = { log ->
                            val cm = getSystemService(ClipboardManager::class.java)
                            cm.setPrimaryClip(ClipData.newPlainText("MJCamCrash", log))
                            Toast.makeText(this, "Crash log copied", Toast.LENGTH_SHORT).show()
                        },
                        onDismissCrash = {
                            getSharedPreferences("mj_cam_crash", Context.MODE_PRIVATE).edit().clear().apply()
                            crashLogHolder.value = null
                        },
                        onSurfaceReady = { surface ->
                            activeSurface = surface
                            engine.setDisplayRotationDegrees(displayRotState.intValue)
                            engine.start(surface, uiStateHolder.value)
                        },
                        onHistogramUpdate = { bins ->
                            runOnUiThread { histogramHolder.value = bins }
                        },
                        onStateChange = { newState ->
                            uiStateHolder.value = newState
                            engine.updateSettings(newState)
                        },
                        onSwitchLens = { newLens ->
                            val updated = uiStateHolder.value.copy(
                                lens = newLens,
                                zoomRatio = newLens.defaultZoom,
                                focusDistance = null,
                                activePalette = ActivePalette.NONE
                            )
                            uiStateHolder.value = updated
                            engine.switchLens(updated)
                        },
                        onTouchFocus = { nx, ny, lock ->
                            uiStateHolder.value = uiStateHolder.value.copy(
                                focusPointNorm = nx to ny,
                                focusDistance = null,
                                aeAfLocked = lock,
                                statusBanner = if (lock) "AE/AF Locked" else "Focus Set"
                            )
                            engine.triggerTouchFocus(nx, ny, lock)
                        },
                        onSavePreset = { slot ->
                            presetStore.savePreset(slot, uiStateHolder.value)
                            Toast.makeText(this, "Saved rig to ${slot.name}", Toast.LENGTH_SHORT).show()
                        },
                        onLoadPreset = { slot ->
                            val loaded = presetStore.loadPreset(slot, uiStateHolder.value)
                                .copy(statusBanner = "Loaded ${slot.name}")
                            uiStateHolder.value = loaded
                            engine.updateSettings(loaded)
                        },
                        onShutterClick = {
                            uiStateHolder.value = uiStateHolder.value.copy(isCapturing = true, statusBanner = "Capturing...")
                            engine.capturePhoto()
                        },
                        onToggleRecording = {
                            val cur = uiStateHolder.value
                            if (cur.isRecording) {
                                val nextTake = cur.slate.take + 1
                                uiStateHolder.value = cur.copy(
                                    isRecording = false,
                                    slate = cur.slate.copy(take = nextTake),
                                    statusBanner = "Finalizing MP4..."
                                )
                                engine.stopVideoRecording()
                            } else {
                                audioInputsHolder.value = engine.listAudioInputs()
                                uiStateHolder.value = cur.copy(
                                    isRecording = true,
                                    activePalette = ActivePalette.NONE,
                                    statusBanner = "Starting ${cur.videoProfile.label}..."
                                )
                                engine.startVideoRecording()
                            }
                        },
                        onExtensionChange = { ext ->
                            uiStateHolder.value = uiStateHolder.value.copy(
                                extensionMode = ext,
                                statusBanner = if (ext == ExtensionMode.OFF) "MJ Cam Pro" else "Pixel ${ext.label}"
                            )
                            engine.switchExtensionMode(ext)
                        },
                        onCycleLut = {
                            lutIndex = if (lutIndex >= allLuts.lastIndex) -1 else lutIndex + 1
                            val selected = allLuts.getOrNull(lutIndex)
                            uiStateHolder.value = uiStateHolder.value.copy(
                                lutEnabled = selected != null,
                                lutName = selected?.title ?: "OFF",
                                statusBanner = if (selected != null) "LUT: ${selected.title}" else "LUT Off"
                            )
                        },
                        onImportCubeLut = { lutPickerLauncher.launch(arrayOf("*/*")) },
                        onRefreshMedia = {
                            mediaItems = MediaRepository.loadMjCamMedia(this@MainActivity)
                        },
                        onOpenMedia = { clip ->
                            runCatching {
                                val intent = Intent(Intent.ACTION_VIEW).apply {
                                    setDataAndType(clip.uri, clip.mimeType)
                                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                }
                                startActivity(intent)
                            }
                        },
                        onDeleteMedia = { clip ->
                            if (MediaRepository.deleteItem(this@MainActivity, clip.uri)) {
                                mediaItems = MediaRepository.loadMjCamMedia(this@MainActivity)
                            }
                        }
                    )
                }
            }
        }
    }

    private fun installCrashGuard() {
        val prefs = getSharedPreferences("mj_cam_crash", Context.MODE_PRIVATE)
        crashLogHolder.value = prefs.getString("last_crash", null)

        val prev = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            runCatching {
                val sw = StringWriter()
                throwable.printStackTrace(PrintWriter(sw))
                prefs.edit().putString("last_crash", sw.toString().take(3000)).commit()
            }
            prev?.uncaughtException(thread, throwable)
        }
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        updateDisplayRotation()
        if (::engine.isInitialized) {
            engine.setDisplayRotationDegrees(displayRotState.intValue)
        }
    }

    private fun updateDisplayRotation() {
        val rot = display?.rotation ?: Surface.ROTATION_0
        displayRotState.intValue = when (rot) {
            Surface.ROTATION_90 -> 90
            Surface.ROTATION_180 -> 180
            Surface.ROTATION_270 -> 270
            else -> 0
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
        updateDisplayRotation()
        val surf = activeSurface
        if (::engine.isInitialized && surf != null && surf.isValid && allPermissionsGranted()) {
            engine.setDisplayRotationDegrees(displayRotState.intValue)
            engine.start(surf, uiStateHolder.value)
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        if (::engine.isInitialized) engine.stop()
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
