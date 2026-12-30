package com.jervis.agent

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import org.json.JSONObject

/**
 * Perception + Action layer exposed via the local IPC server.
 * Exposes:
 *  - dumpTree(): returns UI hierarchy as JSON (visible text + bounds)
 *  - tap(x,y), swipe(x1,y1,x2,y2,dur), back(), home()
 */
class JervisAccessibilityService : AccessibilityService() {

    companion object {
        @Volatile var instance: JervisAccessibilityService? = null
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
    }

    override fun onDestroy() {
        instance = null
        super.onDestroy()
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) { /* event-driven hooks optional */ }
    override fun onInterrupt() { }

    fun dumpTree(): String {
        val root = rootInActiveWindow ?: return JSONObject().put("ok", false).toString()
        val nodes = mutableListOf<JSONObject>()
        walk(root, nodes, depth = 0)
        return JSONObject().put("ok", true).put("nodes", nodes).toString()
    }

    private fun walk(node: AccessibilityNodeInfo?, out: MutableList<JSONObject>, depth: Int) {
        if (node == null || depth > 30) return
        val rect = android.graphics.Rect()
        node.getBoundsInScreen(rect)
        val j = JSONObject()
            .put("text", node.text?.toString() ?: "")
            .put("desc", node.contentDescription?.toString() ?: "")
            .put("class", node.className?.toString() ?: "")
            .put("id", node.viewIdResourceName ?: "")
            .put("bounds", listOf(rect.left, rect.top, rect.right, rect.bottom))
            .put("clickable", node.isClickable)
            .put("editable", node.isEditable)
        if (j.optString("text").isNotEmpty() || j.optString("desc").isNotEmpty() || j.optString("id").isNotEmpty()) {
            out.add(j)
        }
        for (i in 0 until node.childCount) walk(node.getChild(i), out, depth + 1)
    }

    fun tap(x: Float, y: Float, durationMs: Long = 80): Boolean {
        val path = Path().apply { moveTo(x, y) }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0, durationMs))
            .build()
        return dispatchGesture(gesture, null, null)
    }

    fun swipe(x1: Float, y1: Float, x2: Float, y2: Float, durMs: Long = 300): Boolean {
        val path = Path().apply { moveTo(x1, y1); lineTo(x2, y2) }
        val g = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0, durMs))
            .build()
        return dispatchGesture(g, null, null)
    }

    fun pressBack(): Boolean = performGlobalAction(GLOBAL_ACTION_BACK)
    fun pressHome(): Boolean = performGlobalAction(GLOBAL_ACTION_HOME)
}
