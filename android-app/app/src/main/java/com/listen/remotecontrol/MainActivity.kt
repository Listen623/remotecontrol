package com.listen.remotecontrol

import android.os.Bundle
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.bottomnavigation.BottomNavigationView

/**
 * demo 入口：内容区一行占位文字 + 底部选项卡栏。
 *
 * 本任务不做真实业务页面，切换 tab 只换占位文字；选中态由 BottomNavigationView 自己持有，
 * 这里不留字段、不保存状态（旋转后回到默认项）。
 * 后续在这里接入远程桌面主界面（视频画面 Surface + 输入事件回传），规划确定后再动手。
 */
class MainActivity : AppCompatActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        val contentText = findViewById<TextView>(R.id.content_text)
        val tabBar = findViewById<BottomNavigationView>(R.id.tab_bar)

        // 默认选中「我的设备」：显式指定，不依赖组件「默认选第一个」的隐含行为。
        tabBar.selectedItemId = R.id.tab_devices

        // 监听器放在默认选中之后挂，避免初始化那次选中多触发一遍回调。
        tabBar.setOnItemSelectedListener { item ->
            when (item.itemId) {
                R.id.tab_devices -> {
                    contentText.setText(R.string.content_devices)
                    true
                }

                R.id.tab_mine -> {
                    contentText.setText(R.string.content_mine)
                    true
                }

                else -> false
            }
        }
    }
}
