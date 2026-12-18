package de.localai.chat.agent

import android.content.Context
import android.net.Uri
import androidx.documentfile.provider.DocumentFile
import java.io.IOException

/**
 * Der vom Nutzer gewählte Arbeitsordner (über das Android-Dateisystem freigegeben).
 * Alle Pfade sind relativ zu diesem Ordner; ein Ausbrechen mit ".." ist nicht möglich.
 */
class Workspace(private val context: Context, val treeUri: Uri) {

    private val root: DocumentFile =
        DocumentFile.fromTreeUri(context, treeUri) ?: throw IOException("Ordner nicht verfügbar")

    val name: String get() = root.name ?: "Arbeitsordner"

    private fun segments(path: String): List<String> {
        val parts = path.trim().replace('\\', '/').split('/')
            .map { it.trim() }
            .filter { it.isNotEmpty() && it != "." }
        if (parts.any { it == ".." }) throw IOException("Pfade mit \"..\" sind nicht erlaubt")
        return parts
    }

    private fun find(path: String): DocumentFile? {
        var cur: DocumentFile = root
        for (seg in segments(path)) {
            cur = cur.findFile(seg) ?: return null
        }
        return cur
    }

    fun exists(path: String) = find(path) != null

    fun list(path: String, maxEntries: Int = 200): String {
        val dir = find(path) ?: throw IOException("Ordner \"$path\" existiert nicht")
        if (!dir.isDirectory) throw IOException("\"$path\" ist kein Ordner")
        val entries = dir.listFiles().sortedWith(compareBy({ !it.isDirectory }, { it.name?.lowercase() }))
        if (entries.isEmpty()) return "(leer)"
        return entries.take(maxEntries).joinToString("\n") { f ->
            if (f.isDirectory) "${f.name}/" else "${f.name}  (${formatSize(f.length())})"
        } + if (entries.size > maxEntries) "\n… und ${entries.size - maxEntries} weitere" else ""
    }

    /** Überblick über zwei Ebenen (Unterordner eingerückt), für die Systemanweisung. */
    fun overview(maxEntries: Int = 60): String = try {
        val lines = mutableListOf<String>()
        fun walk(dir: DocumentFile, prefix: String, depth: Int) {
            val entries = dir.listFiles().sortedWith(compareBy({ !it.isDirectory }, { it.name?.lowercase() }))
            for (f in entries) {
                if (lines.size >= maxEntries) return
                if (f.isDirectory) {
                    lines += "$prefix${f.name}/"
                    if (depth < 1) walk(f, "$prefix${f.name}/", depth + 1)
                } else {
                    lines += "$prefix${f.name}  (${formatSize(f.length())})"
                }
            }
        }
        walk(root, "", 0)
        when {
            lines.isEmpty() -> "(leer)"
            lines.size >= maxEntries -> lines.joinToString("\n") + "\n… (weitere Einträge mit list_files ansehen)"
            else -> lines.joinToString("\n")
        }
    } catch (e: Exception) { "(nicht lesbar: ${e.message})" }

    fun read(path: String, maxChars: Int): String {
        val f = find(path) ?: throw IOException("Datei \"$path\" existiert nicht")
        if (f.isDirectory) throw IOException("\"$path\" ist ein Ordner")
        val bytes = context.contentResolver.openInputStream(f.uri)?.use { input ->
            val limit = maxChars * 4 + 1
            val buf = ByteArray(limit)
            var total = 0
            while (total < limit) {
                val n = input.read(buf, total, limit - total)
                if (n < 0) break
                total += n
            }
            buf.copyOf(total)
        } ?: throw IOException("Datei konnte nicht geöffnet werden")
        if (bytes.take(4096).any { it == 0.toByte() }) throw IOException("\"$path\" ist keine Textdatei")
        val text = bytes.toString(Charsets.UTF_8)
        return if (text.length > maxChars) text.take(maxChars) + "\n… (gekürzt)" else text
    }

    /** Schreibt (überschreibt) eine Textdatei und legt fehlende Ordner an. */
    fun write(path: String, content: String) {
        val segs = segments(path)
        if (segs.isEmpty()) throw IOException("Kein Dateiname angegeben")
        val parent = ensureDir(segs.dropLast(1))
        val fileName = segs.last()
        val existing = parent.findFile(fileName)
        if (existing != null && existing.isDirectory) throw IOException("\"$path\" ist ein Ordner")
        val file = existing ?: parent.createFile(mimeFor(fileName), fileName)
            ?: throw IOException("Datei konnte nicht angelegt werden")
        context.contentResolver.openOutputStream(file.uri, "wt")?.use {
            it.write(content.toByteArray(Charsets.UTF_8))
        } ?: throw IOException("Datei konnte nicht geschrieben werden")
        // Manche Anbieter hängen bei unbekannten Typen eine Endung an – Namen korrigieren
        if (file.name != fileName) file.renameTo(fileName)
    }

    fun mkdir(path: String) {
        val segs = segments(path)
        if (segs.isEmpty()) throw IOException("Kein Ordnername angegeben")
        ensureDir(segs)
    }

    fun delete(path: String) {
        if (segments(path).isEmpty()) throw IOException("Der Arbeitsordner selbst kann nicht gelöscht werden")
        val f = find(path) ?: throw IOException("\"$path\" existiert nicht")
        if (!f.delete()) throw IOException("\"$path\" konnte nicht gelöscht werden")
    }

    private fun ensureDir(segs: List<String>): DocumentFile {
        var cur = root
        for (seg in segs) {
            val next = cur.findFile(seg)
            cur = when {
                next == null -> cur.createDirectory(seg) ?: throw IOException("Ordner \"$seg\" konnte nicht angelegt werden")
                next.isDirectory -> next
                else -> throw IOException("\"$seg\" ist eine Datei, kein Ordner")
            }
        }
        return cur
    }

    private fun mimeFor(name: String): String = when (name.substringAfterLast('.', "").lowercase()) {
        "md", "markdown" -> "text/markdown"
        "html", "htm" -> "text/html"
        "csv" -> "text/csv"
        "json" -> "application/json"
        "xml" -> "text/xml"
        else -> "application/octet-stream" // verhindert, dass ".txt" angehängt wird
    }

    private fun formatSize(b: Long) = when {
        b < 1024 -> "$b B"
        b < 1024 * 1024 -> "${b / 1024} KB"
        else -> "${b / (1024 * 1024)} MB"
    }
}
