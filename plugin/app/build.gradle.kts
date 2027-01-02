import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.android.application)
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

android {
    namespace = "com.mv.wallpapers.plugin"
    compileSdk = libs.versions.compileSdk.get().toInt()

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    // "admin" (the maintainer's app, private repo) or "public" (MV Walls for everyone): -Pedition=public
    val edition = (project.findProperty("edition") as String?) ?: "admin"
    val admin = edition != "public"

    defaultConfig {
        applicationId = if (admin) libs.versions.appId.get() else "com.mv.walls"
        buildConfigField("boolean", "ADMIN", admin.toString())
        // Admin app: same icon with "ADMIN" under "WALLS".
        manifestPlaceholders["appIcon"] = if (admin) "@mipmap/ic_launcher_admin" else "@mipmap/ic_launcher"
        manifestPlaceholders["appBanner"] = if (admin) "@mipmap/ic_banner_admin" else "@mipmap/ic_banner"
        resValue("string", "app_name", if (admin) "MV Walls ADMIN" else "MV Walls")
        resValue("string", "plugin_name", if (admin) "MV Walls ADMIN" else "MV Walls")
        resValue("string", "plugin_uuid", if (admin) "591ab8fb-3b38-4f5f-8571-559c96c73708" else "fca902fa-4059-458f-8cb7-7f2317351141")
        minSdk = libs.versions.minSdk.get().toInt()
        targetSdk = libs.versions.targetSdk.get().toInt()
        versionCode = (project.findProperty("versionCode") as String?)?.toInt() ?: libs.versions.versionCode.get().toInt()
        versionName = (project.findProperty("versionName") as String?) ?: libs.versions.versionName.get()
    }

    buildFeatures {
        buildConfig = true
        resValues = true
    }

    buildTypes {
        getByName("release") {
            isShrinkResources = true
            isMinifyEnabled = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }
}

dependencies {
    implementation(libs.androidx.core)
    implementation(project(":api"))
}