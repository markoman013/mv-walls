package com.mv.wallpapers.plugin

/**
 * Search across titles, authors, collections, tags and seasons, with light typo tolerance
 * (one wrong letter in words of 4+ letters, two in 8+). Results open like a collection ("search:<words>").
 */
object Search {
    const val PREFIX = "search:"

    fun isSearch(id: String) = id.startsWith(PREFIX)
    fun query(id: String) = id.removePrefix(PREFIX)

    private fun words(s: String) = s.lowercase().split(Regex("[^\\p{L}\\p{N}]+")).filter { it.isNotEmpty() }

    private fun close(a: String, b: String): Boolean {
        if (b.startsWith(a) || a == b) return true
        val allowed = when { a.length >= 8 -> 2; a.length >= 4 -> 1; else -> 0 }
        if (allowed == 0 || kotlin.math.abs(a.length - b.length) > allowed) return false
        // Edit distance with an early stop.
        var prev = IntArray(b.length + 1) { it }
        for (i in 1..a.length) {
            val cur = IntArray(b.length + 1); cur[0] = i
            var best = cur[0]
            for (j in 1..b.length) {
                cur[j] = minOf(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + if (a[i - 1] == b[j - 1]) 0 else 1)
                best = minOf(best, cur[j])
            }
            if (best > allowed) return false
            prev = cur
        }
        return prev[b.length] <= allowed
    }

    private var cacheKey: Pair<Library, String>? = null
    private var cache: List<LibraryItem> = emptyList()

    /** Matching photos, best first (cached: the page asks many times per refresh). */
    fun run(library: Library, query: String): List<LibraryItem> {
        val key = library to query
        if (cacheKey === null || cacheKey!!.first !== library || cacheKey!!.second != query) {
            cache = search(library, query)
            cacheKey = key
        }
        return cache
    }

    private fun search(library: Library, query: String): List<LibraryItem> {
        val q = words(query)
        if (q.isEmpty()) return emptyList()
        val names = library.collections.associate { it.id to it.name }
        return library.items.mapNotNull { item ->
            val title = words(item.title)
            val other = words(item.author.orEmpty()) + item.memberships.flatMap { words(names[it] ?: it) }
            var score = 0
            for (w in q) {
                score += when {
                    title.any { it == w } -> 4
                    title.any { it.startsWith(w) } -> 3
                    other.any { it.startsWith(w) } -> 2
                    (title + other).any { close(w, it) } -> 1
                    else -> return@mapNotNull null
                }
            }
            item to score
        }.sortedWith(compareByDescending<Pair<LibraryItem, Int>> { it.second }.thenBy { it.first.title }).map { it.first }
    }
}
