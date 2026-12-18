# Lokale KI – Chat-App für Android

Eine Android-App, mit der du dich mit einer **KI unterhalten kannst, die komplett auf deinem Handy läuft**. Sie braucht kein Internet und schickt keine Daten weg. Im **Agent-Modus** kann die KI außerdem, ähnlich wie Claude Code, Dateien in einem von dir gewählten Ordner lesen, anlegen und bearbeiten.

## Funktionen

- **Chat** mit Live-Antworten. Die KI merkt sich den Gesprächsverlauf; mit „Neuer Chat“ beginnst du von vorn
- **Agent-Modus (Dateien)**: Du wählst einen Arbeitsordner (Menü ⋮ → „Arbeitsordner wählen“). Die KI kann dort Dateien auflisten, lesen, anlegen, bearbeiten und löschen. Jeder Schritt erscheint als Karte im Chat
  - Änderungen musst du standardmäßig bestätigen. Du siehst vorher, was geschrieben wird. Ausschalten: Menü ⋮ → „Änderungen bestätigen“
  - Die KI kommt nur an diesen einen Ordner heran, nicht an den Rest des Handys
  - Mit ■ brichst du jederzeit ab
- **Modelle direkt in der App herunterladen**, mit Fortschrittsanzeige. Unterbrochene Downloads lassen sich fortsetzen
- **Gemini Nano** als Option, aber nur auf Geräten, die es unterstützen (z. B. Pixel 9 und neuer). Er wird über Android selbst bereitgestellt
- **Dateien anhängen** (Büroklammer): Textdateien wie `.txt`, `.md`, `.csv`, `.json` oder Quellcode
- CPU oder GPU wählbar (Menü ⋮ → „GPU verwenden“)

Technik: [LiteRT-LM](https://github.com/google-ai-edge/LiteRT-LM) für die neuen Modelle, MediaPipe für die älteren `.task`-Modelle, ML Kit GenAI für Gemini Nano.

## APK herunterladen

Fester Link zur neuesten Version: **https://github.com/slieperbase/Test-/releases/download/apk-latest/LokaleKI.apk**

Die App läuft nur auf 64-Bit-Geräten. Das sind praktisch alle Handys seit 2019.

## KI-Modelle

| Modell | Größe | RAM | Hinweis |
|---|---|---|---|
| **Gemma 4 · E2B** | 2,5 GB | ab 8 GB | Empfohlen, gut für den Agent-Modus |
| Gemma 4 · E4B | 3,5 GB | ab 12 GB | klüger, langsamer |
| Qwen3 · 4B | 2,7 GB | ab 8 GB | Agent-tauglich |
| Qwen3 · 1.7B | 1,0 GB | ab 4 GB | schnell |
| Qwen3 · 0.6B | 0,3 GB | ab 3 GB | nur für einfache Chats |
| Ältere Modelle (MediaPipe) | | | Qwen 2.5, Phi-4 mini, Gemma 3 1B |

Eigene `.litertlm`- oder `.task`-Dateien lassen sich über „Eigene Modelldatei importieren“ laden.

Für den Agent-Modus solltest du ein Modell mit dem Hinweis „Agent-tauglich“ nehmen. Kleine Modelle verwechseln sonst Dateien oder erfinden Inhalte.

## Selbst bauen

Voraussetzungen: Android Studio oder JDK 17 + Android SDK 35.

```bash
./gradlew assembleDebug
# APK liegt danach unter app/build/outputs/apk/debug/app-debug.apk
```

## Projektstruktur

```
app/src/main/java/de/localai/chat/
├── ChatViewModel.kt     Chat-Zustand, Agent-Schleife, Bestätigungen
├── ModelCatalog.kt      herunterladbare Modelle
├── ModelDownloader.kt   Download mit Fortsetzen
├── engine/              LiteRT-LM, MediaPipe und Gemini Nano hinter einer Schnittstelle
├── agent/               Arbeitsordner-Zugriff und Werkzeuge für die KI
└── ui/                  Chat- und Modell-Oberfläche (Jetpack Compose)
```

## Grenzen

- Kleine Modelle haben ein begrenztes Gedächtnis. Lange Dateien werden gekürzt
- PDFs, Word-Dateien und Bilder werden nur als Text bzw. gar nicht unterstützt
- Der Chatverlauf wird nicht dauerhaft gespeichert
