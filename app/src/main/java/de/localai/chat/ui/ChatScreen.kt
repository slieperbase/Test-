package de.localai.chat.ui

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.AddComment
import androidx.compose.material.icons.filled.AttachFile
import androidx.compose.material.icons.filled.Block
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.ErrorOutline
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.FolderOpen
import androidx.compose.material.icons.filled.HourglassTop
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.InputChip
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import de.localai.chat.Attachment
import de.localai.chat.ChatMessage
import de.localai.chat.ChatMode
import de.localai.chat.ChatViewModel
import de.localai.chat.ModelStatus
import de.localai.chat.PendingApproval
import de.localai.chat.Role
import de.localai.chat.ToolStatus
import de.localai.chat.UiState

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ChatScreen(vm: ChatViewModel) {
    val state by vm.state.collectAsStateWithLifecycle()
    val snackbarHost = remember { SnackbarHostState() }

    val pickModel = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri?.let(vm::importModel)
    }
    val pickFiles = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        uris.forEach(vm::addAttachment)
    }
    val pickFolder = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        uri?.let(vm::setWorkspace)
    }

    LaunchedEffect(state.snackbar) {
        state.snackbar?.let {
            snackbarHost.showSnackbar(it)
            vm.snackbarShown()
        }
    }

    var menuOpen by remember { mutableStateOf(false) }
    var showModels by rememberSaveable { mutableStateOf(false) }

    // Bildschirm während eines Downloads oder einer Antwort anlassen
    val view = LocalView.current
    val keepOn = state.downloads.isNotEmpty() || state.isGenerating
    DisposableEffect(keepOn) {
        view.keepScreenOn = keepOn
        onDispose { view.keepScreenOn = false }
    }

    val needsModel = state.modelStatus == ModelStatus.NONE || state.modelStatus == ModelStatus.ERROR
    if (showModels || needsModel) {
        BackHandler(enabled = showModels && !needsModel) { showModels = false }
        ModelsScreen(
            state = state,
            vm = vm,
            snackbarHost = snackbarHost,
            onBack = if (needsModel) null else ({ showModels = false }),
            onImport = { pickModel.launch(arrayOf("*/*")) },
            onUse = { file -> vm.useModel(file); showModels = false },
        )
        return
    }

    state.pendingApproval?.let { ApprovalDialog(it, vm::answerApproval) }

    Scaffold(
        snackbarHost = { SnackbarHost(snackbarHost) },
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text("Lokale KI", fontWeight = FontWeight.SemiBold)
                        Text(
                            statusText(state),
                            style = MaterialTheme.typography.bodySmall,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                },
                actions = {
                    IconButton(onClick = vm::newChat, enabled = !state.isGenerating) {
                        Icon(Icons.Default.AddComment, contentDescription = "Neuer Chat")
                    }
                    IconButton(onClick = { menuOpen = true }) {
                        Icon(Icons.Default.MoreVert, contentDescription = "Menü")
                    }
                    DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
                        DropdownMenuItem(
                            text = { Text("Modelle verwalten …") },
                            leadingIcon = { Icon(Icons.Default.FolderOpen, null) },
                            onClick = { menuOpen = false; showModels = true },
                        )
                        DropdownMenuItem(
                            text = { Text("Arbeitsordner wählen …") },
                            leadingIcon = { Icon(Icons.Default.Folder, null) },
                            onClick = { menuOpen = false; pickFolder.launch(null) },
                        )
                        DropdownMenuItem(
                            text = { Text("Änderungen bestätigen") },
                            leadingIcon = { Checkbox(checked = state.confirmChanges, onCheckedChange = null) },
                            onClick = { menuOpen = false; vm.setConfirmChanges(!state.confirmChanges) },
                        )
                        DropdownMenuItem(
                            text = { Text("GPU verwenden") },
                            leadingIcon = { Checkbox(checked = state.useGpu, onCheckedChange = null) },
                            onClick = { menuOpen = false; vm.setUseGpu(!state.useGpu) },
                        )
                    }
                },
            )
        },
    ) { padding ->
        Column(
            Modifier
                .fillMaxSize()
                .padding(padding)
                .consumeWindowInsets(padding)
                .imePadding()
        ) {
            when (state.modelStatus) {
                ModelStatus.READY -> {
                    ModeBar(
                        state = state,
                        onMode = { mode ->
                            if (mode == ChatMode.AGENT && state.workspaceName == null) pickFolder.launch(null)
                            else vm.setMode(mode)
                        },
                        onChangeFolder = { pickFolder.launch(null) },
                    )
                    MessageList(state, Modifier.weight(1f))
                    InputBar(
                        state = state,
                        onSend = vm::send,
                        onStop = vm::stop,
                        onAttach = { pickFiles.launch(arrayOf("*/*")) },
                        onRemoveAttachment = vm::removeAttachment,
                    )
                }
                ModelStatus.IMPORTING, ModelStatus.LOADING -> LoadingView(state, Modifier.weight(1f))
                ModelStatus.NONE, ModelStatus.ERROR -> Unit
            }
        }
    }
}

private fun statusText(s: UiState): String = when (s.modelStatus) {
    ModelStatus.NONE -> "Kein Modell geladen"
    ModelStatus.IMPORTING -> "Modell wird importiert …"
    ModelStatus.LOADING -> "Modell wird geladen …"
    ModelStatus.ERROR -> "Fehler beim Laden"
    ModelStatus.READY -> buildString {
        append(s.modelName ?: "Modell")
        if (s.activeFile != de.localai.chat.ModelCatalog.GEMINI_NANO) append(if (s.useGpu) " · GPU" else " · CPU")
        append(" · offline")
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ModeBar(state: UiState, onMode: (ChatMode) -> Unit, onChangeFolder: () -> Unit) {
    Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp)) {
        SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
            SegmentedButton(
                selected = state.mode == ChatMode.CHAT,
                onClick = { onMode(ChatMode.CHAT) },
                enabled = !state.isGenerating,
                shape = SegmentedButtonDefaults.itemShape(0, 2),
                label = { Text("Chat") },
            )
            SegmentedButton(
                selected = state.mode == ChatMode.AGENT,
                onClick = { onMode(ChatMode.AGENT) },
                enabled = !state.isGenerating,
                shape = SegmentedButtonDefaults.itemShape(1, 2),
                label = { Text("Agent (Dateien)") },
            )
        }
        if (state.mode == ChatMode.AGENT) {
            Row(
                Modifier.fillMaxWidth().padding(top = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(Icons.Default.Folder, null, Modifier.size(18.dp), tint = MaterialTheme.colorScheme.primary)
                Spacer(Modifier.size(6.dp))
                Text(
                    state.workspaceName ?: "Kein Ordner",
                    style = MaterialTheme.typography.bodyMedium,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                TextButton(onClick = onChangeFolder, enabled = !state.isGenerating) { Text("Wechseln") }
            }
            if (!state.nativeTools) {
                Text(
                    "Hinweis: Dieses Modell hat keinen eingebauten Werkzeug-Support. Für Dateiaufgaben " +
                        "funktionieren Gemma 4 oder Qwen3 deutlich zuverlässiger.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun MessageList(state: UiState, modifier: Modifier) {
    val messages = state.messages
    val listState = rememberLazyListState()
    val last = messages.lastOrNull()
    LaunchedEffect(messages.size, last?.text, last?.toolStatus) {
        if (messages.isNotEmpty()) listState.animateScrollToItem(messages.lastIndex)
    }
    if (messages.isEmpty()) {
        Box(modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) {
            Text(
                if (state.mode == ChatMode.AGENT)
                    "Sag mir, was ich im Ordner „${state.workspaceName}“ tun soll – z. B.\n" +
                        "„Leg eine Einkaufsliste als einkauf.md an“ oder\n„Fasse alle Notizen zusammen“."
                else "Schreib etwas, um zu beginnen.\nAlles bleibt auf deinem Gerät.",
                style = MaterialTheme.typography.bodyLarge,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        return
    }
    LazyColumn(
        modifier = modifier.fillMaxWidth(),
        state = listState,
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        items(messages, key = { it.id }) {
            if (it.role == Role.TOOL) ToolCard(it) else MessageBubble(it)
        }
    }
}

@Composable
private fun MessageBubble(msg: ChatMessage) {
    val isUser = msg.role == Role.USER
    val bg = when {
        msg.isError -> MaterialTheme.colorScheme.errorContainer
        isUser -> MaterialTheme.colorScheme.primaryContainer
        else -> MaterialTheme.colorScheme.surfaceVariant
    }
    val fg = when {
        msg.isError -> MaterialTheme.colorScheme.onErrorContainer
        isUser -> MaterialTheme.colorScheme.onPrimaryContainer
        else -> MaterialTheme.colorScheme.onSurfaceVariant
    }
    Row(
        Modifier.fillMaxWidth(),
        horizontalArrangement = if (isUser) Arrangement.End else Arrangement.Start,
    ) {
        Surface(
            color = bg,
            contentColor = fg,
            shape = RoundedCornerShape(
                topStart = 16.dp, topEnd = 16.dp,
                bottomStart = if (isUser) 16.dp else 4.dp,
                bottomEnd = if (isUser) 4.dp else 16.dp,
            ),
            modifier = Modifier.widthIn(max = 340.dp),
        ) {
            Column(Modifier.padding(horizontal = 12.dp, vertical = 8.dp)) {
                msg.attachments.forEach { name ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Default.Description, null, Modifier.size(16.dp))
                        Spacer(Modifier.size(4.dp))
                        Text(name, style = MaterialTheme.typography.labelMedium)
                    }
                }
                if (msg.text.isNotEmpty()) {
                    SelectionContainer {
                        Text(msg.text, style = MaterialTheme.typography.bodyLarge)
                    }
                }
                if (msg.isStreaming && (msg.text.isEmpty() || msg.isThinking)) {
                    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 2.dp)) {
                        CircularProgressIndicator(Modifier.size(14.dp), strokeWidth = 2.dp, color = fg)
                        Spacer(Modifier.size(8.dp))
                        Text(
                            if (msg.isThinking) "denkt nach …" else "schreibt …",
                            style = MaterialTheme.typography.bodyMedium,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun ToolCard(msg: ChatMessage) {
    val (icon, tint) = when (msg.toolStatus) {
        ToolStatus.WAITING -> Icons.Default.HourglassTop to MaterialTheme.colorScheme.tertiary
        ToolStatus.RUNNING -> Icons.Default.Build to MaterialTheme.colorScheme.primary
        ToolStatus.DONE -> Icons.Default.CheckCircle to MaterialTheme.colorScheme.primary
        ToolStatus.DENIED -> Icons.Default.Block to MaterialTheme.colorScheme.outline
        ToolStatus.FAILED -> Icons.Default.ErrorOutline to MaterialTheme.colorScheme.error
    }
    Surface(
        shape = RoundedCornerShape(12.dp),
        color = MaterialTheme.colorScheme.surface,
        tonalElevation = 2.dp,
        modifier = Modifier.fillMaxWidth().padding(end = 24.dp),
    ) {
        Row(Modifier.padding(10.dp), verticalAlignment = Alignment.Top) {
            if (msg.toolStatus == ToolStatus.RUNNING) {
                CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
            } else {
                Icon(icon, null, Modifier.size(18.dp), tint = tint)
            }
            Spacer(Modifier.size(8.dp))
            Column {
                Text(msg.toolLabel, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold)
                if (msg.text.isNotEmpty()) {
                    Text(
                        msg.text,
                        style = MaterialTheme.typography.bodySmall,
                        fontFamily = FontFamily.Monospace,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 10,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
    }
}

@Composable
private fun ApprovalDialog(p: PendingApproval, onAnswer: (Boolean) -> Unit) {
    AlertDialog(
        onDismissRequest = { /* bewusst entscheiden */ },
        title = { Text(p.title) },
        text = {
            Column {
                if (p.overwrites) {
                    Text(
                        "Die vorhandene Datei wird überschrieben.",
                        color = MaterialTheme.colorScheme.error,
                        style = MaterialTheme.typography.bodyMedium,
                    )
                    Spacer(Modifier.height(8.dp))
                }
                Surface(
                    color = MaterialTheme.colorScheme.surfaceVariant,
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier.fillMaxWidth().heightIn(max = 320.dp),
                ) {
                    Box(
                        Modifier
                            .verticalScroll(rememberScrollState())
                            .horizontalScroll(rememberScrollState())
                            .padding(10.dp)
                    ) {
                        Text(p.preview, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        },
        confirmButton = { Button(onClick = { onAnswer(true) }) { Text("Erlauben") } },
        dismissButton = { TextButton(onClick = { onAnswer(false) }) { Text("Ablehnen") } },
    )
}

@Composable
private fun InputBar(
    state: UiState,
    onSend: (String) -> Unit,
    onStop: () -> Unit,
    onAttach: () -> Unit,
    onRemoveAttachment: (Attachment) -> Unit,
) {
    var text by rememberSaveable { mutableStateOf("") }
    Surface(tonalElevation = 3.dp) {
        Column {
            if (state.pendingAttachments.isNotEmpty()) {
                LazyRow(
                    contentPadding = PaddingValues(horizontal = 8.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    items(state.pendingAttachments) { att ->
                        InputChip(
                            selected = false,
                            onClick = { onRemoveAttachment(att) },
                            label = { Text(att.name, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                            leadingIcon = { Icon(Icons.Default.Description, null, Modifier.size(18.dp)) },
                            trailingIcon = { Icon(Icons.Default.Close, "Entfernen", Modifier.size(18.dp)) },
                        )
                    }
                }
            }
            Row(
                Modifier.fillMaxWidth().padding(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onAttach, enabled = !state.isGenerating) {
                    Icon(Icons.Default.AttachFile, contentDescription = "Datei anhängen")
                }
                OutlinedTextField(
                    value = text,
                    onValueChange = { text = it },
                    modifier = Modifier.weight(1f),
                    placeholder = { Text(if (state.mode == ChatMode.AGENT) "Aufgabe …" else "Nachricht …") },
                    maxLines = 5,
                    shape = RoundedCornerShape(24.dp),
                )
                Spacer(Modifier.size(4.dp))
                if (state.isGenerating) {
                    FilledIconButton(onClick = onStop) {
                        Icon(Icons.Default.Stop, contentDescription = "Stopp")
                    }
                } else {
                    val canSend = text.isNotBlank() || state.pendingAttachments.isNotEmpty()
                    IconButton(onClick = { onSend(text); text = "" }, enabled = canSend) {
                        Icon(Icons.AutoMirrored.Filled.Send, contentDescription = "Senden")
                    }
                }
            }
        }
    }
}

@Composable
private fun LoadingView(state: UiState, modifier: Modifier) {
    Column(
        modifier.fillMaxWidth().padding(32.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        if (state.modelStatus == ModelStatus.IMPORTING) {
            Text("Modell wird in die App kopiert …")
            Spacer(Modifier.height(12.dp))
            LinearProgressIndicator(progress = { state.importProgress }, modifier = Modifier.fillMaxWidth())
            Spacer(Modifier.height(8.dp))
            Text("${(state.importProgress * 100).toInt()} %", style = MaterialTheme.typography.bodySmall)
        } else {
            CircularProgressIndicator()
            Spacer(Modifier.height(12.dp))
            Text("Modell wird geladen … das kann beim ersten Mal bis zu einer Minute dauern.")
        }
    }
}
