plugins {
    java
}

group = "deterministicebounce"
version = "0.1.0"

repositories {
    mavenCentral()
    maven("https://repo.papermc.io/repository/maven-public/")
    maven("https://repo.codemc.io/repository/maven-releases/")
}

dependencies {
    compileOnly("io.papermc.paper:paper-api:1.21.4-R0.1-SNAPSHOT")
    // A separate plugin on the server, not shaded: it tracks new Minecraft versions, so this
    // plugin keeps working when the server updates PacketEvents.
    compileOnly("com.github.retrooper:packetevents-spigot:2.14.0")
    // Bundled with the server.
    compileOnly("io.netty:netty-transport:4.1.115.Final")

    testImplementation(platform("org.junit:junit-bom:5.11.4"))
    testImplementation("org.junit.jupiter:junit-jupiter")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}

tasks.withType<JavaCompile> {
    options.release = 21
    options.encoding = "UTF-8"
}

tasks.test {
    useJUnitPlatform()
    systemProperty("sweep", System.getProperty("sweep") ?: "0")
    outputs.upToDateWhen { false }
    testLogging {
        events("failed")
        showStandardStreams = true
    }
}

tasks.processResources {
    val props = mapOf("version" to version)
    inputs.properties(props)
    filesMatching("plugin.yml") { expand(props) }
}
