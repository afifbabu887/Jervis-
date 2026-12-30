package com.jervis.agent

import android.content.Context
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.PrintWriter
import java.net.ServerSocket
import java.net.Socket
import kotlin.concurrent.thread

/**
 * Local-only (127.0.0.1) JSON-line IPC server for the Python brain.
 * Protocol: one JSON object per line.
 *   Request : {"cmd":"dumpTree"} | {"cmd":"tap","x":100,"y":200}
 *           | {"cmd":"swipe","x1":..,"y1":..,"x2":..,"y2":..} | {"cmd":"back"} | {"cmd":"home"}
 *   Response: {"ok":true, ...} | {"ok":false, "error":"..."}
 * Emergency STOP is delivered out-of-band via broadcastStop() flag.
 */
class IpcServer(private val ctx: Context, private val port: Int = 8765) {

    private var server: ServerSocket? = null
    private var running = false
    @Volatile private var stopFlag = false

    fun start() {
        if (running) return
        running = true
        thread(name = "jervis-ipc", isDaemon = true) {
            try {
                server = ServerSocket(port, 8, java.net.InetAddress.getByName("127.0.0.1"))
                while (running) {
                    val client = server?.accept() ?: break
                    handle(client)
                }
            } catch (_: Throwable) { /* socket closed on shutdown */ }
        }
    }

    fun stop() {
        running = false
        try { server?.close() } catch (_: Throwable) { }
        server = null
    }

    fun broadcastStop() { stopFlag = true }

    private fun handle(client: Socket) {
        thread(isDaemon = true) {
            try {
                client.use { s ->
                    val reader = BufferedReader(InputStreamReader(s.getInputStream()))
                    val out = PrintWriter(s.getOutputStream(), true)
                    var line: String?
                    while (reader.readLine().also { line = it } != null) {
                        if (stopFlag) {
                            out.println(JSONObject().put("ok", false).put("error", "STOPPED").toString())
                            continue
                        }
                        val resp = try { dispatch(line!!) }
                                   catch (t: Throwable) { JSONObject().put("ok", false).put("error", t.message) }
                        out.println(resp.toString())
                    }
                }
            } catch (_: Throwable) { }
        }
    }

    private fun dispatch(line: String): JSONObject {
        val req = JSONObject(line)
        return when (req.optString("cmd")) {
            "ping" -> JSONObject().put("ok", true).put("pong", System.currentTimeMillis())
            "stop" -> { stopFlag = true; JSONObject().put("ok", true) }
            "dumpTree" -> {
                val a11y = JervisAccessibilityService.instance
                    ?: return JSONObject().put("ok", false).put("error", "AccessibilityService not connected")
                JSONObject(a11y.dumpTree())
            }
            "tap" -> {
                val a11y = JervisAccessibilityService.instance
                    ?: return JSONObject().put("ok", false).put("error", "AccessibilityService not connected")
                val ok = a11y.tap(req.getDouble("x").toFloat(), req.getDouble("y").toFloat())
                JSONObject().put("ok", ok)
            }
            "swipe" -> {
                val a11y = JervisAccessibilityService.instance
                    ?: return JSONObject().put("ok", false).put("error", "AccessibilityService not connected")
                val ok = a11y.swipe(
                    req.getDouble("x1").toFloat(), req.getDouble("y1").toFloat(),
                    req.getDouble("x2").toFloat(), req.getDouble("y2").toFloat(),
                )
                JSONObject().put("ok", ok)
            }
            "back" -> JSONObject().put("ok", JervisAccessibilityService.instance?.pressBack() ?: false)
            "home" -> JSONObject().put("ok", JervisAccessibilityService.instance?.pressHome() ?: false)
            else -> JSONObject().put("ok", false).put("error", "unknown cmd")
        }
    }
}
