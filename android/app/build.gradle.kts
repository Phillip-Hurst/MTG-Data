plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

val packed = file("src/main/assets/lab.zip")

android {
    namespace = "app.matchuplab"
    compileSdk = 36
    defaultConfig {
        // An app for anybody (pack.py --public) has a name of its own, so it goes beside yours and never over your results.
        val forAnybody = hasProperty("public")
        applicationId = if (forAnybody) "app.matchuplab" else "app.matchuplab.test"
        resValue("string", "app_name", if (forAnybody) "Matchup Lab" else "Matchup Lab test")
        minSdk = 26
        targetSdk = 36
        versionCode = 7 // one more for every build that leaves this PC: a phone won't take the same one twice, or a lower one
        versionName = "test 6"
        ndk { abiFilters += if (hasProperty("emulator")) listOf("arm64-v8a", "x86_64") else listOf("arm64-v8a") }
    }
    buildTypes {
        // The one to publish: nobody can look inside it over USB, as they can a debug build. It comes out with no signature,
        // and sign_release.py signs it, so the key's password is never in a build.
        release { signingConfig = if (hasProperty("public")) null else signingConfigs.getByName("debug") }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures { buildConfig = true }
    androidResources { noCompress += "zip" }
}

kotlin { compilerOptions { jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17 } }

// The tool itself isn't in here: pack.py puts it, and the results to start with, in lab.zip. No other Python package is needed.
chaquopy { defaultConfig { version = "3.13" } }

dependencies {
    implementation("androidx.activity:activity-ktx:1.10.1")
    implementation("androidx.core:core-ktx:1.16.0")
    implementation("androidx.webkit:webkit:1.14.0")
}

tasks.named("preBuild") {
    doFirst { if (!packed.exists()) throw GradleException("There's no lab.zip yet. Run python android/pack.py first: see android/README.md.") }
}
