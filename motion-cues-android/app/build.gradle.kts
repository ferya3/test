plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "app.motioncues"
    compileSdk = 35

    defaultConfig {
        applicationId = "app.motioncues"
        // TYPE_APPLICATION_OVERLAY, the window type the dots are drawn in, starts at 26.
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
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
    // Activity Recognition (IN_VEHICLE enter/exit) for the automatic mode.
    implementation("com.google.android.gms:play-services-location:21.3.0")
}
