package de.localai.chat.agent

import de.localai.chat.engine.ToolCallRequest
import de.localai.chat.engine.ToolSpec

/** Die Werkzeuge, mit denen der Agent im Arbeitsordner arbeitet. */
object AgentTools {

    const val LIST = "list_files"
    const val READ = "read_file"
    const val WRITE = "write_file"
    const val MKDIR = "create_folder"
    const val DELETE = "delete_file"

    val specs = listOf(
        ToolSpec(LIST, "Listet Dateien und Unterordner eines Ordners im Arbeitsordner auf.",
            listOf("path" to "Pfad des Ordners relativ zum Arbeitsordner, \".\" für den Arbeitsordner selbst")),
        ToolSpec(READ, "Liest den Inhalt einer Textdatei.",
            listOf("path" to "Pfad der Datei relativ zum Arbeitsordner")),
        ToolSpec(WRITE, "Legt eine Textdatei an oder überschreibt sie mit dem vollständigen neuen Inhalt. Fehlende Ordner werden angelegt.",
            listOf("path" to "Pfad der Datei relativ zum Arbeitsordner", "content" to "Der vollständige Inhalt der Datei")),
        ToolSpec(MKDIR, "Legt einen Ordner an.",
            listOf("path" to "Pfad des neuen Ordners relativ zum Arbeitsordner")),
        ToolSpec(DELETE, "Löscht eine Datei oder einen Ordner.",
            listOf("path" to "Pfad relativ zum Arbeitsordner")),
    )

    /** Werkzeuge, die etwas verändern und daher bestätigt werden müssen. */
    fun isModifying(name: String) = name == WRITE || name == MKDIR || name == DELETE

    fun label(call: ToolCallRequest): String {
        val p = call.args["path"].orEmpty().ifEmpty { "." }
        return when (call.name) {
            LIST -> "Ordner ansehen: $p"
            READ -> "Datei lesen: $p"
            WRITE -> "Datei schreiben: $p"
            MKDIR -> "Ordner anlegen: $p"
            DELETE -> "Löschen: $p"
            else -> "${call.name}($p)"
        }
    }

    fun systemPrompt(workspaceName: String, overview: String, nativeTools: Boolean): String = buildString {
        append("Du bist ein hilfreicher Assistent mit Zugriff auf den Arbeitsordner „")
        append(workspaceName)
        append("“ auf dem Handy des Nutzers. Du kannst dort Dateien auflisten, lesen, anlegen, bearbeiten und löschen.\n\n")
        append("Regeln:\n")
        append("- Alle Pfade sind relativ zum Arbeitsordner (der oberste Ebene). \"rezepte/x.md\" liegt direkt im Arbeitsordner, nicht in einem Unterordner. Lege neue Dateien und Ordner im Arbeitsordner an, außer der Nutzer nennt einen anderen Ort.\n")
        append("- Handle selbstständig: Wenn du nicht weißt, in welcher Datei etwas steht, sieh mit list_files in passende Unterordner und lies Dateien mit read_file, statt nachzufragen. Frag nur nach, wenn die Aufgabe wirklich unklar ist.\n")
        append("- Lies eine vorhandene Datei, bevor du sie änderst. Beim Bearbeiten schreibst du immer den vollständigen neuen Inhalt der Datei (alter Inhalt plus Änderung).\n")
        append("- Nutze Werkzeuge nur, wenn es für die Aufgabe nötig ist. Bei normalen Fragen antwortest du einfach.\n")
        append("- Wenn ein Werkzeug fehlschlägt oder abgelehnt wird, erkläre das kurz und versuche nicht dasselbe erneut.\n")
        append("- Fasse am Ende kurz auf Deutsch zusammen, was du getan hast.\n\n")
        append("Aktueller Inhalt des Arbeitsordners (zwei Ebenen):\n").append(overview).append("\n")
        if (!nativeTools) {
            append("\n")
            append(TEXT_PROTOCOL)
        }
    }

    /** Für Modelle ohne eingebaute Werkzeugunterstützung: einfaches Text-Format. */
    private val TEXT_PROTOCOL = """
        Werkzeuge rufst du auf, indem du genau eine dieser Zeilen bzw. Blöcke schreibst und danach aufhörst:
        <tool name="list_files" path="."/>
        <tool name="read_file" path="datei.txt"/>
        <tool name="create_folder" path="ordner"/>
        <tool name="delete_file" path="datei.txt"/>
        <tool name="write_file" path="datei.txt">
        vollständiger Inhalt der Datei
        </tool>
        Danach bekommst du das Ergebnis als Nachricht, die mit [Werkzeug-Ergebnis] beginnt. Erfinde keine Ergebnisse.
    """.trimIndent()

    private val TAG = Regex(
        """<tool\s+name\s*=\s*"(\w+)"((?:\s+\w+\s*=\s*"[^"]*")*)\s*(?:/>|>(.*?)</tool>)""",
        RegexOption.DOT_MATCHES_ALL,
    )
    private val ATTR = Regex("""(\w+)\s*=\s*"([^"]*)"""")

    /** Sucht Werkzeugaufrufe im Text-Format. */
    fun parseTextCalls(text: String): List<ToolCallRequest> =
        TAG.findAll(text).map { m ->
            val args = ATTR.findAll(m.groupValues[2]).associate { it.groupValues[1] to it.groupValues[2] }.toMutableMap()
            val body = m.groups[3]?.value
            if (body != null) args["content"] = body.removePrefix("\n").removeSuffix("\n")
            ToolCallRequest(m.groupValues[1], args)
        }.toList()

    /** Entfernt Werkzeug-Blöcke aus dem angezeigten Text. */
    fun stripTextCalls(text: String): String = TAG.replace(text, "").trim()

    fun formatResultMessage(call: ToolCallRequest, output: String) =
        "[Werkzeug-Ergebnis] ${call.name}(${call.args["path"].orEmpty()}):\n$output"
}
