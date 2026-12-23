plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.compose.compiler)
}
layout.buildDirectory.set(file("../../../../.codex/work/linkdesk-companion-build/gradle-build"))
android {
    namespace = "com.picoforge.linkdesk.companion"
    compileSdk = 36
    defaultConfig {
        applicationId = namespace
        minSdk = 30
        targetSdk = 36
        versionName = file("../../../../VERSION").readText().trim()
        versionCode = versionName!!.split(".").fold(0) { n, s -> n * 1000 + s.toInt() }
        ndk { abiFilters.add("arm64-v8a") }
    }
    sourceSets["main"].apply {
        java.srcDir("../src")
        res.srcDir("../res")
        manifest.srcFile("../../../../.codex/work/linkdesk-companion-build/AndroidManifest.xml")
    }
    buildFeatures { compose = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    kotlinOptions { jvmTarget = "11" }
}
dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(platform(libs.spatial.bom))
    implementation(libs.spatial.core)
    implementation(libs.spatial.ui.platform)
    implementation(libs.spatial.ui.foundation)
    implementation(libs.spatial.ui.design)
    implementation(libs.spatial.ui.sense)
    implementation(libs.spatial.ui.tracking)
    implementation(libs.androidx.ui.tooling)
    implementation(libs.androidx.annotation)
    implementation(libs.androidx.appcompat)
}
configurations.all {
    resolutionStrategy {
        exclude("androidx.compose.ui", "ui")
        exclude("androidx.compose.ui", "ui-graphics")
        exclude("androidx.compose.ui", "ui-text")
        exclude("androidx.compose.foundation", "foundation")
    }
}
