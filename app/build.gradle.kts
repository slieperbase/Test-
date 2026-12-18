plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "de.localai.chat"
    compileSdk = 35

    defaultConfig {
        applicationId = "de.localai.chat"
        minSdk = 26
        targetSdk = 35
        versionCode = 2
        versionName = "2.0"

        // LiteRT-LM gibt es nur für 64-Bit-Geräte (alle aktuellen Handys)
        ndk {
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    // Fester Signaturschlüssel, damit jede neue APK als Update über die alte installiert werden kann
    signingConfigs {
        create("shared") {
            storeFile = file("lokaleki.keystore")
            storePassword = "lokaleki"
            keyAlias = "lokaleki"
            keyPassword = "lokaleki"
        }
    }

    buildTypes {
        debug {
            signingConfig = signingConfigs.getByName("shared")
        }
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("shared")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures {
        compose = true
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.12.01")
    implementation(composeBom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.ui:ui-tooling-preview")
    debugImplementation("androidx.compose.ui:ui-tooling")

    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")

    // Lokale LLM-Inferenz: LiteRT-LM (Gemma 4, Qwen3 …, .litertlm) und MediaPipe (ältere .task-Modelle)
    implementation("com.google.ai.edge.litertlm:litertlm-android:0.21.0")
    implementation("com.google.mediapipe:tasks-genai:0.10.24")
    // Gemini Nano (auf unterstützten Geräten vorinstalliert)
    implementation("com.google.mlkit:genai-prompt:1.0.0")
    // Zugriff auf den Arbeitsordner des Agenten
    implementation("androidx.documentfile:documentfile:1.1.0")
    implementation("com.google.guava:guava:33.3.1-android")
}
