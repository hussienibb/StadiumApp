plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

android {
    namespace = "com.stadium.app"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.stadium.app"
        minSdk = 24
        targetSdk = 34
        versionCode = 2
        versionName = "1.0.1"
        // لبناء معمارية واحدة أصغر حجمًا: ./gradlew assembleRelease -PabiOnly=arm64-v8a
        ndk { abiFilters += (providers.gradleProperty("abiOnly").orNull?.split(",")?.map { it.trim() } ?: listOf("arm64-v8a", "armeabi-v7a", "x86_64")) }
    }

    // التوقيع: ضع القيم في ~/.gradle/gradle.properties أو في local.properties (انظر README)
    signingConfigs {
        create("release") {
            val ks = providers.gradleProperty("STADIUM_KEYSTORE").orNull
            if (ks != null) {
                storeFile = file(ks)
                storePassword = providers.gradleProperty("STADIUM_STORE_PASS").orNull
                keyAlias = providers.gradleProperty("STADIUM_KEY_ALIAS").orNull
                keyPassword = providers.gradleProperty("STADIUM_KEY_PASS").orNull
            }
        }
    }
    buildTypes {
        // STADIUM-DEBUG-SIGNING-274: توقيع ثابت لمنع اختلاف الحزم
        debug {
            if (providers.gradleProperty("STADIUM_KEYSTORE").isPresent) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            if (providers.gradleProperty("STADIUM_KEYSTORE").isPresent) signingConfig = signingConfigs.getByName("release")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    packaging {
        jniLibs { useLegacyPackaging = true }
        resources.excludes += listOf("/META-INF/{AL2.0,LGPL2.1}", "/META-INF/*.version")
    }
    lint { abortOnError = false; checkReleaseBuilds = false }
    androidResources { noCompress += listOf("py", "js", "html") }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        pip {
            install("aiohttp")
            install("yt-dlp")
            install("requests")
            install("beautifulsoup4")
            install("pysubs2")
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.activity:activity-ktx:1.9.2")
    implementation("androidx.webkit:webkit:1.11.0")
    val media3 = "1.4.1"
    implementation("androidx.media3:media3-exoplayer:$media3")
    implementation("androidx.media3:media3-exoplayer-hls:$media3")
    implementation("androidx.media3:media3-exoplayer-dash:$media3")
    implementation("androidx.media3:media3-datasource-okhttp:$media3")
    implementation("androidx.media3:media3-ui:$media3")
    implementation("androidx.media3:media3-session:$media3")
}
