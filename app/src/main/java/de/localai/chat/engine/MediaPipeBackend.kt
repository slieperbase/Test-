package de.localai.chat.engine

import android.content.Context
import com.google.mediapipe.tasks.genai.llminference.LlmInference
import com.google.mediapipe.tasks.genai.llminference.LlmInferenceSession
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import java.util.concurrent.ExecutionException
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/** MediaPipe: ältere .task-Modelle (Qwen 2.5, Phi-4 mini, Gemma 3 …). Keine eingebauten Werkzeuge. */
class MediaPipeBackend(
    private val context: Context,
    private val modelPath: String,
    private val useGpu: Boolean,
    private val maxTokens: Int,
) : LlmBackend {

    private var llm: LlmInference? = null
    private var session: LlmInferenceSession? = null
    private var pendingSystemPrompt: String? = null

    override val supportsNativeTools = false
    override val contextTokens: Int get() = maxTokens

    suspend fun load() = withContext(Dispatchers.IO) {
        val options = LlmInference.LlmInferenceOptions.builder()
            .setModelPath(modelPath)
            .setMaxTokens(maxTokens)
            .setMaxTopK(64)
            .setPreferredBackend(if (useGpu) LlmInference.Backend.GPU else LlmInference.Backend.CPU)
            .build()
        llm = LlmInference.createFromOptions(context, options)
    }

    override suspend fun startConversation(systemPrompt: String, tools: List<ToolSpec>) =
        withContext(Dispatchers.IO) {
            val engine = llm ?: throw IllegalStateException("Modell nicht geladen")
            try { session?.close() } catch (_: Throwable) {}
            session = LlmInferenceSession.createFromOptions(
                engine,
                LlmInferenceSession.LlmInferenceSessionOptions.builder()
                    .setTopK(40).setTopP(0.95f).setTemperature(0.7f).build()
            )
            // MediaPipe kennt keine Systemanweisung → vor die erste Nachricht stellen
            pendingSystemPrompt = systemPrompt
        }

    override suspend fun send(text: String, onPartial: (String) -> Unit): Reply =
        withContext(Dispatchers.IO) {
            val s = session ?: throw IllegalStateException("Kein Gespräch gestartet")
            val prompt = pendingSystemPrompt?.let { "$it\n\n---\n\n$text" } ?: text
            pendingSystemPrompt = null
            s.addQueryChunk(prompt)
            val sb = StringBuilder()
            val result = suspendCancellableCoroutine { cont ->
                val future = s.generateResponseAsync { partial, _ ->
                    synchronized(sb) {
                        if (partial != null) sb.append(partial)
                        onPartial(sb.toString())
                    }
                }
                future.addListener({
                    try {
                        future.get()
                        if (cont.isActive) cont.resume(synchronized(sb) { sb.toString() })
                    } catch (e: ExecutionException) {
                        if (cont.isActive) cont.resumeWithException(e.cause ?: e)
                    } catch (e: Exception) {
                        if (cont.isActive) cont.resumeWithException(e)
                    }
                }, Runnable::run)
            }
            Reply(result)
        }

    override fun close() {
        try { session?.close() } catch (_: Throwable) {}
        try { llm?.close() } catch (_: Throwable) {}
        session = null
        llm = null
    }
}
