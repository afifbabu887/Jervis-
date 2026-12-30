package com.jervis.agent

import android.content.Intent
import android.os.Bundle
import android.widget.Button
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat

class MainActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        val tv = findViewById<TextView>(R.id.tvStatus)
        findViewById<Button>(R.id.btnStart).setOnClickListener {
            val i = Intent(this, AgentForegroundService::class.java)
            ContextCompat.startForegroundService(this, i)
            tv.text = "Service started"
        }
        findViewById<Button>(R.id.btnStop).setOnClickListener {
            val i = Intent(this, AgentForegroundService::class.java).apply {
                action = AgentForegroundService.ACTION_EMERGENCY_STOP
            }
            startService(i)
            tv.text = "EMERGENCY STOP sent"
        }
    }
}
