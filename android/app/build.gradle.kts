import java.util.Properties

plugins {
    id("com.android.application")
}

// The app has Jarvis's own version (pyproject.toml): "0.9.3" is also the number 903
val jarvisVersion = Regex("""(?m)^version = "(\d+)\.(\d+)\.(\d+)"""")
    .find(rootDir.resolve("../pyproject.toml").readText())!!.groupValues.drop(1).map(String::toInt)

// The key that signs the app you install is outside the repository. Where it is: the Gradle property
// jarvisKeystoreProperties or the environment variable JARVIS_KEYSTORE_PROPERTIES, the path of a file
// with storeFile, storePassword, keyAlias and keyPassword. Without it only the debug build is signed.
val keyFile = ((findProperty("jarvisKeystoreProperties") as String?) ?: System.getenv("JARVIS_KEYSTORE_PROPERTIES"))
    ?.let(::file)?.takeIf { it.isFile }
val key = Properties().apply { keyFile?.inputStream()?.use(::load) }

android {
    namespace = "app.jarvis.phone"
    compileSdk = 36

    defaultConfig {
        applicationId = "app.jarvis.phone"
        minSdk = 33
        targetSdk = 36
        versionCode = jarvisVersion[0] * 10000 + jarvisVersion[1] * 100 + jarvisVersion[2]
        versionName = jarvisVersion.joinToString(".")
        ndk { abiFilters += "arm64-v8a" }
    }

    signingConfigs {
        if (keyFile != null) create("release") {
            storeFile = keyFile.parentFile.resolve(key.getProperty("storeFile"))
            storePassword = key.getProperty("storePassword")
            keyAlias = key.getProperty("keyAlias")
            keyPassword = key.getProperty("keyPassword")
        }
    }

    buildTypes {
        debug {
            applicationIdSuffix = ".debug"
            ndk { abiFilters += "x86_64" } // the emulator
        }
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.findByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures { buildConfig = true }

    lint {
        abortOnError = true
        disable += "UseAppTint" // for AppCompat's views; these screens use Android's own
        checkReleaseBuilds = false
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.18.0") // 1.19 and later need Android 37 to build
    implementation("androidx.core:core-splashscreen:1.2.0")
    implementation("androidx.activity:activity-ktx:1.13.1")
    implementation("androidx.webkit:webkit:1.18.0") // the door between the page and the app
    implementation("io.github.webrtc-sdk:android:150.7871.10") // the live line
    implementation("androidx.camera:camera-camera2:1.7.0") // the camera, for the QR code
    implementation("androidx.camera:camera-lifecycle:1.7.0")
    implementation("androidx.camera:camera-view:1.7.0")
    implementation("com.google.zxing:core:3.6.0") // reads the QR code, on the phone

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20261213") // Android has it built in; tests on the PC need it
}
