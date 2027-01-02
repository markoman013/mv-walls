package com.mv.wallpapers.plugin

import android.app.Activity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.TextView

/** In-app pop-up (blurred like the panels): title, message, optional text field, two buttons. */
object Popup {
    fun show(
        activity: Activity,
        title: String,
        message: String,
        icon: Int = 0,
        confirm: String,
        cancel: String = "Cancel",
        danger: Boolean = false,
        input: EditText? = null,
        /** A picture under the message (e.g. a QR code). */
        image: Int = 0,
        /** Centre the message (e.g. a lone link above a QR code). */
        centered: Boolean = false,
        onConfirm: () -> Unit
    ) {
        val panel = activity.layoutInflater.inflate(R.layout.popup, null) as BlurBar
        panel.cornerRadiusDp = 28f
        panel.findViewById<TextView>(R.id.popupTitle).text = title
        panel.findViewById<TextView>(R.id.popupMessage).apply {
            text = message
            if (message.isEmpty()) visibility = View.GONE
            if (centered) gravity = android.view.Gravity.CENTER_HORIZONTAL
        }
        panel.findViewById<ImageView>(R.id.popupIcon).apply {
            if (icon != 0) setImageResource(icon) else visibility = View.GONE
        }
        if (input != null) panel.findViewById<FrameLayout>(R.id.popupInput).apply {
            visibility = View.VISIBLE
            // Material 3 style: a filled pill instead of the old underline.
            val d = resources.displayMetrics.density
            input.background = activity.getDrawable(R.drawable.field_bg)
            input.setPadding((20 * d).toInt(), 0, (20 * d).toInt(), 0)
            input.compoundDrawablePadding = (12 * d).toInt()
            input.gravity = android.view.Gravity.CENTER_VERTICAL
            input.textSize = 16f
            addView(input, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, (52 * d).toInt()))
        } else if (image != 0) panel.findViewById<FrameLayout>(R.id.popupInput).apply {
            visibility = View.VISIBLE
            val px = (180 * resources.displayMetrics.density).toInt()
            addView(ImageView(activity).apply { setImageResource(image) },
                FrameLayout.LayoutParams(px, px, android.view.Gravity.CENTER_HORIZONTAL))
        }
        val yes = panel.findViewById<Button>(R.id.popupConfirm)
        val no = panel.findViewById<Button>(R.id.popupCancel)
        yes.text = confirm
        no.text = cancel
        if (danger) yes.setTextColor(0xFFF2B8B5.toInt())
        // Left/right between the buttons (and down from the text field) are set directly,
        // so moving never depends on Android guessing the nearest button.
        val keys = View.OnKeyListener { v, keyCode, event ->
            if (event.action != android.view.KeyEvent.ACTION_DOWN) return@OnKeyListener false
            when (keyCode) {
                android.view.KeyEvent.KEYCODE_DPAD_RIGHT -> if (v === no) { yes.requestFocus(); true } else true
                android.view.KeyEvent.KEYCODE_DPAD_LEFT -> if (v === yes) { no.requestFocus(); true } else true
                // Up goes back to the text field (if there is one); otherwise stay on the buttons.
                android.view.KeyEvent.KEYCODE_DPAD_UP -> { input?.requestFocus(); true }
                android.view.KeyEvent.KEYCODE_DPAD_DOWN -> true
                else -> false
            }
        }
        yes.setOnKeyListener(keys)
        no.setOnKeyListener(keys)
        // The keyboard's Search / Enter key presses the confirm button.
        // The keyboard closes first, then the pop-up does its job.
        // Only for a real Done/Search/Go or a finished Enter press: remote keyboards (e.g. phone apps that
        // type into the TV) can send other editor events while text is coming in, and closing the keyboard
        // in the middle of that could leave the TV's input stuck.
        input?.setOnEditorActionListener { v, actionId, event ->
            val ime = actionId == android.view.inputmethod.EditorInfo.IME_ACTION_DONE ||
                actionId == android.view.inputmethod.EditorInfo.IME_ACTION_SEARCH ||
                actionId == android.view.inputmethod.EditorInfo.IME_ACTION_GO
            val enterUp = event?.keyCode == android.view.KeyEvent.KEYCODE_ENTER && event.action == android.view.KeyEvent.ACTION_UP
            if (!ime && !enterUp) return@setOnEditorActionListener event?.keyCode == android.view.KeyEvent.KEYCODE_ENTER
            v.post {
                (activity.getSystemService(android.content.Context.INPUT_METHOD_SERVICE) as android.view.inputmethod.InputMethodManager)
                    .hideSoftInputFromWindow(v.windowToken, 0)
                yes.performClick()
            }
            true
        }
        input?.setOnKeyListener { _, keyCode, event ->
            if (event.action == android.view.KeyEvent.ACTION_DOWN && keyCode == android.view.KeyEvent.KEYCODE_DPAD_DOWN) {
                yes.requestFocus(); true
            } else false
        }
        val overlay = Overlay.center(activity, panel)
        // With a text field: sit near the top, so the field stays above the TV keyboard.
        if (input != null) (panel.layoutParams as? android.widget.FrameLayout.LayoutParams)?.let { lp ->
            lp.gravity = android.view.Gravity.TOP or android.view.Gravity.CENTER_HORIZONTAL
            lp.topMargin = (40 * activity.resources.displayMetrics.density).toInt()
            panel.layoutParams = lp
        }
        yes.setOnClickListener { overlay.close { onConfirm() } }
        no.setOnClickListener { overlay.close() }
        // Safe default: a text field gets focus first; a delete starts on Cancel.
        panel.post { (input ?: if (danger) no else yes).requestFocus() }
        // A text field opens the keyboard right away.
        input?.postDelayed({
            if (input.hasFocus()) (activity.getSystemService(android.content.Context.INPUT_METHOD_SERVICE) as android.view.inputmethod.InputMethodManager)
                .showSoftInput(input, 0)
        }, 250)
    }
}
