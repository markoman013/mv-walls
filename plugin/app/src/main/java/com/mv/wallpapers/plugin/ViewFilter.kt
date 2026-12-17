package com.mv.wallpapers.plugin

/** The "Show" button: all, selected, not selected, and (home only) hidden collections. */
enum class ViewFilter(val label: String) {
    ALL("Show: all"),
    SELECTED("Show: selected"),
    NOT_SELECTED("Show: not selected"),
    HIDDEN("Show: hidden");

    /** Collections and photos can both be hidden (Show: hidden lists them). */
    fun next(home: Boolean = false): ViewFilter {
        val options = entries
        return options[(options.indexOf(this) + 1) % options.size]
    }
}
