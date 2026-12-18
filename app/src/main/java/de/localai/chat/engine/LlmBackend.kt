package de.localai.chat.engine

/** Ein Werkzeugaufruf, den das Modell anfordert. */
data class ToolCallRequest(val name: String, val args: Map<String, String>)

/** Ergebnis eines Werkzeugaufrufs, das an das Modell zurückgeht. */
data class ToolResult(val name: String, val output: String)

/** Antwort des Modells auf eine Nachricht. */
data class Reply(val text: String, val toolCalls: List<ToolCallRequest> = emptyList())

/** Beschreibung eines Werkzeugs für Modelle mit eingebauter Werkzeugunterstützung. */
data class ToolSpec(
    val name: String,
    val description: String,
    /** Parametername → Beschreibung. Alle Parameter sind Text und Pflicht. */
    val params: List<Pair<String, String>>,
)

/**
 * Gemeinsame Schnittstelle für die KI-Techniken (LiteRT-LM, MediaPipe, Gemini Nano).
 * Eine Instanz hält genau ein Gespräch.
 */
interface LlmBackend {
    /** Kann das Modell Werkzeuge selbst (strukturiert) aufrufen? */
    val supportsNativeTools: Boolean

    /** Kontextlänge in Tokens (für die Kürzung von Anhängen). */
    val contextTokens: Int

    /** Startet ein neues Gespräch. [tools] wird nur bei [supportsNativeTools] verwendet. */
    suspend fun startConversation(systemPrompt: String, tools: List<ToolSpec> = emptyList())

    /** Schickt eine Nutzernachricht. [onPartial] bekommt den bisher erzeugten Text. */
    suspend fun send(text: String, onPartial: (String) -> Unit): Reply

    /** Schickt Werkzeug-Ergebnisse zurück (nur bei [supportsNativeTools]). */
    suspend fun sendToolResults(results: List<ToolResult>, onPartial: (String) -> Unit): Reply =
        throw UnsupportedOperationException()

    /** Bricht eine laufende Antwort ab (falls unterstützt). */
    fun cancel() {}

    fun close()
}
