# android-app — 远程控制（Android 端）

Android 手机侧远程控制 Windows 电脑的客户端。**当前只有 demo 空壳**：能编译、能安装、能启动，打开是一片白屏，不含任何 UX / 业务逻辑。

## 当前状态

| 项 | 状态 |
| --- | --- |
| Gradle 工程骨架 | 完成（Gradle 8.2 + AGP 8.2.2 + Kotlin 1.9.22） |
| 空 Activity | 完成，`MainActivity` 只 `setContentView` |
| debug APK | **已构建通过**（`app-debug.apk`，5.4MB），未在真机验证启动 |
| 权限声明 | 无（传输方案定了再加 `INTERNET` 等） |
| 网络 / 编解码 / 输入回传 | 未开始 |
| UI | 无，规划确定后再做 |

## 目录

```
android-app/
├── settings.gradle.kts          仓库与模块声明
├── build.gradle.kts             插件版本
├── gradle.properties
├── local.properties             sdk.dir（本地配置，已 gitignore）
├── gradle/wrapper/              已带 gradle-wrapper.jar，无需再联网生成
├── gradlew / gradlew.bat
└── app/
    ├── build.gradle.kts         compileSdk 34 / minSdk 24 / targetSdk 34
    └── src/main/
        ├── AndroidManifest.xml
        ├── java/com/listen/remotecontrol/MainActivity.kt
        └── res/                 空白布局 + 最小图标 + 主题
```

## 环境要求

- JDK 17（AGP 8.2 要求；本机用 `C:\Users\Admin\.jdks\jbr-17.0.14`）
- Android SDK：`D:\software\Android\SDK`（Platform 34 + Build-Tools 34.0.0），已写入 `local.properties`
- Gradle 8.2（wrapper 自带；本地已有该发行版缓存，不会重复下载）

换机器时只需把 `local.properties` 的 `sdk.dir` 指到自己的 SDK：

```properties
sdk.dir=C\:\\Users\\<you>\\AppData\\Local\\Android\\Sdk
```

## 构建与安装

```bash
cd android-app
./gradlew assembleDebug            # 产物 app/build/outputs/apk/debug/app-debug.apk
./gradlew installDebug             # 连上设备后直接装
```

Windows 下用 `gradlew.bat`。

## 依赖说明（为什么钉了这些版本）

```
androidx.core:core-ktx:1.9.0
androidx.appcompat:appcompat:1.6.1
com.google.android.material:material:1.11.0
androidx.constraintlayout:constraintlayout:2.1.4   ← 显式钉
androidx.recyclerview:recyclerview:1.3.2           ← 显式钉
androidx.documentfile:documentfile:1.0.1           ← 显式钉
```

后三个和 `D:\listen\develop\filemanager` 保持一致的版本组合。原因：`material:1.11.0` 的传递依赖会声明 `constraintlayout:2.0.1`、`recyclerview:1.1.0`、`documentfile:1.0.0`，这些旧版不在本机 Gradle 缓存里，而 `dl.google.com` 不通——显式钉高版本后全部命中缓存，离线也能构建。仓库仍用官方 `google()` + `mavenCentral()`（与 filemanager 一致，未加国内镜像）。

## 已知限制

- 图标是占位矢量图，没有各密度位图，API 24/25 上部分启动器可能显示不佳。
- 未配置 `values-night`，深色模式下页面背景仍是白色（白屏刻意为方确认 app 活着）。
- 构建产物未在真机/模拟器上安装验证（本机 adb 当前无连接设备）。
