package de.localai.chat.engine

import com.google.ai.edge.litertlm.Backend
import com.google.ai.edge.litertlm.Content
import com.google.ai.edge.litertlm.Contents
import com.google.ai.edge.litertlm.Conversation
import com.google.ai.edge.litertlm.ConversationConfig
import com.google.ai.edge.litertlm.Engine
import com.google.ai.edge.litertlm.EngineConfig
import com.google.ai.edge.litertlm.Message
import com.google.ai.edge.litertlm.OpenApiTool
import com.google.ai.edge.litertlm.SamplerConfig
import com.google.ai.edge.litertlm.tool
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/** LiteRT-LM: Googles neue Laufzeit für .litertlm-Modelle (Gemma 4, Qwen3 …). */
class LiteRtBackend(
    private val modelPath: String,
    private val useGpu: Boolean,
    private val maxTokens: Int?,
    private val cacheDir: String,
) : LlmBackend {

    private var engine: Engine? = null
    private var conversation: Conversation? = null

    override val supportsNativeTools = true
    override val contextTokens: Int get() = maxTokens ?: 4096

    suspend fun load() = withContext(Dispatchers.IO) {
        val config = EngineConfig(
            modelPath = modelPath,
            backend = if (useGpu) Backend.GPU() else Backend.CPU(),
            maxNumTokens = maxTokens,
            cacheDir = cacheDir,
        )
        val e = Engine(config)
        try {
            e.initialize()
        } catch (t: Throwable) {
            try { e.close() } catch (_: Throwable) {}
            throw t
        }
        engine = e
    }

    override suspend fun startConversation(systemPrompt: String, tools: List<ToolSpec>) =
        withContext(Dispatchers.IO) {
            val e = engine ?: throw IllegalStateException("Modell nicht geladen")
            try { conversation?.close() } catch (_: Throwable) {}
            conversation = e.createConversation(
                ConversationConfig(
                    systemInstruction = Contents.of(systemPrompt),
                    tools = tools.map { tool(SpecTool(it)) },
                    automaticToolCalling = false,
                    samplerConfig = SamplerConfig(topK = 40, topP = 0.95, temperature = 0.7),
                )
            )
        }

    override suspend fun send(text: String, onPartial: (String) -> Unit): Reply =
        collect(requireConversation().sendMessageStream(text), onPartial)

    override suspend fun sendToolResults(results: List<ToolResult>, onPartial: (String) -> Unit): Reply {
        val msg = Message.tool(Contents.of(results.map { Content.ToolResponse(it.name, it.output) }))
        return collect(requireConversation().sendMessageStream(msg), onPartial)
    }

    private fun requireConversation() =
        conversation ?: throw IllegalStateException("Kein Gespräch gestartet")

    private suspend fun collect(flow: Flow<Message>, onPartial: (String) -> Unit): Reply =
        withContext(Dispatchers.IO) {
            val sb = StringBuilder()
            val calls = mutableListOf<ToolCallRequest>()
            flow.collect { m ->
                val piece = m.contents.contents.filterIsInstance<Content.Text>().joinToString("") { it.text }
                if (piece.isNotEmpty()) {
                    sb.append(piece)
                    onPartial(sb.toString())
                }
                m.toolCalls.forEach { c ->
                    calls += ToolCallRequest(c.name, c.arguments.mapValues { (_, v) -> v?.toString() ?: "" })
                }
            }
            Reply(sb.toString(), calls)
        }

    override fun cancel() {
        try { conversation?.cancelProcess() } catch (_: Throwable) {}
    }

    override fun close() {
        try { conversation?.close() } catch (_: Throwable) {}
        try { engine?.close() } catch (_: Throwable) {}
        conversation = null
        engine = null
    }

    /** Übersetzt eine [ToolSpec] in das OpenAPI-Format von LiteRT-LM. */
    private class SpecTool(private val spec: ToolSpec) : OpenApiTool {
        override fun getToolDescriptionJsonString(): String {
            val props = JSONObject()
            spec.params.forEach { (name, desc) ->
                props.put(name, JSONObject().put("type", "string").put("description", desc))
            }
            return JSONObject()
                .put("name", spec.name)
                .put("description", spec.description)
                .put(
                    "parameters", JSONObject()
                        .put("type", "object")
                        .put("properties", props)
                        .put("required", JSONArray(spec.params.map { it.first }))
                )
                .toString()
        }

        // Wird nicht aufgerufen, da automaticToolCalling = false (die App führt Werkzeuge selbst aus).
        override fun execute(paramsJsonString: String): String = "{}"
    }
}
