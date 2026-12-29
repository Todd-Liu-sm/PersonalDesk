plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

android {
    namespace = "io.github.toddliusm.personal_desk"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "io.github.toddliusm.personal_desk"
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        create("production") {
            storeFile = System.getenv("DESK_SIGN_STORE")?.let { file(it) }
            keyAlias = System.getenv("DESK_SIGN_ALIAS") ?: "personaldesk"
            storePassword = System.getenv("DESK_SIGN_PASSWORD")
            keyPassword = System.getenv("DESK_SIGN_KEY_PASSWORD") ?: storePassword
        }
    }
    buildTypes {
        release {
            signingConfig = signingConfigs.getByName("production")
            ndk { abiFilters.clear(); abiFilters += "arm64-v8a" }
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
dependencies {
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
    implementation("com.google.zxing:core:3.5.4")
}
