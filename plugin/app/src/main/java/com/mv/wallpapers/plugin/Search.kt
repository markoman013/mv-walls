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

    /** Word index, built once per library: every unique word and the photos it appears in. */
    private class Index(library: Library) {
        val items = library.items
        val title = HashMap<String, java.util.BitSet>()   // words in titles
        val other = HashMap<String, java.util.BitSet>()   // authors, collections, tags, seasons
        val vocab: List<String>

        init {
            val names = library.collections.associate { it.id to it.name }
            items.forEachIndexed { n, item ->
                for (w in words(item.title)) title.getOrPut(w) { java.util.BitSet() }.set(n)
                for (w in words(item.author.orEmpty()) + item.memberships.flatMap { words(names[it] ?: it) })
                    other.getOrPut(w) { java.util.BitSet() }.set(n)
            }
            vocab = (title.keys + other.keys).distinct()
        }
    }

    @Volatile private var index: Pair<Library, Index>? = null

    private fun indexFor(library: Library): Index {
        index?.let { if (it.first === library) return it.second }
        return Index(library).also { index = library to it }
    }

    /** Build the index ahead of time (called in the background when the library loads). */
    fun warm(library: Library) { indexFor(library) }

    @Volatile private var cacheKey: Pair<Library, String>? = null
    @Volatile private var cache: List<LibraryItem> = emptyList()

    /** Matching photos, best first (cached: the page asks many times per refresh). */
    @Synchronized
    fun run(library: Library, query: String): List<LibraryItem> {
        val key = cacheKey
        if (key == null || key.first !== library || key.second != query) {
            cache = search(library, query)
            cacheKey = library to query
        }
        return cache
    }

    private fun search(library: Library, query: String): List<LibraryItem> {
        val q = words(query)
        if (q.isEmpty()) return emptyList()
        val ix = indexFor(library)
        val total = IntArray(ix.items.size)
        var alive: java.util.BitSet? = null
        for (w in q) {
            // Best score per photo for this word: 4 exact title word, 3 title word starts with it,
            // 2 author/collection/tag starts with it, 1 close spelling (typo).
            val score = IntArray(ix.items.size)
            fun mark(bits: java.util.BitSet?, v: Int) {
                if (bits == null) return
                var n = bits.nextSetBit(0)
                while (n >= 0) { if (score[n] < v) score[n] = v; n = bits.nextSetBit(n + 1) }
            }
            mark(ix.title[w], 4)
            for (word in ix.vocab) {
                if (word.startsWith(w)) { mark(ix.title[word], 3); mark(ix.other[word], 2) }
                else if (close(w, word)) { mark(ix.title[word], 1); mark(ix.other[word], 1) }
            }
            val hit = java.util.BitSet(ix.items.size)
            for (n in score.indices) if (score[n] > 0) { hit.set(n); total[n] += score[n] }
            alive = alive?.apply { and(hit) } ?: hit
        }
        val found = alive ?: return emptyList()
        val out = ArrayList<Int>()
        var n = found.nextSetBit(0)
        while (n >= 0) { out += n; n = found.nextSetBit(n + 1) }
        return out.sortedWith(compareByDescending<Int> { total[it] }.thenBy { ix.items[it].title }).map { ix.items[it] }
    }
}
