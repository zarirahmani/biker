allprojects {
    repositories {
        google()
        mavenCentral()
        // mapbox_maps_flutter's native Android SDK is hosted on Mapbox's private
        // Maven repo, gated behind a *secret* downloads token (scope
        // "Downloads:Read", from https://account.mapbox.com/access-tokens/ --
        // different from the public MAPBOX_TOKEN the app uses at runtime).
        // Set MAPBOX_DOWNLOADS_TOKEN in ~/.gradle/gradle.properties (NOT this
        // project's gradle.properties, which is committed to git) or as an
        // environment variable -- never commit the token itself.
        maven {
            url = uri("https://api.mapbox.com/downloads/v2/releases/maven")
            authentication {
                create<BasicAuthentication>("basic")
            }
            credentials {
                username = "mapbox"
                password =
                    providers.gradleProperty("MAPBOX_DOWNLOADS_TOKEN")
                        .orElse(providers.environmentVariable("MAPBOX_DOWNLOADS_TOKEN"))
                        .getOrElse("")
            }
        }
    }
}

val newBuildDir: Directory =
    rootProject.layout.buildDirectory
        .dir("../../build")
        .get()
rootProject.layout.buildDirectory.value(newBuildDir)

subprojects {
    val newSubprojectBuildDir: Directory = newBuildDir.dir(project.name)
    project.layout.buildDirectory.value(newSubprojectBuildDir)
}
subprojects {
    project.evaluationDependsOn(":app")
}

tasks.register<Delete>("clean") {
    delete(rootProject.layout.buildDirectory)
}
