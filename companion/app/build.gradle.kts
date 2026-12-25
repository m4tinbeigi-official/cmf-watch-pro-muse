plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "ir.m4tinbeigi.musecompanion"
    compileSdk = 34

    defaultConfig {
        applicationId = "ir.m4tinbeigi.musecompanion"
        minSdk = 29
        targetSdk = 34
        versionCode = 1
        versionName = "0.1.0"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    // FileProvider, NotificationCompat, ContextCompat only.
    // No Compose/AppCompat/CameraX: UI is programmatic, camera is the
    // system capture intent, BLE/STT/TTS are platform APIs.
    implementation("androidx.core:core-ktx:1.13.1")
    testImplementation("junit:junit:4.13.2")
}
