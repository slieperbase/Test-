package de.localai.chat

enum class EngineType { LITERT, MEDIAPIPE }

/** Ein Modell, das direkt in der App heruntergeladen werden kann. */
data class CatalogModel(
    val id: String,
    val name: String,
    val description: String,
    val fileName: String,
    val url: String,
    val sizeMb: Int,
    /** Kontextlänge (Tokens). Bei LiteRT-LM: gewünschte Länge, null = Standard des Modells. */
    val maxTokens: Int?,
    /** Empfohlener Arbeitsspeicher des Geräts in GB. */
    val minRamGb: Int,
    val engine: EngineType,
    /** Gut für den Agent-Modus (zuverlässige Werkzeugaufrufe). */
    val goodForAgent: Boolean = false,
    /** Gemma-3-Modelle erfordern einen Hugging-Face-Token mit akzeptierter Lizenz. */
    val needsToken: Boolean = false,
    val recommended: Boolean = false,
)

object ModelCatalog {
    private const val HF = "https://huggingface.co/litert-community"

    /** Pseudo-Dateiname für das vorinstallierte Gemini Nano. */
    const val GEMINI_NANO = "@gemini-nano"

    val models = listOf(
        // ---------- LiteRT-LM (neu) ----------
        CatalogModel(
            id = "gemma4-e2b",
            name = "Gemma 4 · E2B (Google)",
            description = "Bestes Verhältnis aus Qualität und Tempo. Gutes Deutsch, kann Werkzeuge nutzen (Agent-Modus).",
            fileName = "gemma-4-E2B-it.litertlm",
            url = "$HF/gemma-4-E2B-it-litert-lm/resolve/main/gemma-4-E2B-it.litertlm",
            sizeMb = 2482, maxTokens = 8192, minRamGb = 8, engine = EngineType.LITERT,
            goodForAgent = true, recommended = true,
        ),
        CatalogModel(
            id = "gemma4-e4b",
            name = "Gemma 4 · E4B (Google)",
            description = "Noch klüger, aber langsamer. Für Handys mit 12 GB RAM oder mehr.",
            fileName = "gemma-4-E4B-it.litertlm",
            url = "$HF/gemma-4-E4B-it-litert-lm/resolve/main/gemma-4-E4B-it.litertlm",
            sizeMb = 3486, maxTokens = 8192, minRamGb = 12, engine = EngineType.LITERT,
            goodForAgent = true,
        ),
        CatalogModel(
            id = "qwen3-4b",
            name = "Qwen3 · 4B Instruct",
            description = "Sehr zuverlässig bei Werkzeugen und Dateiaufgaben. Ordentliches Deutsch.",
            fileName = "qwen3_4b_instruct_2507_mixed_int4.litertlm",
            url = "$HF/Qwen3-4B-Instruct-2507/resolve/main/qwen3_4b_instruct_2507_mixed_int4.litertlm",
            sizeMb = 2659, maxTokens = 8192, minRamGb = 8, engine = EngineType.LITERT,
            goodForAgent = true,
        ),
        CatalogModel(
            id = "qwen3-1.7b",
            name = "Qwen3 · 1.7B",
            description = "Klein und schnell, denkt vor der Antwort nach. Kann einfache Werkzeugaufgaben.",
            fileName = "Qwen3-1.7B_dynamic_wi4b32_afp32.litertlm",
            url = "$HF/Qwen3-1.7B/resolve/main/Qwen3-1.7B_dynamic_wi4b32_afp32.litertlm",
            sizeMb = 977, maxTokens = 4096, minRamGb = 4, engine = EngineType.LITERT,
        ),
        CatalogModel(
            id = "qwen3-0.6b",
            name = "Qwen3 · 0.6B",
            description = "Winzig und flott, für einfache Fragen.",
            fileName = "Qwen3-0.6B_dynamic_wi4b32_afp32.litertlm",
            url = "$HF/Qwen3-0.6B/resolve/main/Qwen3-0.6B_dynamic_wi4b32_afp32.litertlm",
            sizeMb = 343, maxTokens = 4096, minRamGb = 3, engine = EngineType.LITERT,
        ),
        // ---------- MediaPipe (ältere Modelle) ----------
        CatalogModel(
            id = "qwen25-1.5b",
            name = "Qwen 2.5 · 1.5B",
            description = "Älteres Modell, guter Allrounder. Kein eingebauter Werkzeug-Support.",
            fileName = "Qwen2.5-1.5B-Instruct_multi-prefill-seq_q8_ekv4096.task",
            url = "$HF/Qwen2.5-1.5B-Instruct/resolve/main/Qwen2.5-1.5B-Instruct_multi-prefill-seq_q8_ekv4096.task",
            sizeMb = 1599, maxTokens = 4096, minRamGb = 6, engine = EngineType.MEDIAPIPE,
        ),
        CatalogModel(
            id = "phi4-mini",
            name = "Phi-4 mini (Microsoft)",
            description = "Älteres Modell, klug aber groß und langsam.",
            fileName = "Phi-4-mini-instruct_multi-prefill-seq_q8_ekv4096.task",
            url = "$HF/Phi-4-mini-instruct/resolve/main/Phi-4-mini-instruct_multi-prefill-seq_q8_ekv4096.task",
            sizeMb = 3910, maxTokens = 4096, minRamGb = 8, engine = EngineType.MEDIAPIPE,
        ),
        CatalogModel(
            id = "gemma3-1b",
            name = "Gemma 3 · 1B (Google)",
            description = "Älteres kleines Google-Modell. Benötigt einen kostenlosen Hugging-Face-Token.",
            fileName = "Gemma3-1B-IT_multi-prefill-seq_q4_ekv2048.task",
            url = "$HF/Gemma3-1B-IT/resolve/main/Gemma3-1B-IT_multi-prefill-seq_q4_ekv2048.task",
            sizeMb = 555, maxTokens = 2048, minRamGb = 4, engine = EngineType.MEDIAPIPE, needsToken = true,
        ),
        CatalogModel(
            id = "qwen25-0.5b",
            name = "Qwen 2.5 · 0.5B",
            description = "Älteres Mini-Modell, nur für einfache Fragen.",
            fileName = "Qwen2.5-0.5B-Instruct_multi-prefill-seq_q8_ekv1280.task",
            url = "$HF/Qwen2.5-0.5B-Instruct/resolve/main/Qwen2.5-0.5B-Instruct_multi-prefill-seq_q8_ekv1280.task",
            sizeMb = 547, maxTokens = 1280, minRamGb = 3, engine = EngineType.MEDIAPIPE,
        ),
    )

    fun byFileName(fileName: String) = models.firstOrNull { it.fileName == fileName }

    fun engineFor(fileName: String): EngineType =
        byFileName(fileName)?.engine
            ?: if (fileName.endsWith(".litertlm", ignoreCase = true)) EngineType.LITERT else EngineType.MEDIAPIPE

    /** Kontextlänge: aus dem Katalog, sonst aus „ekvNNNN“ im Namen, sonst Standard. */
    fun maxTokensFor(fileName: String): Int? {
        byFileName(fileName)?.let { return it.maxTokens }
        Regex("ekv(\\d+)").find(fileName)?.groupValues?.get(1)?.toIntOrNull()?.let { return it }
        return if (engineFor(fileName) == EngineType.LITERT) null else 2048
    }
}
