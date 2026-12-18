package de.localai.chat

import android.app.ActivityManager
import android.app.Application
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.StatFs
import androidx.core.content.edit
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import de.localai.chat.agent.AgentTools
import de.localai.chat.agent.Workspace
import de.localai.chat.engine.GeminiNanoBackend
import de.localai.chat.engine.GeminiNanoBackend.Companion.Availability
import de.localai.chat.engine.LiteRtBackend
import de.localai.chat.engine.LlmBackend
import de.localai.chat.engine.MediaPipeBackend
import de.localai.chat.engine.Reply
import de.localai.chat.engine.ToolCallRequest
import de.localai.chat.engine.ToolResult
import com.google.mlkit.genai.common.DownloadStatus
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.util.concurrent.atomic.AtomicLong
import kotlin.math.roundToInt

enum class Role { USER, ASSISTANT, TOOL }

enum class ToolStatus { WAITING, RUNNING, DONE, DENIED, FAILED }

data class ChatMessage(
    val id: Long,
    val role: Role,
    val text: String,
    val attachments: List<String> = emptyList(),
    val isError: Boolean = false,
    val isStreaming: Boolean = false,
    /** Das Modell denkt gerade nach (<think>-Block offen). */
    val isThinking: Boolean = false,
    // Nur für Role.TOOL:
    val toolLabel: String = "",
    val toolStatus: ToolStatus = ToolStatus.DONE,
)

enum class ChatMode { CHAT, AGENT }

enum class ModelStatus { NONE, IMPORTING, LOADING, READY, ERROR }

data class DownloadProgress(val downloaded: Long, val total: Long) {
    val fraction: Float get() = if (total > 0) downloaded.toFloat() / total else 0f
}

/** Eine auf dem Gerät gespeicherte Modelldatei. */
data class InstalledModel(val fileName: String, val sizeMb: Int)

/** Eine Änderung im Arbeitsordner, die auf Bestätigung wartet. */
data class PendingApproval(
    val call: ToolCallRequest,
    val title: String,
    val preview: String,
    val overwrites: Boolean,
)

data class UiState(
    val modelName: String? = null,
    val activeFile: String? = null,
    val modelStatus: ModelStatus = ModelStatus.NONE,
    val importProgress: Float = 0f,
    val useGpu: Boolean = false,
    val contextTokens: Int = 2048,
    val nativeTools: Boolean = false,
    val messages: List<ChatMessage> = emptyList(),
    val pendingAttachments: List<Attachment> = emptyList(),
    val isGenerating: Boolean = false,
    val snackbar: String? = null,
    val installed: List<InstalledModel> = emptyList(),
    val downloads: Map<String, DownloadProgress> = emptyMap(),
    val hfToken: String = "",
    val deviceRamGb: Int = 0,
    val freeStorageMb: Long = 0,
    // Agent
    val mode: ChatMode = ChatMode.CHAT,
    val workspaceName: String? = null,
    val confirmChanges: Boolean = true,
    val pendingApproval: PendingApproval? = null,
    // Gemini Nano
    val nanoAvailability: Availability? = null,
    val nanoDownloading: Boolean = false,
)

class ChatViewModel(app: Application) : AndroidViewModel(app) {

    private val prefs = app.getSharedPreferences("settings", 0)
    private val ids = AtomicLong(0)
    private val downloadJobs = mutableMapOf<String, Job>()

    private var backend: LlmBackend? = null
    private var workspace: Workspace? = null
    private var generationJob: Job? = null
    private var approval: CompletableDeferred<Boolean>? = null

    private val _state = MutableStateFlow(
        UiState(
            useGpu = prefs.getBoolean(KEY_GPU, false),
            hfToken = prefs.getString(KEY_HF_TOKEN, "") ?: "",
            deviceRamGb = deviceRamGb(app),
            confirmChanges = prefs.getBoolean(KEY_CONFIRM, true),
        )
    )
    val state: StateFlow<UiState> = _state.asStateFlow()

    private val modelsDir get() = FileUtils.modelsDir(getApplication())

    init {
        refreshInstalled()
        restoreWorkspace()
        val savedMode = prefs.getString(KEY_MODE, ChatMode.CHAT.name)
        if (savedMode == ChatMode.AGENT.name && workspace != null) _state.update { it.copy(mode = ChatMode.AGENT) }

        // Migration: früher wurde der absolute Pfad gespeichert
        val file = prefs.getString(KEY_MODEL_FILE, null)
            ?: prefs.getString(KEY_MODEL_PATH_OLD, null)?.let { File(it).name }
        if (file != null && (file == ModelCatalog.GEMINI_NANO || File(modelsDir, file).exists())) loadModel(file)

        viewModelScope.launch {
            _state.update { it.copy(nanoAvailability = GeminiNanoBackend.availability()) }
        }
    }

    // ===================== Modellverwaltung =====================

    fun refreshInstalled() {
        val files = modelsDir.listFiles()
            ?.filter { it.isFile && !it.name.endsWith(".part") }
            ?.sortedBy { it.name }
            ?.map { InstalledModel(it.name, (it.length() / 1_000_000).toInt()) }
            ?: emptyList()
        val free = try { StatFs(modelsDir.path).availableBytes / 1_000_000 } catch (_: Exception) { 0L }
        _state.update { it.copy(installed = files, freeStorageMb = free) }
    }

    fun setHfToken(token: String) {
        prefs.edit { putString(KEY_HF_TOKEN, token.trim()) }
        _state.update { it.copy(hfToken = token) }
    }

    fun downloadModel(model: CatalogModel) {
        if (downloadJobs.containsKey(model.id)) return
        val s = _state.value
        if (model.needsToken && s.hfToken.isBlank()) {
            _state.update { it.copy(snackbar = "Für ${model.name} bitte zuerst unten deinen Hugging-Face-Token eintragen.") }
            return
        }
        val partSize = File(modelsDir, model.fileName + ".part").let { if (it.exists()) it.length() / 1_000_000 else 0 }
        if (s.freeStorageMb in 1 until (model.sizeMb - partSize + 200)) {
            _state.update { it.copy(snackbar = "Nicht genug Speicherplatz: ${model.sizeMb} MB benötigt, ${s.freeStorageMb} MB frei.") }
            return
        }
        _state.update { it.copy(downloads = it.downloads + (model.id to DownloadProgress(0, model.sizeMb * 1_000_000L))) }
        downloadJobs[model.id] = viewModelScope.launch {
            try {
                ModelDownloader.download(
                    url = model.url,
                    target = File(modelsDir, model.fileName),
                    token = if (model.needsToken) _state.value.hfToken else null,
                ) { done, total ->
                    _state.update { it.copy(downloads = it.downloads + (model.id to DownloadProgress(done, total))) }
                }
                refreshInstalled()
                _state.update { it.copy(snackbar = "${model.name} ist bereit.") }
                if (_state.value.modelStatus != ModelStatus.READY) useModel(model.fileName)
            } catch (e: CancellationException) {
                // vom Nutzer abgebrochen – .part-Datei bleibt zum Fortsetzen liegen
            } catch (e: Throwable) {
                _state.update { it.copy(snackbar = "Download fehlgeschlagen: ${e.message ?: e.javaClass.simpleName}") }
            } finally {
                downloadJobs.remove(model.id)
                _state.update { it.copy(downloads = it.downloads - model.id) }
                refreshInstalled()
            }
        }
    }

    fun cancelDownload(model: CatalogModel) {
        downloadJobs[model.id]?.cancel()
    }

    fun hasPartialDownload(model: CatalogModel): Boolean =
        File(modelsDir, model.fileName + ".part").exists()

    fun useModel(fileName: String) {
        if (_state.value.isGenerating) return
        if (fileName != ModelCatalog.GEMINI_NANO && !File(modelsDir, fileName).exists()) return
        prefs.edit { putString(KEY_MODEL_FILE, fileName) }
        loadModel(fileName)
    }

    fun deleteModel(fileName: String) {
        if (_state.value.activeFile == fileName) {
            if (_state.value.isGenerating) return
            backend?.close()
            backend = null
            prefs.edit { remove(KEY_MODEL_FILE); remove(KEY_MODEL_PATH_OLD) }
            _state.update {
                it.copy(modelStatus = ModelStatus.NONE, activeFile = null, modelName = null, messages = emptyList())
            }
        }
        File(modelsDir, fileName).delete()
        File(modelsDir, "$fileName.part").delete()
        refreshInstalled()
    }

    fun importModel(uri: Uri) {
        if (_state.value.isGenerating) return
        _state.update { it.copy(modelStatus = ModelStatus.IMPORTING, importProgress = 0f) }
        viewModelScope.launch {
            try {
                backend?.close()
                backend = null
                val file = withContext(Dispatchers.IO) {
                    FileUtils.importModel(getApplication(), uri) { p ->
                        _state.update { it.copy(importProgress = p) }
                    }
                }
                refreshInstalled()
                useModel(file.name)
            } catch (e: Exception) {
                _state.update {
                    it.copy(modelStatus = ModelStatus.ERROR, snackbar = "Import fehlgeschlagen: ${e.message}")
                }
            }
        }
    }

    private fun displayName(fileName: String) =
        if (fileName == ModelCatalog.GEMINI_NANO) "Gemini Nano"
        else ModelCatalog.byFileName(fileName)?.name ?: fileName

    private fun loadModel(fileName: String) {
        _state.update {
            it.copy(modelStatus = ModelStatus.LOADING, modelName = displayName(fileName), activeFile = fileName)
        }
        viewModelScope.launch {
            try {
                backend?.close()
                backend = null
                val b = createBackend(fileName)
                backend = b
                _state.update {
                    it.copy(contextTokens = b.contextTokens, nativeTools = b.supportsNativeTools, messages = emptyList())
                }
                startConversation()
                _state.update { it.copy(modelStatus = ModelStatus.READY) }
            } catch (e: Throwable) {
                backend?.close()
                backend = null
                _state.update {
                    it.copy(
                        modelStatus = ModelStatus.ERROR,
                        snackbar = "Modell konnte nicht geladen werden: ${e.message ?: e.javaClass.simpleName}" +
                            if (it.useGpu) " – versuche es ohne GPU." else ""
                    )
                }
            }
        }
    }

    private suspend fun createBackend(fileName: String): LlmBackend {
        val app = getApplication<Application>()
        val gpu = _state.value.useGpu
        if (fileName == ModelCatalog.GEMINI_NANO) {
            if (GeminiNanoBackend.availability() != Availability.AVAILABLE) {
                throw IllegalStateException("Gemini Nano ist auf diesem Gerät nicht (mehr) verfügbar.")
            }
            return GeminiNanoBackend()
        }
        val path = File(modelsDir, fileName).absolutePath
        val tokens = ModelCatalog.maxTokensFor(fileName)
        return when (ModelCatalog.engineFor(fileName)) {
            EngineType.LITERT -> LiteRtBackend(path, gpu, tokens, app.cacheDir.path).also { it.load() }
            EngineType.MEDIAPIPE -> MediaPipeBackend(app, path, gpu, tokens ?: 2048).also { it.load() }
        }
    }

    fun setUseGpu(enabled: Boolean) {
        if (_state.value.isGenerating) return
        prefs.edit { putBoolean(KEY_GPU, enabled) }
        _state.update { it.copy(useGpu = enabled) }
        _state.value.activeFile?.let { if (it != ModelCatalog.GEMINI_NANO) loadModel(it) }
    }

    // ===================== Gemini Nano =====================

    fun downloadNano() {
        if (_state.value.nanoDownloading) return
        _state.update { it.copy(nanoDownloading = true) }
        viewModelScope.launch {
            try {
                GeminiNanoBackend.download().collect { st ->
                    when (st) {
                        is DownloadStatus.DownloadCompleted ->
                            _state.update { it.copy(snackbar = "Gemini Nano ist bereit.") }
                        is DownloadStatus.DownloadFailed ->
                            _state.update { it.copy(snackbar = "Gemini Nano: Einrichtung fehlgeschlagen (${st.e.message})") }
                        else -> Unit
                    }
                }
            } catch (e: Throwable) {
                _state.update { it.copy(snackbar = "Gemini Nano: ${e.message}") }
            } finally {
                _state.update { it.copy(nanoDownloading = false, nanoAvailability = GeminiNanoBackend.availability()) }
            }
        }
    }

    // ===================== Agent / Arbeitsordner =====================

    private fun restoreWorkspace() {
        val uri = prefs.getString(KEY_WORKSPACE, null)?.let(Uri::parse) ?: return
        val app = getApplication<Application>()
        val granted = app.contentResolver.persistedUriPermissions.any { it.uri == uri && it.isWritePermission }
        if (!granted) return
        try {
            workspace = Workspace(app, uri)
            _state.update { it.copy(workspaceName = workspace?.name) }
        } catch (_: Exception) {
        }
    }

    fun setWorkspace(uri: Uri) {
        val app = getApplication<Application>()
        try {
            app.contentResolver.takePersistableUriPermission(
                uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
            )
            workspace = Workspace(app, uri)
            prefs.edit { putString(KEY_WORKSPACE, uri.toString()) }
            _state.update { it.copy(workspaceName = workspace?.name) }
            setMode(ChatMode.AGENT, force = true)
        } catch (e: Exception) {
            _state.update { it.copy(snackbar = "Ordner kann nicht verwendet werden: ${e.message}") }
        }
    }

    /** Wechselt zwischen Chat und Agent. Startet dabei ein neues Gespräch. */
    fun setMode(mode: ChatMode, force: Boolean = false) {
        if (_state.value.isGenerating) return
        if (mode == ChatMode.AGENT && workspace == null) return
        if (!force && _state.value.mode == mode) return
        prefs.edit { putString(KEY_MODE, mode.name) }
        _state.update { it.copy(mode = mode) }
        newChat()
    }

    fun setConfirmChanges(enabled: Boolean) {
        prefs.edit { putBoolean(KEY_CONFIRM, enabled) }
        _state.update { it.copy(confirmChanges = enabled) }
    }

    fun answerApproval(allowed: Boolean) {
        approval?.complete(allowed)
    }

    private fun systemPrompt(): String {
        val ws = workspace
        val b = backend
        return if (_state.value.mode == ChatMode.AGENT && ws != null) {
            AgentTools.systemPrompt(ws.name, ws.overview(), b?.supportsNativeTools == true)
        } else CHAT_PROMPT
    }

    private suspend fun startConversation() {
        val b = backend ?: return
        val agent = _state.value.mode == ChatMode.AGENT && workspace != null
        val prompt = withContext(Dispatchers.IO) { systemPrompt() }
        b.startConversation(prompt, if (agent && b.supportsNativeTools) AgentTools.specs else emptyList())
    }

    // ===================== Chat =====================

    fun addAttachment(uri: Uri) {
        val maxChars = FileUtils.maxAttachmentChars(_state.value.contextTokens)
        viewModelScope.launch {
            try {
                val att = withContext(Dispatchers.IO) {
                    FileUtils.readTextAttachment(getApplication(), uri, maxChars)
                }
                _state.update {
                    it.copy(
                        pendingAttachments = it.pendingAttachments + att,
                        snackbar = if (att.truncated)
                            "„${att.name}“ ist für dieses Modell zu lang und wurde auf $maxChars Zeichen gekürzt." else null
                    )
                }
            } catch (e: Exception) {
                _state.update { it.copy(snackbar = e.message ?: "Datei konnte nicht gelesen werden") }
            }
        }
    }

    fun removeAttachment(att: Attachment) {
        _state.update { it.copy(pendingAttachments = it.pendingAttachments - att) }
    }

    fun newChat() {
        if (_state.value.isGenerating) return
        _state.update { it.copy(messages = emptyList(), pendingAttachments = emptyList()) }
        viewModelScope.launch {
            try { startConversation() } catch (e: Throwable) {
                _state.update { it.copy(snackbar = "Neues Gespräch fehlgeschlagen: ${e.message}") }
            }
        }
    }

    fun snackbarShown() = _state.update { it.copy(snackbar = null) }

    /** Bricht die laufende Antwort bzw. den Agenten ab. */
    fun stop() {
        approval?.complete(false)
        backend?.cancel()
        generationJob?.cancel()
    }

    fun send(text: String) {
        val s = _state.value
        val b = backend ?: return
        if (s.isGenerating || s.modelStatus != ModelStatus.READY) return
        val trimmed = text.trim()
        if (trimmed.isEmpty() && s.pendingAttachments.isEmpty()) return

        val attachments = s.pendingAttachments
        val prompt = buildPrompt(trimmed, attachments)
        addMessage(ChatMessage(ids.incrementAndGet(), Role.USER, trimmed, attachments.map { it.name }))
        _state.update { it.copy(pendingAttachments = emptyList(), isGenerating = true) }

        val agent = s.mode == ChatMode.AGENT && workspace != null
        generationJob = viewModelScope.launch {
            var botId = newBotMessage()
            try {
                var reply = stream(botId, agent && !b.supportsNativeTools) { b.send(prompt, it) }
                var steps = 0
                while (agent) {
                    val calls = if (b.supportsNativeTools) reply.toolCalls else AgentTools.parseTextCalls(reply.text)
                    if (calls.isEmpty()) break
                    if (steps >= MAX_AGENT_STEPS) {
                        addMessage(ChatMessage(ids.incrementAndGet(), Role.ASSISTANT,
                            "Ich habe nach $MAX_AGENT_STEPS Schritten angehalten. Schreib „weiter“, wenn ich fortfahren soll.",
                            isError = true))
                        break
                    }
                    steps++
                    removeIfEmpty(botId)
                    val results = calls.map { call -> ToolResult(call.name, executeTool(call)) }
                    botId = newBotMessage()
                    reply = if (b.supportsNativeTools) {
                        stream(botId, false) { b.sendToolResults(results, it) }
                    } else {
                        val msg = calls.zip(results).joinToString("\n\n") { (c, r) -> AgentTools.formatResultMessage(c, r.output) }
                        stream(botId, true) { b.send(msg, it) }
                    }
                }
                removeIfEmpty(botId)
            } catch (e: CancellationException) {
                updateMessage(botId) { m ->
                    m.copy(text = m.text.ifEmpty { "(abgebrochen)" }, isStreaming = false, isThinking = false)
                }
            } catch (e: Throwable) {
                // Nach einem Fehler (z. B. Kontext voll) neu beginnen
                try { startConversation() } catch (_: Throwable) {}
                updateMessage(botId) {
                    it.copy(
                        text = "Fehler: ${e.message ?: e.javaClass.simpleName}\n\n" +
                            "Der Gesprächskontext wurde zurückgesetzt (evtl. war er zu lang).",
                        isError = true, isStreaming = false, isThinking = false,
                    )
                }
            } finally {
                approval = null
                _state.update { it.copy(isGenerating = false, pendingApproval = null) }
            }
        }
    }

    /** Lässt das Modell antworten und zeigt den Text live in der Nachricht [botId] an. */
    private suspend fun stream(botId: Long, hideToolTags: Boolean, block: suspend ((String) -> Unit) -> Reply): Reply {
        val reply = block { partial ->
            val (shown, thinking) = visibleText(partial, hideToolTags)
            updateMessage(botId) { it.copy(text = shown, isThinking = thinking) }
        }
        val (shown, _) = visibleText(reply.text, hideToolTags)
        updateMessage(botId) { it.copy(text = shown.trim(), isStreaming = false, isThinking = false) }
        return reply
    }

    /** Entfernt Denk-Blöcke (<think>) und ggf. Werkzeug-Tags aus dem angezeigten Text. */
    private fun visibleText(raw: String, hideToolTags: Boolean): Pair<String, Boolean> {
        var t = raw.replace(Regex("<think>.*?</think>", RegexOption.DOT_MATCHES_ALL), "")
        val openThink = t.indexOf("<think>")
        val thinking = openThink >= 0
        if (thinking) t = t.substring(0, openThink)
        if (hideToolTags) {
            t = AgentTools.stripTextCalls(t)
            // angefangenen, noch offenen Werkzeug-Block ausblenden
            val open = t.indexOf("<tool")
            if (open >= 0) t = t.substring(0, open)
        }
        return t.trimStart() to thinking
    }

    /** Führt einen Werkzeugaufruf aus (mit Bestätigung bei Änderungen) und liefert das Ergebnis für das Modell. */
    private suspend fun executeTool(call: ToolCallRequest): String {
        val ws = workspace ?: return "Fehler: Kein Arbeitsordner gewählt."
        val label = AgentTools.label(call)
        val toolId = ids.incrementAndGet()
        val path = call.args["path"].orEmpty().ifEmpty { "." }

        if (AgentTools.isModifying(call.name) && _state.value.confirmChanges) {
            addMessage(ChatMessage(toolId, Role.TOOL, "Wartet auf deine Bestätigung …", toolLabel = label, toolStatus = ToolStatus.WAITING))
            val overwrites = call.name == AgentTools.WRITE && withContext(Dispatchers.IO) {
                try { ws.exists(path) } catch (_: Exception) { false }
            }
            val preview = when (call.name) {
                AgentTools.WRITE -> call.args["content"].orEmpty().let { if (it.length > 3000) it.take(3000) + "\n…" else it }
                AgentTools.DELETE -> "„$path“ wird endgültig gelöscht."
                else -> "Neuer Ordner „$path“"
            }
            val deferred = CompletableDeferred<Boolean>()
            approval = deferred
            _state.update { it.copy(pendingApproval = PendingApproval(call, label, preview, overwrites)) }
            val allowed = try { deferred.await() } finally {
                approval = null
                _state.update { it.copy(pendingApproval = null) }
            }
            if (!allowed) {
                updateMessage(toolId) { it.copy(text = "Abgelehnt", toolStatus = ToolStatus.DENIED) }
                return "Der Nutzer hat diese Aktion abgelehnt. Führe sie nicht erneut aus."
            }
            updateMessage(toolId) { it.copy(text = "Wird ausgeführt …", toolStatus = ToolStatus.RUNNING) }
        } else {
            addMessage(ChatMessage(toolId, Role.TOOL, "Wird ausgeführt …", toolLabel = label, toolStatus = ToolStatus.RUNNING))
        }

        return try {
            val (forModel, summary) = withContext(Dispatchers.IO) {
                when (call.name) {
                    AgentTools.LIST -> ws.list(path).let { it to it.lines().take(8).joinToString("\n") + if (it.lines().size > 8) "\n…" else "" }
                    AgentTools.READ -> {
                        val text = ws.read(path, FileUtils.maxAttachmentChars(_state.value.contextTokens))
                        text to "${text.length} Zeichen gelesen"
                    }
                    AgentTools.WRITE -> {
                        val content = call.args["content"].orEmpty()
                        ws.write(path, content)
                        "Gespeichert: $path (${content.length} Zeichen)." to "Gespeichert (${content.length} Zeichen)"
                    }
                    AgentTools.MKDIR -> { ws.mkdir(path); "Ordner angelegt: $path" to "Angelegt" }
                    AgentTools.DELETE -> { ws.delete(path); "Gelöscht: $path" to "Gelöscht" }
                    else -> throw IllegalArgumentException("Unbekanntes Werkzeug „${call.name}“")
                }
            }
            updateMessage(toolId) { it.copy(text = summary, toolStatus = ToolStatus.DONE) }
            forModel
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            updateMessage(toolId) { it.copy(text = e.message ?: "Fehler", toolStatus = ToolStatus.FAILED) }
            "Fehler: ${e.message}"
        }
    }

    private fun newBotMessage(): Long {
        val id = ids.incrementAndGet()
        addMessage(ChatMessage(id, Role.ASSISTANT, "", isStreaming = true))
        return id
    }

    private fun addMessage(m: ChatMessage) = _state.update { it.copy(messages = it.messages + m) }

    private fun removeIfEmpty(id: Long) = _state.update { st ->
        st.copy(messages = st.messages.filterNot { it.id == id && it.role == Role.ASSISTANT && it.text.isBlank() })
    }

    private fun updateMessage(id: Long, f: (ChatMessage) -> ChatMessage) = _state.update { st ->
        st.copy(messages = st.messages.map { if (it.id == id) f(it) else it })
    }

    private fun buildPrompt(text: String, attachments: List<Attachment>): String {
        if (attachments.isEmpty()) return text
        val sb = StringBuilder()
        attachments.forEach { a ->
            sb.append("Inhalt der Datei \"").append(a.name).append("\"")
            if (a.truncated) sb.append(" (gekürzt)")
            sb.append(":\n```\n").append(a.content).append("\n```\n\n")
        }
        sb.append(if (text.isNotEmpty()) text else "Bitte fasse den Inhalt der Datei(en) zusammen.")
        return sb.toString()
    }

    override fun onCleared() {
        backend?.close()
    }

    companion object {
        private const val KEY_MODEL_PATH_OLD = "model_path"
        private const val KEY_MODEL_FILE = "model_file"
        private const val KEY_GPU = "use_gpu"
        private const val KEY_HF_TOKEN = "hf_token"
        private const val KEY_WORKSPACE = "workspace_uri"
        private const val KEY_MODE = "mode"
        private const val KEY_CONFIRM = "confirm_changes"
        private const val MAX_AGENT_STEPS = 12

        private const val CHAT_PROMPT =
            "Du bist ein hilfreicher, freundlicher Assistent, der komplett offline auf dem Handy des Nutzers läuft. " +
                "Antworte in der Sprache des Nutzers (meist Deutsch), klar und nicht unnötig lang."

        private fun deviceRamGb(context: Context): Int {
            val am = context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
            val info = ActivityManager.MemoryInfo()
            am.getMemoryInfo(info)
            return (info.totalMem / 1_000_000_000.0).roundToInt()
        }
    }
}
