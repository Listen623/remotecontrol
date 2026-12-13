package com.listen.remotecontrol

import android.os.Bundle
import androidx.appcompat.app.AppCompatActivity

/**
 * demo 入口。当前只有一个空白页，用来确认工程可构建、可安装、可启动。
 *
 * 后续在这里接入远程桌面主界面（视频画面 Surface + 输入事件回传），规划确定后再动手。
 */
class MainActivity : AppCompatActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
    }
}
