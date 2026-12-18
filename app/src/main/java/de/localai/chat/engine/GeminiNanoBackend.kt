package de.localai.chat.engine

import com.google.mlkit.genai.common.DownloadStatus
import com.google.mlkit.genai.common.FeatureStatus
import com.google.mlkit.genai.common.StreamingCallback
import com.google.mlkit.genai.prompt.Generation
import com.google.mlkit.genai.prompt.GenerativeModel
import kotlinx.coroutines.flow.Flow

/**
 * Gemini Nano über ML Kit (AICore). Das Modell ist auf unterstützten Geräten vorinstalliert
 * bzw. wird vom System verwaltet. Die Schnittstelle ist zustandslos, daher führt diese
 * Klasse den Gesprächsverlauf selbst und schickt ihn jedes Mal mit.
 */
class GeminiNanoBackend : LlmBackend {

    private val model: GenerativeModel = Generation.getClient()
    private var systemPrompt = ""
    private val history = mutableListOf<Pair<String, String>>() // (Rolle, Text)

    override val supportsNativeTools = false
    override val contextTokens = 4000

    override suspend fun startConversation(systemPrompt: String, tools: List<ToolSpec>) {
        this.systemPrompt = systemPrompt
        history.clear()
    }

    override suspend fun send(text: String, onPartial: (String) -> Unit): Reply {
        history += "Nutzer" to text
        trimHistory()
        val prompt = buildString {
            append(systemPrompt).append("\n\n")
            history.forEach { (role, t) -> append(role).append(": ").append(t).append("\n\n") }
            append("Assistent:")
        }
        val sb = StringBuilder()
        val response = model.generateContent(prompt, object : StreamingCallback {
            override fun onNewText(text: String) {
                sb.append(text)
                onPartial(sb.toString())
            }
        })
        val answer = sb.toString().ifEmpty { response.candidates.firstOrNull()?.text.orEmpty() }
        history += "Assistent" to answer
        return Reply(answer)
    }

    /** Ältere Nachrichten verwerfen, damit das kurze Kontextfenster nicht überläuft. */
    private fun trimHistory() {
        while (history.size > 2 && history.sumOf { it.second.length } > contextTokens * 2) {
            history.removeAt(0)
        }
    }

    override fun close() {
        try { model.close() } catch (_: Throwable) {}
    }

    companion object {
        enum class Availability { UNAVAILABLE, DOWNLOADABLE, DOWNLOADING, AVAILABLE }

        suspend fun availability(): Availability = try {
            Generation.getClient().use { m ->
                when (m.checkStatus()) {
                    FeatureStatus.AVAILABLE -> Availability.AVAILABLE
                    FeatureStatus.DOWNLOADABLE -> Availability.DOWNLOADABLE
                    FeatureStatus.DOWNLOADING -> Availability.DOWNLOADING
                    else -> Availability.UNAVAILABLE
                }
            }
        } catch (_: Throwable) {
            Availability.UNAVAILABLE
        }

        fun download(): Flow<DownloadStatus> = Generation.getClient().download()

        private inline fun <R> GenerativeModel.use(block: (GenerativeModel) -> R): R =
            try { block(this) } finally { try { close() } catch (_: Throwable) {} }
    }
}
